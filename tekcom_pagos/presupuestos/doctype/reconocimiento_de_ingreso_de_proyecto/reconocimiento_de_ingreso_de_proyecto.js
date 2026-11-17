// Copyright (c) 2026, Cuatrocubos Soluciones and contributors
// For license information, please see license.txt

frappe.ui.form.on("Reconocimiento de Ingreso de Proyecto", {
	setup(frm) {
		frm.set_query("presupuesto", () => ({ filters: { docstatus: 1, estado: "Activo" } }));
	},

	refresh(frm) {
		if (frm.doc.journal_entry) {
			frm.add_custom_button(__("Ver Asiento"), () => frappe.set_route("Form", "Journal Entry", frm.doc.journal_entry));
		}
		if (frm.doc.observaciones) {
			frm.dashboard.set_headline_alert(frappe.utils.escape_html(frm.doc.observaciones).replace(/\n/g, "<br>"), "orange");
		}
	},

	presupuesto(frm) {
		if (!frm.doc.presupuesto) return;
		frappe.db.get_value("Presupuesto de Proyecto", frm.doc.presupuesto, ["project", "company"]).then(({ message }) => {
			if (message) frm.set_value({ project: message.project, company: message.company });
		});
	},
});
