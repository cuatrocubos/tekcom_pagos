import frappe

CATEGORIAS = (
	("Equipo", 10, 0),
	("Materiales", 20, 0),
	("Mano de Obra", 30, 0),
	("Otros", 40, 1),
)


def execute():
	"""Budget categories of the accountant's exercise. Accounting maps the expense accounts to them; any account
	left unmapped is counted under Otros (the default category)."""
	frappe.reload_doc("presupuestos", "doctype", "cuenta_de_categoria_de_presupuesto")
	frappe.reload_doc("presupuestos", "doctype", "categoria_de_presupuesto")
	for categoria, orden, predeterminada in CATEGORIAS:
		if frappe.db.exists("Categoria de Presupuesto", categoria):
			continue
		doc = frappe.new_doc("Categoria de Presupuesto")
		doc.categoria = categoria
		doc.orden = orden
		doc.es_predeterminada = predeterminada
		doc.insert(ignore_permissions=True)
