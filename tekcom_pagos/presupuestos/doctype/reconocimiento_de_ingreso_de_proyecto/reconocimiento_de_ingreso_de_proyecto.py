# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_link_to_form, getdate

from tekcom_pagos.presupuestos.costeo import actualizar_resumen_presupuestos
from tekcom_pagos.presupuestos.diferimiento import crear_liberacion
from tekcom_pagos.presupuestos.reconocimiento import (
	calcular_reconocimiento,
	crear_journal_entry,
	get_cuentas,
	get_fin_de_periodo,
	verificar_saldos_de_cierre,
)

CAMPOS_CALCULADOS = (
	"periodo",
	"posting_date",
	"cost_center",
	"valor_contrato",
	"costo_presupuestado",
	"costo_incurrido_acumulado",
	"porcentaje_costo",
	"porcentaje_avance",
	"ingreso_devengado",
	"ajuste_por_presupuesto",
	"facturado_a_la_fecha",
	"ingreso_reconocido_acumulado_anterior",
	"ingreso_reconocido_acumulado",
	"reversion_sugerida",
	"monto_a_reversar",
	"monto_del_mes",
	"total_liberacion",
)
LIGADOS_IGNORADOS = ("Journal Entry", "Presupuesto de Proyecto", "Proceso de Reconocimiento de Ingresos")


