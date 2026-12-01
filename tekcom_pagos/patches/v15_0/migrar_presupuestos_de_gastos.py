import frappe
from frappe.utils import flt

# Presupuesto de Gastos is retired: Presupuesto de Proyecto is the only budget. Submitted budgets become draft
# Presupuestos de Proyecto (cost lines only, the old budget had no contract value), then both DocTypes are deleted.
# The old header total (presupuesto_total) could differ from its lines: an unassigned remainder becomes an Otros
# line so the cost total is kept; lines above the header total are kept as they are and the difference is noted.
# The tables are left in place (Frappe does not drop them), so the old data can still be read with SQL.
VIEJOS = ["Presupuesto de Gastos", "Detalle de Presupuesto de Gastos"]

# expense claim types used in the old budgets -> budget category; anything else goes to the default category
CATEGORIA_POR_TIPO = {
	"Materiales": "Materiales",
	"Suministros": "Materiales",
	"Pago de Acarreo, Ayudantes, Mano de obra no calificada": "Mano de Obra",
	"Servicio de Instalación": "Mano de Obra",
	"EQUIPO DE COMPUTO": "Equipo",
}


def execute():
	if frappe.db.table_exists("Presupuesto de Gastos") and frappe.db.table_exists("Presupuesto de Proyecto"):
		migrar()
	for doctype in VIEJOS:
		frappe.delete_doc("DocType", doctype, force=True, ignore_missing=True)
	frappe.db.delete("Property Setter", {"doc_type": ("in", VIEJOS)})


def migrar():
	categorias = set(frappe.get_all("Categoria de Presupuesto", filters={"disabled": 0}, pluck="name"))
	predeterminada = frappe.db.get_value("Categoria de Presupuesto", {"es_predeterminada": 1, "disabled": 0})
	if not predeterminada:
		print("migrar_presupuestos_de_gastos: no hay categoría predeterminada, nada migrado")
		return

	# budgets by project first, then by cost center (the project the CC is linked to); newest first
	viejos = frappe.db.sql(
		"""select g.name, g.owner, g.creation, g.presupuesto_contra, g.presupuesto_total,
			case when g.presupuesto_contra = 'Project' then g.project
				else (select min(p.name) from tabProject p where p.cost_center = g.cost_center
					having count(*) = 1) end as project
		from `tabPresupuesto de Gastos` g
		where g.docstatus = 1
		order by g.presupuesto_contra = 'Project' desc, g.creation desc""",
		as_dict=True,
	)
	tomados = set(frappe.get_all("Presupuesto de Proyecto", filters={"docstatus": ("<", 2)}, pluck="project"))
	creados = omitidos = 0
	for v in viejos:
		if not v.project or v.project in tomados:
			omitidos += 1
			continue
		partidas = {}
		for tipo, monto in frappe.db.sql(
			"""select expense_claim_type, monto from `tabDetalle de Presupuesto de Gastos`
			where parent = %s and parenttype = 'Presupuesto de Gastos' order by idx""",
			v.name,
		):
			categoria = CATEGORIA_POR_TIPO.get(tipo)
			categoria = categoria if categoria in categorias else predeterminada
			fila = partidas.setdefault(categoria, {"categoria": categoria, "costo": 0, "tipos": []})
			fila["costo"] += flt(monto)
			if tipo and tipo not in fila["tipos"]:
				fila["tipos"].append(tipo)
		if not partidas:
			omitidos += 1
			continue
		lineas = sum(f["costo"] for f in partidas.values())
		sin_asignar = flt(v.presupuesto_total) - lineas
		if sin_asignar >= 1:
			fila = partidas.setdefault(predeterminada, {"categoria": predeterminada, "costo": 0, "tipos": []})
			fila["costo"] += sin_asignar
			fila["tipos"].append("Presupuesto sin asignar")

		doc = frappe.new_doc("Presupuesto de Proyecto")
		doc.project = v.project
		doc.valor_contrato = 0
		doc.owner = v.owner
		doc.notas = "Migrado de Presupuesto de Gastos {0} ({1}, presupuesto total {2:,.2f}{3}). Ingrese el valor del contrato y el precio de venta por partida antes de enviar.".format(
			v.name,
			"por proyecto" if v.presupuesto_contra == "Project" else "por centro de costo",
			flt(v.presupuesto_total),
			f"; las partidas suman {lineas:,.2f}" if sin_asignar <= -1 else "",
		)
		for fila in sorted(partidas.values(), key=lambda f: f["categoria"]):
			doc.append(
				"partidas",
				{"categoria": fila["categoria"], "descripcion": ", ".join(fila["tipos"])[:140], "venta": 0, "costo": fila["costo"]},
			)
		doc.insert(ignore_permissions=True)
		frappe.db.set_value(doc.doctype, doc.name, "owner", v.owner, update_modified=False)
		tomados.add(v.project)
		creados += 1
	print(f"migrar_presupuestos_de_gastos: {creados} presupuestos de proyecto en borrador, {omitidos} omitidos")
