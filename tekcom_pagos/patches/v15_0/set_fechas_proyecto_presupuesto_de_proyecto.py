import frappe


def execute():
	"""fecha_inicio / fecha_fin_estimada ahora vienen del proyecto (expected_start/end_date)."""
	frappe.db.sql(
		"""
		update `tabPresupuesto de Proyecto` p
		join `tabProject` pr on pr.name = p.project
		set p.fecha_inicio = pr.expected_start_date,
			p.fecha_fin_estimada = pr.expected_end_date
		"""
	)
