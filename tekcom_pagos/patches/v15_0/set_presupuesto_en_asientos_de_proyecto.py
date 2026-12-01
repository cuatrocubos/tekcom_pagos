import frappe


def execute():
	"""Journal Entries made by the project budget get the budget they belong to (for its Connections):
	recognition entries from their Reconocimiento, deferrals from the budget of their only project."""
	if not frappe.db.has_column("Journal Entry", "presupuesto_de_proyecto"):
		# patches run before fixtures are synced; the custom field is needed now
		from frappe.utils.fixtures import sync_fixtures

		sync_fixtures("tekcom_pagos")
	frappe.db.sql(
		"""update `tabJournal Entry` je
		join `tabReconocimiento de Ingreso de Proyecto` rip on rip.name = je.reconocimiento_de_ingreso_de_proyecto
		set je.presupuesto_de_proyecto = rip.presupuesto
		where ifnull(je.presupuesto_de_proyecto, '') = ''"""
	)
	pendientes = frappe.get_all(
		"Journal Entry",
		filters={"tipo_asiento_presupuesto": "Diferimiento de Costo", "presupuesto_de_proyecto": ["is", "not set"]},
		pluck="name",
	)
	for name in pendientes:
		projects = set(frappe.get_all("Journal Entry Account", filters={"parent": name}, pluck="project"))
		if len(projects) != 1:
			continue
		presupuesto = frappe.db.get_value(
			"Presupuesto de Proyecto", {"project": projects.pop(), "docstatus": 1}, "name", order_by="creation desc"
		)
		if presupuesto:
			frappe.db.set_value("Journal Entry", name, "presupuesto_de_proyecto", presupuesto, update_modified=False)
