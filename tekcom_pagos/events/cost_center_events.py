import re

import frappe

from tekcom_pagos.events.proyecto_desde_centro_de_costo import clear_project_map

PROYECTO_EN_NOMBRE = re.compile(r"\bP-\d{4}\b")


def link_project_after_insert(doc, method=None):
	"""New cost centers are named after their project (`2626-2601 - P-2691 ...`): link the project when it has none."""
	if doc.is_group:
		return
	encontrados = set(PROYECTO_EN_NOMBRE.findall(doc.cost_center_name or doc.name))
	if len(encontrados) != 1:
		return

	project = encontrados.pop()
	datos = frappe.db.get_value("Project", project, ["cost_center", "company", "status"], as_dict=True)
	if not datos or datos.cost_center or datos.company != doc.company or datos.status == "Cancelled":
		return
	if frappe.db.exists("Project", {"cost_center": doc.name}):
		return

	frappe.db.set_value("Project", project, "cost_center", doc.name)
	clear_project_map()
	frappe.msgprint(frappe._("Centro de Costo asignado al proyecto {0}.").format(project), alert=True)
