# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_link_to_form, getdate

from tekcom_pagos.presupuestos.reconocimiento import (
	calcular_reconocimiento,
	crear_journal_entry,
	get_cuentas,
	get_fin_de_periodo,
)

CAMPOS_CALCULADOS = (
	"periodo",
	"posting_date",
	"cost_center",
	"valor_contrato",
	"costo_presupuestado",
	"costo_incurrido_acumulado",
	"porcentaje_avance",
	"ingreso_devengado",
	"facturado_a_la_fecha",
	"ingreso_reconocido_acumulado_anterior",
	"ingreso_reconocido_acumulado",
	"monto_del_mes",
)


class ReconocimientodeIngresodeProyecto(Document):
	def onload(self):
		self.ignore_linked_doctypes = ("Journal Entry", "Presupuesto de Proyecto", "Proceso de Reconocimiento de Ingresos")

	def validate(self):
		presupuesto = self.get_presupuesto()
		if self.tipo == "Mensual":
			self.fecha_periodo = get_fin_de_periodo(self.fecha_periodo)
		self.project = presupuesto.project
		self.company = presupuesto.company

		cuentas = get_cuentas(self.company)
		self.cuenta_activo = cuentas.activo
		self.cuenta_ingreso = cuentas.ingreso

		calculo = calcular_reconocimiento(presupuesto, self.fecha_periodo, self.tipo, excluir=self.name)
		for fieldname in CAMPOS_CALCULADOS:
			self.set(fieldname, calculo[fieldname])
		self.observaciones = "\n".join(calculo.advertencias)

		self.validate_cronologia()

	def before_submit(self):
		if not flt(self.monto_del_mes, 2):
			frappe.throw(_("No hay ingreso que reconocer para {0} en {1}.").format(self.project, self.periodo))
		if not self.cost_center:
			frappe.throw(_("El proyecto {0} no tiene centro de costo.").format(get_link_to_form("Project", self.project)))

	def on_submit(self):
		je = crear_journal_entry(self)
		if je:
			self.db_set("journal_entry", je.name)
		if self.tipo == "Cierre":
			frappe.db.set_value(
				"Presupuesto de Proyecto",
				self.presupuesto,
				{"estado": "Cerrado", "fecha_cierre": self.fecha_periodo, "reconocimiento_cierre": self.name},
			)
		self.actualizar_proceso()

	def on_cancel(self):
		self.ignore_linked_doctypes = ("Journal Entry", "Presupuesto de Proyecto", "Proceso de Reconocimiento de Ingresos")
		# the Proceso row links the Journal Entry too: unlink it first so a draft can be deleted
		self.actualizar_proceso(cancelado=True)
		if self.journal_entry:
			je = frappe.get_doc("Journal Entry", self.journal_entry)
			self.db_set("journal_entry", None)
			if je.docstatus == 1:
				je.flags.ignore_permissions = True
				je.flags.desde_reconocimiento = True
				je.cancel()
			elif je.docstatus == 0:
				frappe.delete_doc("Journal Entry", je.name, ignore_permissions=True)

		if self.tipo == "Cierre" and frappe.db.get_value("Presupuesto de Proyecto", self.presupuesto, "reconocimiento_cierre") == self.name:
			frappe.db.set_value(
				"Presupuesto de Proyecto",
				self.presupuesto,
				{"estado": "Activo", "fecha_cierre": None, "reconocimiento_cierre": None},
			)

	def get_presupuesto(self):
		presupuesto = frappe.get_doc("Presupuesto de Proyecto", self.presupuesto)
		if presupuesto.docstatus != 1:
			frappe.throw(_("El presupuesto {0} no está enviado.").format(get_link_to_form("Presupuesto de Proyecto", presupuesto.name)))
		if self.docstatus == 0 or self._action == "submit":
			if presupuesto.estado == "Cerrado":
				frappe.throw(_("El presupuesto {0} está cerrado.").format(get_link_to_form("Presupuesto de Proyecto", presupuesto.name)))
			if self.tipo == "Mensual" and not presupuesto.reconocer_ingresos:
				frappe.throw(_("El presupuesto {0} no reconoce ingresos.").format(get_link_to_form("Presupuesto de Proyecto", presupuesto.name)))
		return presupuesto

	def validate_cronologia(self):
		"""The amount is the difference with everything recognized before, so they must be posted in order."""
		otros = frappe.get_all(
			"Reconocimiento de Ingreso de Proyecto",
			filters={"project": self.project, "name": ["!=", self.name], "docstatus": ["<", 2]},
			fields=["name", "tipo", "periodo", "fecha_periodo", "docstatus"],
		)
		for otro in otros:
			if otro.docstatus == 1 and getdate(otro.fecha_periodo) > getdate(self.fecha_periodo):
				frappe.throw(
					_("Ya existe el reconocimiento {0} del período {1}, posterior a este.").format(
						get_link_to_form(self.doctype, otro.name), otro.periodo
					)
				)
			if otro.tipo == self.tipo == "Mensual" and otro.periodo == self.periodo:
				frappe.throw(
					_("Ya existe el reconocimiento {0} del período {1}.").format(get_link_to_form(self.doctype, otro.name), otro.periodo)
				)
			if otro.tipo == "Cierre" and otro.docstatus == 1:
				frappe.throw(_("El proyecto ya tiene el reconocimiento de cierre {0}.").format(get_link_to_form(self.doctype, otro.name)))

	def actualizar_proceso(self, cancelado=False):
		if not self.proceso:
			return
		valores = {"reconocimiento": None, "journal_entry": None} if cancelado else {
			"reconocimiento": self.name, "journal_entry": self.journal_entry
		}
		frappe.db.sql(
			"""update `tabDetalle de Proceso de Reconocimiento` set reconocimiento = %(reconocimiento)s,
			journal_entry = %(journal_entry)s where parent = %(proceso)s and project = %(project)s""",
			dict(valores, proceso=self.proceso, project=self.project),
		)
