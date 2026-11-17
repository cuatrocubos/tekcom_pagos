import frappe
from frappe.utils import add_months, get_last_day, today

from tekcom_pagos.presupuestos.costeo import actualizar_resumen_presupuestos
from tekcom_pagos.presupuestos.reconocimiento import get_periodo


def crear_procesos_mensuales():
	"""Monthly: create and calculate the Proceso of the previous month for each company that asks for it.
	Journal Entries are never generated here; accounting reviews the Proceso and clicks Generar."""
	fecha = get_last_day(add_months(today(), -1))
	periodo = get_periodo(fecha)
	companies = frappe.get_all(
		"Predeterminados Pagos y Viaticos",
		filters={
			"parent": "Configuraciones de Pagos y Viaticos",
			"parentfield": "predeterminados_de_pagos_y_viaticos",
			"generar_proceso_reconocimiento_mensual": 1,
		},
		pluck="company",
	)
	for company in companies:
		if frappe.db.exists("Proceso de Reconocimiento de Ingresos", {"company": company, "periodo": periodo}):
			continue
		if not frappe.db.exists("Presupuesto de Proyecto", {"company": company, "docstatus": 1, "estado": "Activo"}):
			continue
		try:
			proceso = frappe.new_doc("Proceso de Reconocimiento de Ingresos")
			proceso.company = company
			proceso.fecha_periodo = fecha
			proceso.generado_automaticamente = 1
			proceso.flags.ignore_permissions = True
			proceso.insert()
			proceso.flags.ignore_permissions = True
			proceso.calcular()
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Proceso de reconocimiento {company} {periodo}")


def actualizar_resumenes():
	"""Daily: refresh the stored summary of active budgets (list view / number cards)."""
	presupuestos = frappe.get_all("Presupuesto de Proyecto", filters={"docstatus": 1, "estado": "Activo"}, pluck="name")
	if presupuestos:
		actualizar_resumen_presupuestos(presupuestos)
