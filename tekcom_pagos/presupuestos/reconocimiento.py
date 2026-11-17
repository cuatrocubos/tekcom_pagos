"""Monthly recognition of project income to be perceived (cost-to-cost).

    % avance            = cost incurred to date / budgeted cost (capped at 100%)
    ingreso devengado   = % avance × contract value
    por percibir        = max(0, ingreso devengado − billed to date)
    monto del mes       = por percibir − recognized before

Billed amounts are subtracted so a Sales Invoice issued during the project is not counted twice: once the final
invoice is issued the next run (or the Cierre) brings the accumulated amount back to zero, which is the reversal
in the accountant's exercise.

The Journal Entry is always left as a draft: Dr Proyectos en Proceso / Cr Reconocimiento de Ingreso (reversed when
the amount is negative), every row with the project and its cost center.
"""

import frappe
from frappe import _
from frappe.utils import flt, get_last_day, getdate

from tekcom_pagos.presupuestos.costeo import (
	get_costo_incurrido,
	get_facturado,
	get_reconocido,
	porcentaje_avance,
)
from tekcom_pagos.tekcom_pagos.doctype.configuraciones_de_pagos_y_viaticos.configuraciones_de_pagos_y_viaticos import (
	get_cuentas_reconocimiento,
)
from tekcom_pagos.viaticos.doctype.liquidacion_de_viaticos.liquidacion_de_viaticos import get_fecha_contabilizacion


def get_periodo(fecha):
	fecha = getdate(fecha)
	return f"{fecha.year:04d}-{fecha.month:02d}"


def get_fin_de_periodo(fecha):
	return get_last_day(getdate(fecha))


def get_posting_date(fecha, company):
	return get_fecha_contabilizacion(getdate(fecha), [company], "Journal Entry")


def calcular_reconocimiento(presupuesto, fecha_periodo, tipo="Mensual", excluir=None):
	"""Numbers of the recognition of `presupuesto` (doc or dict) up to `fecha_periodo`."""
	project = presupuesto.project
	company = presupuesto.company
	fecha_periodo = getdate(fecha_periodo)

	incurrido = flt(
		get_costo_incurrido([project], company, hasta=fecha_periodo, desde=presupuesto.fecha_inicio_costos).get(project)
	)
	costo = flt(presupuesto.total_costo)
	contrato = flt(presupuesto.valor_contrato)
	pct = porcentaje_avance(incurrido, costo)
	devengado = flt(pct * contrato, 2)
	facturado = flt(get_facturado([project], company, hasta=fecha_periodo).get(project), 2)
	anterior = flt(get_reconocido([project], excluir=excluir).get(project), 2)

	if tipo == "Cierre":
		acumulado = 0.0
	else:
		acumulado = max(0.0, flt(devengado - facturado, 2))

	advertencias = []
	if costo <= 0:
		advertencias.append(_("El presupuesto no tiene costo: no se reconoce ingreso."))
	elif incurrido > costo:
		advertencias.append(_("El costo incurrido excede el presupuesto; el avance se limita a 100%. Revise el presupuesto."))
	if facturado and tipo != "Cierre":
		if facturado >= contrato:
			advertencias.append(_("El contrato ya está facturado: considere cerrar el presupuesto."))
		elif facturado > devengado:
			advertencias.append(_("Lo facturado excede el ingreso devengado."))
	if not presupuesto.cost_center:
		advertencias.append(_("El proyecto no tiene centro de costo."))

	posting_date = get_posting_date(fecha_periodo, company)
	if posting_date != fecha_periodo:
		advertencias.append(_("Período cerrado: se contabiliza el {0}.").format(frappe.format(posting_date, "Date")))

	return frappe._dict(
		project=project,
		presupuesto=presupuesto.name,
		company=company,
		fecha_periodo=fecha_periodo,
		periodo=get_periodo(fecha_periodo),
		posting_date=posting_date,
		cost_center=presupuesto.cost_center,
		valor_contrato=contrato,
		costo_presupuestado=costo,
		costo_incurrido_acumulado=incurrido,
		porcentaje_avance=flt(pct * 100, 2),
		ingreso_devengado=devengado,
		facturado_a_la_fecha=facturado,
		ingreso_reconocido_acumulado_anterior=anterior,
		ingreso_reconocido_acumulado=acumulado,
		monto_del_mes=flt(acumulado - anterior, 2),
		advertencias=advertencias,
	)


def crear_journal_entry(reconocimiento):
	"""Draft Journal Entry of a submitted Reconocimiento de Ingreso de Proyecto. Never submitted here."""
	monto = flt(reconocimiento.monto_del_mes, 2)
	if not monto:
		return None

	if reconocimiento.tipo == "Cierre":
		titulo = _("Cierre de reconocimiento de ingreso {0}").format(reconocimiento.project)
	else:
		titulo = _("Reconocimiento de ingreso {0} {1}").format(reconocimiento.project, reconocimiento.periodo)

	detalle = _("Avance {0}% | costo {1} de {2} | contrato {3} | facturado {4}").format(
		flt(reconocimiento.porcentaje_avance, 2),
		frappe.format(reconocimiento.costo_incurrido_acumulado, "Currency"),
		frappe.format(reconocimiento.costo_presupuestado, "Currency"),
		frappe.format(reconocimiento.valor_contrato, "Currency"),
		frappe.format(reconocimiento.facturado_a_la_fecha, "Currency"),
	)

	je = frappe.new_doc("Journal Entry")
	je.voucher_type = "Journal Entry"
	je.company = reconocimiento.company
	je.posting_date = reconocimiento.posting_date
	je.title = titulo
	je.user_remark = f"{titulo}\n{reconocimiento.name}\n{detalle}"
	je.reconocimiento_de_ingreso_de_proyecto = reconocimiento.name

	activo, ingreso = ("debit_in_account_currency", "credit_in_account_currency")
	if monto < 0:
		activo, ingreso = ingreso, activo
	comun = {"project": reconocimiento.project, "cost_center": reconocimiento.cost_center, "user_remark": detalle}
	je.append("accounts", dict(comun, account=reconocimiento.cuenta_activo, **{activo: abs(monto)}))
	je.append("accounts", dict(comun, account=reconocimiento.cuenta_ingreso, **{ingreso: abs(monto)}))

	je.flags.ignore_permissions = True
	je.insert()
	return je


def get_cuentas(company):
	return get_cuentas_reconocimiento(company)


def crear_reconocimiento(presupuesto, fecha_periodo, tipo="Mensual", proceso=None, submit=True):
	doc = frappe.new_doc("Reconocimiento de Ingreso de Proyecto")
	doc.presupuesto = presupuesto.name
	doc.project = presupuesto.project
	doc.company = presupuesto.company
	doc.tipo = tipo
	doc.fecha_periodo = fecha_periodo
	doc.proceso = proceso
	doc.flags.ignore_permissions = True
	doc.insert()
	if submit:
		doc.submit()
	return doc
