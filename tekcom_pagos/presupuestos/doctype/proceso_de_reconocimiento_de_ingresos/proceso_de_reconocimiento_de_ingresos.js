// Copyright (c) 2026, Cuatrocubos Soluciones and contributors
// For license information, please see license.txt

frappe.ui.form.on("Proceso de Reconocimiento de Ingresos", {
	refresh(frm) {
		frm.set_df_property("detalle", "cannot_add_rows", true);
		frm.set_df_property("detalle", "cannot_delete_rows", true);
		if (frm.is_new()) return;

		frm.add_custom_button(__("Calcular"), () => {
			frm.call({ doc: frm.doc, method: "calcular", freeze: true, freeze_message: __("Calculando...") }).then(() =>
				frm.reload_doc()
			);
		});

		const pendientes = (frm.doc.detalle || []).filter((r) => r.incluir && !r.reconocimiento && r.borrador);
		if (pendientes.length) {
			const total = pendientes.reduce((s, r) => s + flt(r.monto_del_mes), 0);
			frm.add_custom_button(__("Generar Asientos"), () => {
				frappe.confirm(
					__("Se enviarán {0} reconocimientos (recalculados con el avance registrado) y se crearán sus asientos en borrador; total calculado {1}. ¿Continuar?", [
						pendientes.length,
						format_currency(total, erpnext.get_currency(frm.doc.company)),
					]),
					() =>
						frm
							.call({ doc: frm.doc, method: "generar", freeze: true, freeze_message: __("Generando...") })
							.then(({ message }) => {
								if (message && message.errores && message.errores.length) {
									frappe.msgprint(
										__("No se generaron: {0}. Vea la columna Advertencias.", [message.errores.join(", ")]),
										__("Con errores")
									);
								}
								frm.reload_doc();
							})
				);
			}).addClass("btn-primary");
		}

		if ((frm.doc.detalle || []).some((r) => r.borrador && !r.reconocimiento)) {
			frm.add_custom_button(
				__("Avances por Registrar"),
				() => frappe.set_route("List", "Reconocimiento de Ingreso de Proyecto", { proceso: frm.doc.name, docstatus: 0 }),
				__("Ver")
			);
		}

		if ((frm.doc.detalle || []).some((r) => r.reconocimiento)) {
			frm.add_custom_button(
				__("Reconocimientos"),
				() => frappe.set_route("List", "Reconocimiento de Ingreso de Proyecto", { proceso: frm.doc.name }),
				__("Ver")
			);
			frm.add_custom_button(
				__("Asientos"),
				() =>
					frappe.set_route("List", "Journal Entry", {
						name: ["in", frm.doc.detalle.filter((r) => r.journal_entry).map((r) => r.journal_entry)],
					}),
				__("Ver")
			);
		}
	},
});
