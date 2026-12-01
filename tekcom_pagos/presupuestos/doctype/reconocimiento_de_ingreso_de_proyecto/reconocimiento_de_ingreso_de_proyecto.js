// Copyright (c) 2026, Cuatrocubos Soluciones and contributors
// For license information, please see license.txt

frappe.ui.form.on("Reconocimiento de Ingreso de Proyecto", {
	setup(frm) {
		frm.set_query("presupuesto", () => ({ filters: { docstatus: 1, estado: "Activo" } }));
	},

	refresh(frm) {
		// rows come from the budget (avance) and from the deferred cost (liberación): only amounts are edited
		for (const tabla of ["avance", "liberacion"]) {
			frm.set_df_property(tabla, "cannot_add_rows", true);
			frm.set_df_property(tabla, "cannot_delete_rows", true);
		}
		frm.toggle_enable("tipo", frm.is_new());

		if (frm.doc.journal_entry) {
			frm.add_custom_button(__("Asiento de Ingreso"), () => frappe.set_route("Form", "Journal Entry", frm.doc.journal_entry), __("Ver"));
		}
		if (frm.doc.journal_entry_costo) {
			frm.add_custom_button(__("Asiento de Costo"), () => frappe.set_route("Form", "Journal Entry", frm.doc.journal_entry_costo), __("Ver"));
		}
		if (frm.doc.observaciones) {
			frm.dashboard.set_headline_alert(frappe.utils.escape_html(frm.doc.observaciones).replace(/\n/g, "<br>"), "orange");
		}
		if (frm.doc.docstatus === 0 && frm.doc.tipo === "Mensual" && !frm.is_new()) {
			frm.set_intro(__("Ingrese el % de avance acumulado de cada categoría y guarde. Contabilidad lo envía desde el Proceso de Reconocimiento."), "blue");
		}
	},

	presupuesto(frm) {
		if (!frm.doc.presupuesto) return;
		frappe.db.get_value("Presupuesto de Proyecto", frm.doc.presupuesto, ["project", "company"]).then(({ message }) => {
			if (message) frm.set_value({ project: message.project, company: message.company });
		});
	},
});

frappe.ui.form.on("Avance de Categoria de Reconocimiento", {
	porcentaje_avance(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		frappe.model.set_value(cdt, cdn, "ingreso_devengado", flt((flt(row.venta) * flt(row.porcentaje_avance)) / 100, 2));
	},
});

frappe.ui.form.on("Liberacion de Costo de Reconocimiento", {
	monto(frm) {
		frm.set_value("total_liberacion", (frm.doc.liberacion || []).reduce((s, r) => s + flt(r.monto), 0));
	},
});
