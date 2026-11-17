"""Project from cost center.

Most documents carry the project's cost center but not the project, so project costing, the GL by project and
the Presupuesto de Proyecto reports miss them. `set_project_from_cost_center` runs in `before_validate` (before the
standard validations, e.g. the Sales Invoice customer check) and fills an empty `project` from the cost center of
the header and of every child row that has both fields. It never overwrites a project already set.
"""

import frappe

CACHE_KEY = "tekcom_pagos:mapa_centro_costo_proyecto"


def get_project_map():
	"""{cost_center: {project, company, customer}} for cost centers linked from exactly one non-cancelled Project."""
	mapa = frappe.cache.get_value(CACHE_KEY)
	if mapa is None:
		mapa = {}
		repetidos = set()
		for p in frappe.get_all(
			"Project",
			filters={"status": ["!=", "Cancelled"], "cost_center": ["is", "set"]},
			fields=["name", "cost_center", "company", "customer"],
		):
			if p.cost_center in mapa:
				repetidos.add(p.cost_center)
			mapa[p.cost_center] = {"project": p.name, "company": p.company, "customer": p.customer}
		for cost_center in repetidos:
			# a cost center shared by two projects is ambiguous
			mapa.pop(cost_center, None)
		frappe.cache.set_value(CACHE_KEY, mapa, expires_in_sec=3600)
	return mapa


def clear_project_map(doc=None, method=None):
	frappe.cache.delete_value(CACHE_KEY)


def get_project_for_cost_center(cost_center, company=None, customer=None):
	if not cost_center:
		return None
	info = get_project_map().get(cost_center)
	if not info:
		return None
	if company and info["company"] and info["company"] != company:
		return None
	if customer and info["customer"] and info["customer"] != customer:
		# Sales Invoice / Sales Order / Delivery Note reject a project of another customer
		return None
	return info["project"]


def proyecto_de_compania(project, company):
	"""`project` when it belongs to `company`, else None: a project is only tagged in its own company's books."""
	if project and company and frappe.get_cached_value("Project", project, "company") == company:
		return project
	return None


def set_project_from_cost_center(doc, method=None):
	if doc.get("docstatus") == 2:
		return

	company = doc.get("company")
	customer = doc.get("customer") if doc.meta.has_field("customer") else None

	if doc.meta.has_field("project") and doc.meta.has_field("cost_center") and not doc.get("project"):
		project = get_project_for_cost_center(doc.get("cost_center"), company, customer)
		if project:
			doc.project = project

	for df in doc.meta.get_table_fields():
		child_meta = frappe.get_meta(df.options)
		if not (child_meta.has_field("project") and child_meta.has_field("cost_center")):
			continue
		for row in doc.get(df.fieldname) or []:
			if row.get("project"):
				continue
			project = get_project_for_cost_center(row.get("cost_center"), company, customer)
			if project:
				row.project = project
