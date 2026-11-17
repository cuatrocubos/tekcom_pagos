# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class CategoriadePresupuesto(Document):
	def validate(self):
		self.validate_predeterminada()
		self.validate_cuentas()

	def validate_predeterminada(self):
		if self.es_predeterminada and not self.disabled:
			otra = frappe.db.get_value(
				"Categoria de Presupuesto", {"es_predeterminada": 1, "disabled": 0, "name": ["!=", self.name]}
			)
			if otra:
				frappe.throw(_("La categoría {0} ya es la predeterminada.").format(frappe.bold(otra)))

	def validate_cuentas(self):
		"""An account (or a group above/below it) is mapped to one category per company: otherwise its cost would
		depend on which mapping is more specific, which is hard to see."""
		propias = set()
		for row in self.cuentas:
			company, root_type = frappe.get_cached_value("Account", row.account, ["company", "root_type"])
			if company != row.company:
				frappe.throw(_("Fila {0}: la cuenta {1} no es de {2}.").format(row.idx, row.account, row.company))
			if root_type != "Expense":
				frappe.throw(_("Fila {0}: la cuenta {1} no es de gasto.").format(row.idx, row.account))
			if row.account in propias:
				frappe.throw(_("Fila {0}: la cuenta {1} está repetida.").format(row.idx, row.account))
			propias.add(row.account)

			otra = frappe.db.get_value(
				"Cuenta de Categoria de Presupuesto",
				{"account": row.account, "parent": ["!=", self.name], "parenttype": "Categoria de Presupuesto"},
				"parent",
			)
			if otra:
				frappe.throw(_("Fila {0}: la cuenta {1} ya está en la categoría {2}.").format(row.idx, row.account, frappe.bold(otra)))
