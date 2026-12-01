import frappe


def execute():
	"""Completa customer_name (nuevo, fetch de customer) en presupuestos existentes."""
	frappe.db.sql(
		"""
		update `tabPresupuesto de Proyecto` p
		join `tabCustomer` c on c.name = p.customer
		set p.customer_name = c.customer_name
		where ifnull(p.customer_name, '') = ''
		"""
	)
