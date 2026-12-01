# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_months, flt, get_link_to_form, getdate, today

from tekcom_pagos.presupuestos import diferimiento
from tekcom_pagos.presupuestos.costeo import actualizar_resumen_presupuestos
from tekcom_pagos.presupuestos.reconocimiento import (
	DOCTYPE as RECONOCIMIENTO,
	calcular_reconocimiento,
	crear_reconocimiento,
	get_fin_de_periodo,
	get_o_crear_borrador_mensual,
	nuevo_reconocimiento,
)


class PresupuestodeProyecto(Document):
	# recognitions and entries belong to the project: cancelling (to amend) a budget does not touch them, and the
	# amendment takes them over on submit
	LIGADOS_IGNORADOS = ("Reconocimiento de Ingreso de Proyecto", "Proceso de Reconocimiento de Ingresos", "Journal Entry")

	def onload(self):
		self.ignore_linked_doctypes = self.LIGADOS_IGNORADOS

	def before_cancel(self):
		self.ignore_linked_doctypes = self.LIGADOS_IGNORADOS
		if self.estado == "Cerrado":
			frappe.throw(_("Reabra el presupuesto antes de cancelarlo."))

	def validate(self):
		project = frappe.db.get_value(
			"Project",
			self.project,
			["company", "cost_center", "project_name", "expected_start_date", "expected_end_date"],
			as_dict=True,
		)
		self.company = project.company
		self.cost_center = project.cost_center
		self.project_name = project.project_name
		self.fecha_inicio = project.expected_start_date
		self.fecha_fin_estimada = project.expected_end_date
		self.currency = frappe.get_cached_value("Company", self.company, "default_currency")
		if self.is_new() or self.docstatus == 0:
			self.estado = "Borrador"

		self.validate_ordenes_de_venta()
		self.validate_partidas()
		self.calcular_totales()

	def validate_ordenes_de_venta(self):
		validar_ordenes_de_venta(self)

	def validate_partidas(self):
		vistas = set()
		for row in self.partidas:
			if row.categoria in vistas:
				frappe.throw(_("Fila {0}: la categoría {1} está repetida.").format(row.idx, frappe.bold(row.categoria)))
			vistas.add(row.categoria)
			if flt(row.venta) < 0 or flt(row.costo) < 0:
				frappe.throw(_("Fila {0}: los montos no pueden ser negativos.").format(row.idx))
			row.margen = (flt(row.venta) - flt(row.costo)) / flt(row.venta) * 100 if flt(row.venta) else 0

	def calcular_totales(self):
		self.total_venta = sum(flt(row.venta) for row in self.partidas)
		self.total_costo = sum(flt(row.costo) for row in self.partidas)
		self.utilidad_estimada = flt(self.total_venta) - flt(self.total_costo)
		self.margen_estimado = self.utilidad_estimada / flt(self.total_venta) * 100 if flt(self.total_venta) else 0

	def before_submit(self):
		if not self.partidas:
			frappe.throw(_("Agregue al menos una partida."))
		precision = self.precision("valor_contrato")
		if flt(self.total_venta, precision) != flt(self.valor_contrato, precision):
			frappe.throw(
				_("El total de precio de venta de las partidas ({0}) debe ser igual al valor del contrato ({1}).").format(
					frappe.format(self.total_venta, "Currency"), frappe.format(self.valor_contrato, "Currency")
				)
			)
		if not self.cost_center:
			frappe.throw(
				_("El proyecto {0} no tiene centro de costo; asígnelo antes de enviar el presupuesto.").format(
					get_link_to_form("Project", self.project)
				)
			)
		otro = frappe.db.get_value("Presupuesto de Proyecto", {"project": self.project, "docstatus": 1, "name": ["!=", self.name]})
		if otro:
			frappe.throw(
				_("El proyecto ya tiene el presupuesto {0}. Cancélelo y modifíquelo (Amend) para cambiarlo.").format(
					get_link_to_form(self.doctype, otro)
				)
			)
		self.estado = "Activo"

	def on_submit(self):
		self.heredar_documentos()
		actualizar_resumen_presupuestos([self.name])

	def heredar_documentos(self):
		"""An amendment takes over the recognitions and Journal Entries of the budgets it replaces, so its
		Connections show the whole history of the project."""
		anteriores, actual = [], self.amended_from
		while actual and actual not in anteriores:
			anteriores.append(actual)
			actual = frappe.db.get_value(self.doctype, actual, "amended_from")
		if not anteriores:
			return
		for doctype, fieldname in (
			("Reconocimiento de Ingreso de Proyecto", "presupuesto"),
			("Detalle de Proceso de Reconocimiento", "presupuesto"),
			("Journal Entry", "presupuesto_de_proyecto"),
		):
			frappe.db.sql(
				f"update `tab{doctype}` set `{fieldname}` = %s where `{fieldname}` in %s",
				(self.name, tuple(anteriores)),
			)

	def on_cancel(self):
		self.db_set("estado", "Cancelado")


