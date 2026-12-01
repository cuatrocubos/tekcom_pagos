# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, getdate

from tekcom_pagos.presupuestos.diferimiento import TIPO_DIFERIMIENTO, TIPOS_COSTO, get_mapa_proyectos_en_proceso


def execute(filters=None):
	"""Purchase Invoice cost moved to proyectos en proceso (Diferimiento) and back to the expense (Liberación),
	one row per expense account of each entry, with the running balance per project. Draft entries are included
	(marked) because a release waiting for approval is already counted by the Reconocimiento."""
	filters = frappe._dict(filters or {})
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")
	condiciones, valores = ["je.docstatus < 2", "je.company = %(company)s", "je.tipo_asiento_presupuesto in %(tipos)s", "acc.root_type = 'Expense'"], {
		"company": filters.company,
		"tipos": [filters.tipo] if filters.tipo else list(TIPOS_COSTO),
	}
	if filters.project:
		condiciones.append("jea.project = %(project)s")
		valores["project"] = filters.project
	if filters.presupuesto:
		condiciones.append("je.presupuesto_de_proyecto = %(presupuesto)s")
		valores["presupuesto"] = filters.presupuesto
	if filters.to_date:
		condiciones.append("je.posting_date <= %(to_date)s")
		valores["to_date"] = getdate(filters.to_date)
	if not filters.incluir_borradores:
		condiciones.append("je.docstatus = 1")

	rows = frappe.db.sql(
		f"""
		select je.posting_date, je.name journal_entry, je.docstatus, je.tipo_asiento_presupuesto tipo,
			je.factura_de_compra_diferida factura, pi.supplier_name proveedor, pi.posting_date fecha_factura,
			je.reconocimiento_de_ingreso_de_proyecto reconocimiento, jea.project, jea.account cuenta_gasto,
			sum(jea.credit - jea.debit) monto
		from `tabJournal Entry Account` jea
		join `tabJournal Entry` je on je.name = jea.parent
		join `tabAccount` acc on acc.name = jea.account
		left join `tabPurchase Invoice` pi on pi.name = je.factura_de_compra_diferida
		where {" and ".join(condiciones)}
		group by je.name, jea.project, jea.account
		order by jea.project, je.posting_date, je.creation, jea.account
		""",
		valores,
		as_dict=True,
	)

	mapa = get_mapa_proyectos_en_proceso(filters.company)
	saldos, data = {}, []
	for r in rows:
		saldos[r.project] = flt(saldos.get(r.project)) + flt(r.monto)
		r.update(
			cuenta_proyecto_en_proceso=mapa.get(r.cuenta_gasto),
			diferido=flt(r.monto) if r.tipo == TIPO_DIFERIMIENTO else 0,
			liberado=-flt(r.monto) if r.tipo != TIPO_DIFERIMIENTO else 0,
			saldo=saldos[r.project],
			estado=_("Borrador") if r.docstatus == 0 else _("Enviado"),
			currency=currency,
		)
		if filters.from_date and getdate(r.posting_date) < getdate(filters.from_date):
			continue
		data.append(r)

	return get_columns(), data, None, None, get_resumen(data, saldos, currency)


def get_resumen(data, saldos, currency):
	if not data:
		return None
	return [
		{"label": _("Diferido"), "value": sum(flt(r.diferido) for r in data), "datatype": "Currency", "currency": currency},
		{"label": _("Liberado"), "value": sum(flt(r.liberado) for r in data), "datatype": "Currency", "currency": currency},
		{"label": _("Saldo en Proyectos en Proceso"), "value": sum(saldos.values()), "datatype": "Currency", "currency": currency, "indicator": "Blue"},
	]


def get_columns():
	def moneda(fieldname, label):
		return {"fieldname": fieldname, "label": label, "fieldtype": "Currency", "options": "currency", "width": 120}

	return [
		{"fieldname": "posting_date", "label": _("Fecha"), "fieldtype": "Date", "width": 95},
		{"fieldname": "project", "label": _("Proyecto"), "fieldtype": "Link", "options": "Project", "width": 90},
		{"fieldname": "tipo", "label": _("Tipo"), "fieldtype": "Data", "width": 150},
		{"fieldname": "journal_entry", "label": _("Asiento"), "fieldtype": "Link", "options": "Journal Entry", "width": 150},
		{"fieldname": "estado", "label": _("Estado"), "fieldtype": "Data", "width": 80},
		{"fieldname": "factura", "label": _("Factura de Compra"), "fieldtype": "Link", "options": "Purchase Invoice", "width": 140},
		{"fieldname": "fecha_factura", "label": _("Fecha Factura"), "fieldtype": "Date", "width": 95},
		{"fieldname": "proveedor", "label": _("Proveedor"), "fieldtype": "Data", "width": 180},
		{"fieldname": "reconocimiento", "label": _("Reconocimiento"), "fieldtype": "Link", "options": "Reconocimiento de Ingreso de Proyecto", "width": 130},
		{"fieldname": "cuenta_gasto", "label": _("Cuenta de Gasto"), "fieldtype": "Link", "options": "Account", "width": 220},
		{"fieldname": "cuenta_proyecto_en_proceso", "label": _("Cuenta de Proyecto en Proceso"), "fieldtype": "Link", "options": "Account", "width": 220},
		moneda("diferido", _("Diferido")),
		moneda("liberado", _("Liberado")),
		moneda("saldo", _("Saldo")),
		{"fieldname": "currency", "label": _("Moneda"), "fieldtype": "Link", "options": "Currency", "hidden": 1},
	]
