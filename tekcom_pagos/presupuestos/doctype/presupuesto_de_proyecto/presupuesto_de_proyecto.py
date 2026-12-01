# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_link_to_form, getdate, today

from tekcom_pagos.presupuestos.costeo import actualizar_resumen_presupuestos
from tekcom_pagos.presupuestos.reconocimiento import calcular_reconocimiento, crear_reconocimiento


class PresupuestodeProyecto(Document):
	# recognitions are computed per project, so cancelling (to amend) a budget does not touch them
	LIGADOS_IGNORADOS = ("Reconocimiento de Ingreso de Proyecto", "Proceso de Reconocimiento de Ingresos")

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
		vistas = set()
		for row in self.ordenes_de_venta:
			if row.sales_order in vistas:
				frappe.throw(_("Fila {0}: la Orden de Venta {1} está repetida.").format(row.idx, frappe.bold(row.sales_order)))
			vistas.add(row.sales_order)
			so = frappe.db.get_value(
				"Sales Order",
				row.sales_order,
				["docstatus", "company", "project", "transaction_date", "base_net_total"],
				as_dict=True,
			)
			if so.docstatus != 1 or so.company != self.company:
				frappe.throw(_("La Orden de Venta {0} debe estar enviada y ser de {1}.").format(row.sales_order, self.company))
			if so.project and so.project != self.project:
				frappe.throw(_("La Orden de Venta {0} es del proyecto {1}.").format(row.sales_order, so.project))
			row.fecha = so.transaction_date
			row.monto = so.base_net_total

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
		if not flt(self.total_costo):
			frappe.msgprint(_("El presupuesto no tiene costo: no se reconocerá ingreso por percibir."), indicator="orange")
		self.estado = "Activo"

	def on_submit(self):
		actualizar_resumen_presupuestos([self.name])

	def on_cancel(self):
		self.db_set("estado", "Cancelado")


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
	"""Numbers of the closing entry, for the confirmation dialog."""
	doc = frappe.get_doc("Presupuesto de Proyecto", name)
	doc.check_permission("read")
	fecha = _get_fecha_cierre(doc, fecha_cierre)
	return {"fecha_cierre": fecha, "calculo": calcular_reconocimiento(doc, fecha, "Cierre")}


@frappe.whitelist()
def cerrar_presupuesto(name, fecha_cierre=None):
	"""Reverse everything recognized for the project (Cierre) and close the budget."""
	doc = _get_presupuesto_para_cambiar(name)
	if doc.estado == "Cerrado":
		frappe.throw(_("El presupuesto ya está cerrado."))

	fecha = _get_fecha_cierre(doc, fecha_cierre)
	calculo = calcular_reconocimiento(doc, fecha, "Cierre")
	if flt(calculo.monto_del_mes, 2):
		rip = crear_reconocimiento(doc, fecha, tipo="Cierre")
		return {"reconocimiento": rip.name, "journal_entry": rip.journal_entry}

	doc.db_set({"estado": "Cerrado", "fecha_cierre": fecha, "reconocimiento_cierre": None})
	return {}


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
