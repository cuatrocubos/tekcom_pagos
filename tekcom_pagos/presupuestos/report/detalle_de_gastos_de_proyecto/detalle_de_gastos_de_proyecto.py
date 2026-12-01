# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, getdate

from tekcom_pagos.presupuestos.costeo import get_resolvedor_de_categorias, sin_traslados_de_costo


def execute(filters=None):
	"""GL rows behind the Costo Incurrido of a project (same rules as costeo.get_costo_incurrido)."""
	filters = frappe._dict(filters or {})
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")
	desde = frappe.db.get_value(
		"Presupuesto de Proyecto", {"project": filters.project, "docstatus": 1}, "fecha_inicio_costos"
	)

	gle = frappe.qb.DocType("GL Entry")
	account = frappe.qb.DocType("Account")
	query = (
		frappe.qb.from_(gle)
		.join(account)
		.on(account.name == gle.account)
		.select(
			gle.posting_date, gle.voucher_type, gle.voucher_no, gle.account, gle.cost_center, gle.party_type,
			gle.party, gle.debit, gle.credit, gle.remarks,
		)
		.where(
			(gle.project == filters.project)
			& (gle.company == filters.company)
			& (gle.is_cancelled == 0)
			& (account.root_type == "Expense")
			& (gle.voucher_type != "Period Closing Voucher")
			& sin_traslados_de_costo(gle)
		)
		.orderby(gle.posting_date)
		.orderby(gle.creation)
	)
	if filters.from_date:
		query = query.where(gle.posting_date >= getdate(filters.from_date))
	if filters.to_date:
		query = query.where(gle.posting_date <= getdate(filters.to_date))
	if filters.account:
		query = query.where(gle.account == filters.account)

	resolver = get_resolvedor_de_categorias(filters.company)
	data = []
	for row in query.run(as_dict=True):
		row.categoria = resolver(row.account)
		if filters.categoria and row.categoria != filters.categoria:
			continue
		row.neto = flt(row.debit) - flt(row.credit)
		row.currency = currency
		row.no_cuenta = bool(desde and getdate(row.posting_date) < getdate(desde))
		data.append(row)

	return get_columns(), data


def get_columns():
	def moneda(fieldname, label):
		return {"fieldname": fieldname, "label": label, "fieldtype": "Currency", "options": "currency", "width": 120}

	return [
		{"fieldname": "posting_date", "label": _("Fecha"), "fieldtype": "Date", "width": 95},
		{"fieldname": "voucher_type", "label": _("Tipo"), "fieldtype": "Data", "width": 120},
		{"fieldname": "voucher_no", "label": _("Documento"), "fieldtype": "Dynamic Link", "options": "voucher_type", "width": 160},
		{"fieldname": "categoria", "label": _("Categoría"), "fieldtype": "Link", "options": "Categoria de Presupuesto", "width": 120},
		{"fieldname": "account", "label": _("Cuenta"), "fieldtype": "Link", "options": "Account", "width": 220},
		{"fieldname": "cost_center", "label": _("Centro de Costo"), "fieldtype": "Link", "options": "Cost Center", "width": 160},
		{"fieldname": "party", "label": _("Tercero"), "fieldtype": "Dynamic Link", "options": "party_type", "width": 120},
		moneda("debit", _("Débito")),
		moneda("credit", _("Crédito")),
		moneda("neto", _("Neto")),
		{"fieldname": "remarks", "label": _("Observaciones"), "fieldtype": "Data", "width": 250},
		{"fieldname": "party_type", "label": _("Tipo de Tercero"), "fieldtype": "Data", "hidden": 1},
		{"fieldname": "currency", "label": _("Moneda"), "fieldtype": "Link", "options": "Currency", "hidden": 1},
	]