def validar_ordenes_de_venta(doc):
	"""Sales Order rows of a budget or an adjustment: submitted, of the company and of the project (or none)."""
	vistas = set()
	for row in doc.ordenes_de_venta:
		if row.sales_order in vistas:
			frappe.throw(_("Fila {0}: la Orden de Venta {1} está repetida.").format(row.idx, frappe.bold(row.sales_order)))
		vistas.add(row.sales_order)
		so = frappe.db.get_value(
			"Sales Order",
			row.sales_order,
			["docstatus", "company", "project", "transaction_date", "base_net_total"],
			as_dict=True,
		)
		if so.docstatus != 1 or so.company != doc.company:
			frappe.throw(_("La Orden de Venta {0} debe estar enviada y ser de {1}.").format(row.sales_order, doc.company))
		if so.project and so.project != doc.project:
			frappe.throw(_("La Orden de Venta {0} es del proyecto {1}.").format(row.sales_order, so.project))
		row.fecha = so.transaction_date
		row.monto = so.base_net_total


def get_ajuste_pendiente(presupuesto):
	return frappe.db.get_value(
		"Ajuste de Presupuesto de Proyecto", {"presupuesto": presupuesto, "docstatus": 0, "estado": "Pendiente"}, "name"
	)


@frappe.whitelist()
def ajustar_presupuesto(name):
	"""Saved pending adjustment of the budget, if any. Otherwise None: the form opens a new, unsaved adjustment
	(nothing is created until the user saves it). The budget changes only when accounting approves it."""
	doc = frappe.get_doc("Presupuesto de Proyecto", name)
	frappe.has_permission("Ajuste de Presupuesto de Proyecto", "create", throw=True)
	_validar_activo(doc)
	return get_ajuste_pendiente(name)


def _get_presupuesto_para_cambiar(name):
	doc = frappe.get_doc("Presupuesto de Proyecto", name)
	if not (frappe.has_permission("Reconocimiento de Ingreso de Proyecto", "submit") or doc.has_permission("submit")):
		frappe.throw(_("No tiene permiso para cerrar o reabrir este presupuesto."), frappe.PermissionError)
	if doc.docstatus != 1:
		frappe.throw(_("El presupuesto no está enviado."))
	return doc


@frappe.whitelist()
def actualizar_resumen(name):
	frappe.has_permission("Presupuesto de Proyecto", "read", name, throw=True)
	actualizar_resumen_presupuestos([name])
	return frappe.db.get_value("Presupuesto de Proyecto", name, "resumen_actualizado")


@frappe.whitelist()
def get_cierre_propuesto(name, fecha_cierre=None):
	"""Numbers of the closing entries, for the confirmation dialog."""
	doc = frappe.get_doc("Presupuesto de Proyecto", name)
	doc.check_permission("read")
	fecha = _get_fecha_cierre(doc, fecha_cierre)
	return {"fecha_cierre": fecha, "calculo": calcular_reconocimiento(doc, fecha, "Cierre")}


