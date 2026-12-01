# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_link_to_form

from tekcom_pagos.presupuestos.costeo import get_presupuestos
from tekcom_pagos.presupuestos.reconocimiento import (
	DOCTYPE,
	get_cuentas,
	get_o_crear_borrador_mensual,
	get_fin_de_periodo,
	get_periodo,
	get_posting_date,
)


class ProcesodeReconocimientodeIngresos(Document):
	def autoname(self):
		abbr = frappe.get_cached_value("Company", self.company, "abbr")
		self.name = f"PRI-{abbr}-{get_periodo(self.fecha_periodo)}"

	def validate(self):
		self.fecha_periodo = get_fin_de_periodo(self.fecha_periodo)
		self.periodo = get_periodo(self.fecha_periodo)
		self.posting_date = get_posting_date(self.fecha_periodo, self.company)
		if self.is_new() and frappe.db.exists(self.doctype, {"company": self.company, "periodo": self.periodo}):
			frappe.throw(_("Ya existe un proceso de {0} para {1}.").format(self.periodo, self.company))
		self.total_monto_del_mes = sum(flt(row.monto_del_mes) for row in self.detalle if row.incluir)

	@frappe.whitelist()
	def calcular(self):
		"""(Re)compute a row per active budget of the company. Each project gets a draft Mensual (pre-filled with the
		previous progress) where it enters this month's progress; recalculating refreshes the drafts. Rows already
		generated are kept as they are."""
		self.check_permission("write")
		get_cuentas(self.company)
		generadas = {row.project: row for row in self.detalle if row.reconocimiento}
		incluir_anterior = {row.project: row.incluir for row in self.detalle}

		self.set("detalle", [])
		for project, presupuesto in sorted(get_presupuestos(company=self.company, estados=("Activo",)).items()):
			if project in generadas:
				self.append("detalle", generadas[project].as_dict(no_default_fields=True))
				continue
			if not presupuesto.reconocer_ingresos:
				continue

			existente = frappe.db.get_value(
				DOCTYPE,
				{"project": project, "periodo": self.periodo, "tipo": "Mensual", "docstatus": 1},
				["name", "journal_entry", "monto_del_mes"],
				as_dict=True,
			)
			if existente:
				self.append("detalle", {
					"project": project, "presupuesto": presupuesto.name, "incluir": 0,
					"monto_del_mes": existente.monto_del_mes, "reconocimiento": existente.name,
					"journal_entry": existente.journal_entry,
					"advertencia": _("Ya reconocido en {0}.").format(existente.name),
				})
				continue

			posterior = frappe.db.get_value(
				DOCTYPE, {"project": project, "docstatus": 1, "fecha_periodo": [">", self.fecha_periodo]}, "name"
			)
			if posterior:
				self.append("detalle", {
					"project": project, "presupuesto": presupuesto.name, "incluir": 0,
					"advertencia": _("Existe un reconocimiento posterior ({0}).").format(posterior),
				})
				continue

			frappe.db.savepoint("borrador_reconocimiento")
			try:
				borrador = get_o_crear_borrador_mensual(frappe.get_doc("Presupuesto de Proyecto", presupuesto.name), self.fecha_periodo, self.name)
				if not borrador.is_new():
					borrador.proceso = self.name
					borrador.flags.ignore_permissions = True
					borrador.save()
			except Exception as e:
				frappe.db.rollback(save_point="borrador_reconocimiento")
				frappe.clear_messages()
				self.append("detalle", {
					"project": project, "presupuesto": presupuesto.name, "incluir": 0,
					"advertencia": _("Error: {0}").format(frappe.utils.strip_html(str(e))),
				})
				continue

			self.append("detalle", {
				"incluir": 0 if not flt(borrador.monto_del_mes) else incluir_anterior.get(project, 1),
				"project": project,
				"presupuesto": presupuesto.name,
				"borrador": borrador.name,
				"valor_contrato": borrador.valor_contrato,
				"costo_presupuestado": borrador.costo_presupuestado,
				"costo_incurrido_acumulado": borrador.costo_incurrido_acumulado,
				"porcentaje_avance": borrador.porcentaje_avance,
				"ingreso_devengado": borrador.ingreso_devengado,
				"facturado": borrador.facturado_a_la_fecha,
				"reconocido_anterior": borrador.ingreso_reconocido_acumulado_anterior,
				"reconocido_acumulado": borrador.ingreso_reconocido_acumulado,
				"monto_del_mes": borrador.monto_del_mes,
				"advertencia": borrador.observaciones,
			})

		self.estado = "Calculado"
		self.save()
		return len(self.detalle)

	@frappe.whitelist()
	def generar(self):
		"""Submit the draft Mensual of each included row (which creates its draft Journal Entry). The draft is
		recalculated on submit, so progress entered after the last Calcular counts. A failing row is skipped and its
		error written in the row; the others go on."""
		frappe.has_permission(DOCTYPE, "submit", throw=True)
		if self.is_dirty_detalle():
			self.save()

		creados, errores = [], []
		for row in self.detalle:
			if not row.incluir or row.reconocimiento or not row.borrador:
				continue
			frappe.db.savepoint("reconocimiento_proyecto")
			try:
				rip = frappe.get_doc(DOCTYPE, row.borrador)
				rip.proceso = self.name
				rip.flags.ignore_permissions = True
				rip.submit()
				row.reconocimiento = rip.name
				row.journal_entry = rip.journal_entry
				row.monto_del_mes = rip.monto_del_mes
				row.porcentaje_avance = rip.porcentaje_avance
				creados.append(rip.name)
			except Exception as e:
				frappe.db.rollback(save_point="reconocimiento_proyecto")
				frappe.clear_messages()
				row.advertencia = "\n".join(filter(None, [row.advertencia, _("Error: {0}").format(frappe.utils.strip_html(str(e)))]))
				errores.append(row.project)
				frappe.log_error(title=f"Reconocimiento de ingreso {row.project} {self.periodo}", reference_doctype=self.doctype, reference_name=self.name)

		pendientes = [row for row in self.detalle if row.incluir and not row.reconocimiento and row.borrador]
		self.estado = "Generado" if not pendientes else "Calculado"
		self.save()
		return {"creados": creados, "errores": errores}

	def is_dirty_detalle(self):
		guardado = {r.name: r.incluir for r in frappe.get_all(
			"Detalle de Proceso de Reconocimiento", filters={"parent": self.name}, fields=["name", "incluir"]
		)}
		return any(guardado.get(row.name) != row.incluir for row in self.detalle)