class ReconocimientodeIngresodeProyecto(Document):
	def onload(self):
		self.ignore_linked_doctypes = LIGADOS_IGNORADOS

	def validate(self):
		presupuesto = self.get_presupuesto()
		if self.tipo == "Mensual":
			self.fecha_periodo = get_fin_de_periodo(self.fecha_periodo)
		elif not self.flags.ignore_permissions and not frappe.has_permission(self.doctype, "submit"):
			frappe.throw(_("Solo contabilidad registra reversiones y cierres."), frappe.PermissionError)
		self.project = presupuesto.project
		self.company = presupuesto.company

		cuentas = get_cuentas(self.company)
		self.cuenta_activo = cuentas.activo
		self.cuenta_ingreso = cuentas.ingreso

		self.validate_avance()
		calculo = calcular_reconocimiento(
			presupuesto,
			self.fecha_periodo,
			self.tipo,
			avance={row.categoria: row.porcentaje_avance for row in self.avance} if self.avance else None,
			monto_a_reversar=self.monto_a_reversar if self.tipo == "Reversión" and self.monto_a_reversar is not None else None,
			liberacion={row.cuenta_gasto: row.monto for row in self.liberacion} if self.tipo == "Reversión" and self.liberacion else None,
			excluir=self.name,
		)
		for fieldname in CAMPOS_CALCULADOS:
			self.set(fieldname, calculo[fieldname])
		self.set("avance", calculo.avance if self.tipo == "Mensual" else [])
		self.set("liberacion", calculo.liberacion)
		self.observaciones = "\n".join(calculo.advertencias)

		self.validate_reversion()
		self.validate_cronologia()

	def validate_avance(self):
		for row in self.avance:
			if not 0 <= flt(row.porcentaje_avance) <= 100:
				frappe.throw(_("Fila {0}: el % de avance de {1} debe estar entre 0 y 100.").format(row.idx, frappe.bold(row.categoria)))

	def validate_reversion(self):
		if self.tipo == "Mensual":
			return
		if flt(self.monto_a_reversar, 2) < 0:
			frappe.throw(_("El ingreso a reversar no puede ser negativo."))
		if flt(self.monto_a_reversar, 2) > flt(self.ingreso_reconocido_acumulado_anterior, 2):
			frappe.throw(
				_("El ingreso a reversar ({0}) excede lo reconocido ({1}).").format(
					frappe.format(self.monto_a_reversar, "Currency"), frappe.format(self.ingreso_reconocido_acumulado_anterior, "Currency")
				)
			)
		for row in self.liberacion:
			if flt(row.monto, 2) < 0 or flt(row.monto, 2) > flt(row.saldo, 2):
				frappe.throw(
					_("Fila {0}: el monto a liberar de {1} debe estar entre 0 y el saldo diferido ({2}).").format(
						row.idx, row.cuenta_gasto, frappe.format(row.saldo, "Currency")
					)
				)

	def before_submit(self):
		if not self.cost_center:
			frappe.throw(_("El proyecto {0} no tiene centro de costo.").format(get_link_to_form("Project", self.project)))
		if self.tipo == "Mensual" and not flt(self.monto_del_mes, 2):
			frappe.throw(_("No hay ingreso que reconocer para {0} en {1}.").format(self.project, self.periodo))
		if self.tipo == "Reversión" and not (flt(self.monto_del_mes, 2) or flt(self.total_liberacion, 2)):
			frappe.throw(_("La reversión no tiene ingreso que reversar ni costo que liberar."))

	def on_submit(self):
		je = crear_journal_entry(self)
		if je:
			self.db_set("journal_entry", je.name)
		je_costo = crear_liberacion(self)
		if je_costo:
			self.db_set("journal_entry_costo", je_costo.name)
		if self.tipo == "Cierre":
			frappe.db.set_value(
				"Presupuesto de Proyecto",
				self.presupuesto,
				{"estado": "Cerrado", "fecha_cierre": self.fecha_periodo, "reconocimiento_cierre": self.name},
			)
			advertencias = verificar_saldos_de_cierre(self)
			if advertencias:
				frappe.msgprint("<br>".join(advertencias), title=_("Saldos después del cierre"), indicator="orange")
		self.actualizar_proceso()
		actualizar_resumen_presupuestos([self.presupuesto])

	def on_cancel(self):
		self.ignore_linked_doctypes = LIGADOS_IGNORADOS
		# the Proceso row links the Journal Entry too: unlink it first so a draft can be deleted
		self.actualizar_proceso(cancelado=True)
		for fieldname in ("journal_entry", "journal_entry_costo"):
			nombre = self.get(fieldname)
			if not nombre:
				continue
			je = frappe.get_doc("Journal Entry", nombre)
			self.db_set(fieldname, None)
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
		actualizar_resumen_presupuestos([self.presupuesto])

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
		"""Amounts are differences with everything recognized before, so they are submitted in date order."""
		otros = frappe.get_all(
			"Reconocimiento de Ingreso de Proyecto",
			filters={"project": self.project, "name": ["!=", self.name], "docstatus": ["<", 2]},
			fields=["name", "tipo", "periodo", "fecha_periodo", "docstatus"],
		)
		for otro in otros:
			if otro.docstatus == 1 and getdate(otro.fecha_periodo) > getdate(self.fecha_periodo):
				frappe.throw(
					_("Ya existe el reconocimiento {0} ({1}) del {2}, posterior a este.").format(
						get_link_to_form(self.doctype, otro.name), _(otro.tipo), frappe.format(otro.fecha_periodo, "Date")
					)
				)
			if otro.tipo == self.tipo == "Mensual" and otro.periodo == self.periodo:
				frappe.throw(
					_("Ya existe el reconocimiento {0} del período {1}.").format(get_link_to_form(self.doctype, otro.name), otro.periodo)
				)
			if otro.tipo == "Cierre" and otro.docstatus == 1:
				frappe.throw(_("El proyecto ya tiene el reconocimiento de cierre {0}.").format(get_link_to_form(self.doctype, otro.name)))

	def actualizar_proceso(self, cancelado=False):
		if not self.proceso or self.tipo != "Mensual":
			return
		valores = {"reconocimiento": None, "journal_entry": None} if cancelado else {
			"reconocimiento": self.name, "journal_entry": self.journal_entry
		}
		frappe.db.sql(
			"""update `tabDetalle de Proceso de Reconocimiento` set reconocimiento = %(reconocimiento)s,
			journal_entry = %(journal_entry)s where parent = %(proceso)s and project = %(project)s""",
			dict(valores, proceso=self.proceso, project=self.project),
		)
