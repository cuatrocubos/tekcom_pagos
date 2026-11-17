// Copyright (c) 2026, Cuatrocubos Soluciones and contributors
// For license information, please see license.txt

frappe.ui.form.on("Categoria de Presupuesto", {
	setup(frm) {
		frm.set_query("account", "cuentas", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			return { filters: { company: row.company, root_type: "Expense" } };
		});
	},
});
