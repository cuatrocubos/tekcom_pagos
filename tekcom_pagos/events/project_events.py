import frappe
from frappe import _
from frappe.utils import get_link_to_form

from tekcom_pagos.events.proyecto_desde_centro_de_costo import clear_project_map


def validate_cost_center_unico(doc, method=None):
	"""A cost center identifies one project. Checked only when it changes: the daily Project job re-saves every
	project and must not stop on the cost centers already shared before this check existed."""
	if not doc.cost_center or doc.status == "Cancelled":
		return
	if not (doc.is_new() or doc.has_value_changed("cost_center")):
		return

	otro = frappe.db.get_value(
		"Project",
		{"cost_center": doc.cost_center, "name": ["!=", doc.name], "status": ["!=", "Cancelled"]},
		"name",
	)
	if otro:
		frappe.throw(
			_("El Centro de Costo {0} ya está asignado al proyecto {1}.").format(
				frappe.bold(doc.cost_center), get_link_to_form("Project", otro)
			)
		)


def on_project_change(doc, method=None):
	clear_project_map()