@frappe.whitelist()
def cerrar_presupuesto(name, fecha_cierre=None):
	"""Reverse everything recognized, release every deferred cost (Cierre) and close the budget."""
	doc = _get_presupuesto_para_cambiar(name)
	if doc.estado == "Cerrado":
		frappe.throw(_("El presupuesto ya está cerrado."))

	fecha = _get_fecha_cierre(doc, fecha_cierre)
	calculo = calcular_reconocimiento(doc, fecha, "Cierre")
	if flt(calculo.monto_del_mes, 2) or flt(calculo.total_liberacion, 2):
		rip = crear_reconocimiento(doc, fecha, tipo="Cierre")
		return {"reconocimiento": rip.name, "journal_entry": rip.journal_entry, "journal_entry_costo": rip.journal_entry_costo}

	doc.db_set({"estado": "Cerrado", "fecha_cierre": fecha, "reconocimiento_cierre": None})
	return {}


@frappe.whitelist()
def registrar_avance(name, fecha_periodo=None):
	"""Draft Mensual of the period (end of last month by default) where the project enters its progress."""
	doc = frappe.get_doc("Presupuesto de Proyecto", name)
	frappe.has_permission(RECONOCIMIENTO, "create", throw=True)
	_validar_activo(doc)
	fecha = get_fin_de_periodo(fecha_periodo or add_months(today(), -1))
	return get_o_crear_borrador_mensual(doc, fecha).name


@frappe.whitelist()
def nueva_reversion(name, fecha=None):
	"""Draft Reversión with the suggested amounts, for accounting to review and submit."""
	doc = frappe.get_doc("Presupuesto de Proyecto", name)
	frappe.has_permission(RECONOCIMIENTO, "submit", throw=True)
	_validar_activo(doc)
	borrador = frappe.db.get_value(RECONOCIMIENTO, {"project": doc.project, "tipo": "Reversión", "docstatus": 0}, "name")
	if borrador:
		return borrador
	rip = nuevo_reconocimiento(doc, getdate(fecha or today()), "Reversión")
	rip.insert()
	return rip.name


@frappe.whitelist()
def get_facturas_pendientes_de_diferir(name):
	doc = frappe.get_doc("Presupuesto de Proyecto", name)
	doc.check_permission("read")
	return diferimiento.get_facturas_pendientes(doc.project, doc.company)


@frappe.whitelist()
def diferir_facturas_pendientes(name, facturas, posting_date=None):
	"""Catch-up chosen by accounting: defer the project's cost of earlier Purchase Invoices."""
	doc = frappe.get_doc("Presupuesto de Proyecto", name)
	frappe.has_permission("Journal Entry", "submit", throw=True)
	_validar_activo(doc)
	facturas = frappe.parse_json(facturas) if isinstance(facturas, str) else facturas
	if not facturas:
		frappe.throw(_("Seleccione al menos una factura."))
	return diferimiento.diferir_facturas(doc.project, doc.company, facturas, getdate(posting_date or today()))


def _validar_activo(doc):
	if doc.docstatus != 1 or doc.estado != "Activo":
		frappe.throw(_("El presupuesto {0} no está activo.").format(get_link_to_form(doc.doctype, doc.name)))


@frappe.whitelist()
def reabrir_presupuesto(name):
	doc = _get_presupuesto_para_cambiar(name)
	if doc.estado != "Cerrado":
		frappe.throw(_("El presupuesto no está cerrado."))
	if doc.reconocimiento_cierre and frappe.db.get_value("Reconocimiento de Ingreso de Proyecto", doc.reconocimiento_cierre, "docstatus") == 1:
		frappe.throw(
			_("Cancele el reconocimiento de cierre {0} para reabrir el presupuesto.").format(
				get_link_to_form("Reconocimiento de Ingreso de Proyecto", doc.reconocimiento_cierre)
			)
		)
	doc.db_set({"estado": "Activo", "fecha_cierre": None, "reconocimiento_cierre": None})


def _get_fecha_cierre(doc, fecha_cierre=None):
	"""The closing goes after the last recognition of the project."""
	fecha = getdate(fecha_cierre or today())
	ultima = frappe.db.sql(
		"""select max(fecha_periodo) from `tabReconocimiento de Ingreso de Proyecto`
		where project = %s and docstatus = 1""",
		doc.project,
	)[0][0]
	if ultima and getdate(ultima) > fecha:
		fecha = getdate(ultima)
	return fecha
