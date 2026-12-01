# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

"""Change of a submitted Presupuesto de Proyecto, proposed by the project and approved by accounting.

The project manager saves it with the new lines, sales orders and contract value; accounting approves it by
submitting it (or rejects it). Approval replaces the budget's lines, sales orders and contract value in place: the
budget keeps its name and stays Activo, so purchase invoices keep being deferred and the month's progress draft
keeps working. Every approval is listed in the budget's Revisiones table.

Changing a category's sale price revalues the progress already recognized; the next Mensual recognizes the
difference (or suggests a Reversión) and says how much of it comes from the adjustment.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_link_to_form, now_datetime, nowdate

from tekcom_pagos.presupuestos.costeo import actualizar_resumen_presupuestos
from tekcom_pagos.presupuestos.reconocimiento import get_ultimo_avance

PRESUPUESTO = "Presupuesto de Proyecto"


class AjustedePresupuestodeProyecto(Document):
	def validate(self):
		if not self.is_new() and self.docstatus == 0 and frappe.db.get_value(self.doctype, self.name, "estado") == "Rechazado":
			frappe.throw(_("El ajuste fue rechazado; cree uno nuevo desde el presupuesto."))
		presupuesto = self.get_presupuesto()
		self.project = presupuesto.project
		self.project_name = presupuesto.project_name
		self.company = presupuesto.company
		self.currency = presupuesto.currency
		if self.docstatus == 0:
			self.estado = "Pendiente"
		self.validate_unico()
		if self.is_new() and not self.partidas:
			self.cargar_desde_presupuesto(presupuesto)

		from tekcom_pagos.presupuestos.doctype.presupuesto_de_proyecto.presupuesto_de_proyecto import validar_ordenes_de_venta

		validar_ordenes_de_venta(self)
		self.validate_partidas()
		self.calcular(presupuesto)
		precision = self.precision("valor_contrato")
		if flt(self.total_venta, precision) != flt(self.valor_contrato, precision):
			frappe.throw(
				_("El total de precio de venta de las partidas ({0}) debe ser igual al valor del contrato ({1}).").format(
					frappe.format(self.total_venta, "Currency"), frappe.format(self.valor_contrato, "Currency")
				)
			)

	def get_presupuesto(self):
		presupuesto = frappe.get_doc(PRESUPUESTO, self.presupuesto)
		if self.docstatus == 0 and (presupuesto.docstatus != 1 or presupuesto.estado != "Activo"):
			frappe.throw(_("El presupuesto {0} no está activo.").format(get_link_to_form(PRESUPUESTO, presupuesto.name)))
		return presupuesto

	def validate_unico(self):
		otro = frappe.db.get_value(
			self.doctype,
			{"presupuesto": self.presupuesto, "docstatus": 0, "estado": "Pendiente", "name": ["!=", self.name or ""]},
			"name",
		)
		if otro:
			frappe.throw(_("El presupuesto ya tiene el ajuste pendiente {0}.").format(get_link_to_form(self.doctype, otro)))

	def cargar_desde_presupuesto(self, presupuesto):
		self.valor_contrato = presupuesto.valor_contrato
		for row in presupuesto.ordenes_de_venta:
			self.append("ordenes_de_venta", {"sales_order": row.sales_order, "fecha": row.fecha, "monto": row.monto})
		for row in presupuesto.partidas:
			self.append("partidas", {"categoria": row.categoria, "descripcion": row.descripcion, "venta": row.venta, "costo": row.costo})

	def validate_partidas(self):
		vistas = set()
		for row in self.partidas:
			if row.categoria in vistas:
				frappe.throw(_("Fila {0}: la categoría {1} está repetida.").format(row.idx, frappe.bold(row.categoria)))
			vistas.add(row.categoria)
			if flt(row.venta) < 0 or flt(row.costo) < 0:
				frappe.throw(_("Fila {0}: los montos no pueden ser negativos.").format(row.idx))

	def calcular(self, presupuesto):
		"""Before/after per line against the budget as it is now, and the effect on earned income."""
		anteriores = {row.categoria: row for row in presupuesto.partidas}
		avance = get_ultimo_avance(presupuesto.project).categorias
		ajuste = 0.0
		for row in self.partidas:
			ant = anteriores.get(row.categoria) or frappe._dict()
			row.venta_anterior = flt(ant.venta)
			row.costo_anterior = flt(ant.costo)
			row.diferencia_venta = flt(row.venta) - row.venta_anterior
			row.diferencia_costo = flt(row.costo) - row.costo_anterior
			row.porcentaje_avance = flt(avance.get(row.categoria))
			ajuste += row.diferencia_venta * row.porcentaje_avance / 100
		quitadas = set(anteriores) - {row.categoria for row in self.partidas}
		for categoria in quitadas:
			ajuste -= flt(anteriores[categoria].venta) * flt(avance.get(categoria)) / 100

		self.valor_contrato_anterior = presupuesto.valor_contrato
		self.total_venta_anterior = flt(presupuesto.total_venta)
		self.total_costo_anterior = flt(presupuesto.total_costo)
		self.total_venta = sum(flt(row.venta) for row in self.partidas)
		self.total_costo = sum(flt(row.costo) for row in self.partidas)
		self.diferencia_venta = self.total_venta - self.total_venta_anterior
		self.diferencia_costo = self.total_costo - self.total_costo_anterior
		self.margen_anterior = _margen(self.total_venta_anterior, self.total_costo_anterior)
		self.margen = _margen(self.total_venta, self.total_costo)
		self.ajuste_reconocimiento_estimado = flt(ajuste, 2)
		if quitadas:
			frappe.msgprint(
				_("Se quitan del presupuesto las categorías {0}: su avance deja de contar como ingreso devengado.").format(
					", ".join(sorted(quitadas))
				),
				indicator="orange",
				alert=True,
			)

	def sin_cambios(self, presupuesto):
		actual = {(r.categoria, r.descripcion or "", flt(r.venta, 2), flt(r.costo, 2)) for r in presupuesto.partidas}
		nuevo = {(r.categoria, r.descripcion or "", flt(r.venta, 2), flt(r.costo, 2)) for r in self.partidas}
		ordenes = {r.sales_order for r in presupuesto.ordenes_de_venta} == {r.sales_order for r in self.ordenes_de_venta}
		return actual == nuevo and ordenes and flt(presupuesto.valor_contrato, 2) == flt(self.valor_contrato, 2)

	def before_submit(self):
		presupuesto = frappe.get_doc(PRESUPUESTO, self.presupuesto)
		if self.sin_cambios(presupuesto):
			frappe.throw(_("El ajuste no cambia el presupuesto."))
		self.estado = "Aprobado"
		self.aprobado_por = frappe.session.user
		self.fecha_aprobacion = now_datetime()

	def on_submit(self):
		self.aplicar()

	def before_cancel(self):
		frappe.throw(_("Un ajuste aprobado no se cancela: registre otro ajuste desde el presupuesto."))

	def aplicar(self):
		presupuesto = frappe.get_doc(PRESUPUESTO, self.presupuesto)
		presupuesto.set(
			"partidas",
			[{"categoria": r.categoria, "descripcion": r.descripcion, "venta": r.venta, "costo": r.costo} for r in self.partidas],
		)
		presupuesto.set(
			"ordenes_de_venta",
			[{"sales_order": r.sales_order, "fecha": r.fecha, "monto": r.monto} for r in self.ordenes_de_venta],
		)
		presupuesto.valor_contrato = self.valor_contrato
		presupuesto.append(
			"revisiones",
			{
				"ajuste": self.name,
				"fecha": nowdate(),
				"aprobado_por": self.aprobado_por,
				"valor_contrato": self.valor_contrato,
				"diferencia_venta": self.diferencia_venta,
				"diferencia_costo": self.diferencia_costo,
				"motivo": self.motivo,
			},
		)
		presupuesto.flags.ignore_validate_update_after_submit = True
		presupuesto.flags.ignore_permissions = True
		presupuesto.save()
		actualizar_resumen_presupuestos([presupuesto.name])


@frappe.whitelist()
def get_valores_iniciales(presupuesto):
	"""A new adjustment of `presupuesto` filled with its current lines, not saved: the form shows it and only the
	user's Save creates it."""
	frappe.has_permission("Ajuste de Presupuesto de Proyecto", "create", throw=True)
	doc = frappe.new_doc("Ajuste de Presupuesto de Proyecto")
	doc.presupuesto = presupuesto
	pres = doc.get_presupuesto()
	doc.project, doc.project_name, doc.company, doc.currency = pres.project, pres.project_name, pres.company, pres.currency
	doc.cargar_desde_presupuesto(pres)
	doc.calcular(pres)
	return doc.as_dict()


def _margen(venta, costo):
	return (flt(venta) - flt(costo)) / flt(venta) * 100 if flt(venta) else 0


@frappe.whitelist()
def rechazar(name, comentario=None):
	"""Accounting rejects a pending adjustment; the budget does not change."""
	doc = frappe.get_doc("Ajuste de Presupuesto de Proyecto", name)
	frappe.has_permission(doc.doctype, "submit", throw=True)
	if doc.docstatus != 0 or doc.estado != "Pendiente":
		frappe.throw(_("Solo se rechazan ajustes pendientes."))
	doc.db_set(
		{
			"estado": "Rechazado",
			"comentario_contabilidad": comentario or doc.comentario_contabilidad,
			"aprobado_por": frappe.session.user,
			"fecha_aprobacion": now_datetime(),
		}
	)
	doc.add_comment("Comment", _("Rechazado: {0}").format(comentario or ""))
