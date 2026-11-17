// Copyright (c) 2026, Cuatrocubos Soluciones and contributors
// For license information, please see license.txt

const METODO = "tekcom_pagos.presupuestos.doctype.presupuesto_de_proyecto.presupuesto_de_proyecto";

frappe.ui.form.on("Presupuesto de Proyecto", {
	setup(frm) {
		frm.set_query("project", () => ({ filters: { status: ["!=", "Cancelled"] } }));
		frm.set_query("sales_order", () => {
			const filters = { docstatus: 1 };
			if (frm.doc.company) filters.company = frm.doc.company;
			if (frm.doc.customer) filters.customer = frm.doc.customer;
			return { filters };
		});
		frm.set_query("categoria", "partidas", () => ({ filters: { disabled: 0 } }));
	},

	refresh(frm) {
		if (frm.doc.docstatus !== 1) return;

		if (flt(frm.doc.facturado) > 0 && frm.doc.estado === "Activo") {
			frm.dashboard.set_headline_alert(
				__("El proyecto ya tiene facturas por {0}. Cierre el presupuesto cuando se entregue el proyecto.", [
					format_currency(frm.doc.facturado, frm.doc.currency),
				]),
				"red"
			);
		}

		frm.add_custom_button(__("Actualizar Resumen"), () => {
			frappe.call({ method: `${METODO}.actualizar_resumen`, args: { name: frm.doc.name } }).then(() => frm.reload_doc());
		});
		frm.add_custom_button(
			__("Presupuesto vs Ejecución"),
			() => frappe.set_route("query-report", "Presupuesto vs Ejecucion de Proyectos", {
				company: frm.doc.company,
				project: frm.doc.project,
				por_categoria: 1,
			}),
			__("Ver")
		);
		frm.add_custom_button(
			__("Detalle de Gastos"),
			() => frappe.set_route("query-report", "Detalle de Gastos de Proyecto", {
				company: frm.doc.company,
				project: frm.doc.project,
			}),
			__("Ver")
		);
		frm.add_custom_button(
			__("Reconocimientos"),
			() => frappe.set_route("List", "Reconocimiento de Ingreso de Proyecto", { project: frm.doc.project }),
			__("Ver")
		);

		if (frm.doc.estado === "Activo") {
			frm.add_custom_button(__("Cerrar Presupuesto"), () => cerrar_presupuesto(frm));
		} else if (frm.doc.estado === "Cerrado") {
			frm.add_custom_button(__("Reabrir Presupuesto"), () => {
				frappe.confirm(__("¿Reabrir el presupuesto?"), () =>
					frappe.call({ method: `${METODO}.reabrir_presupuesto`, args: { name: frm.doc.name } }).then(() => frm.reload_doc())
				);
			});
		}
	},

	sales_order(frm) {
		if (!frm.doc.sales_order) return;
		frappe.db.get_value("Sales Order", frm.doc.sales_order, ["base_net_total", "customer"]).then(({ message }) => {
			if (!message) return;
			if (!frm.doc.customer) frm.set_value("customer", message.customer);
			if (!flt(frm.doc.valor_contrato) || flt(frm.doc.valor_contrato) !== flt(message.base_net_total)) {
				frm.set_value("valor_contrato", message.base_net_total);
			}
		});
	},
});

frappe.ui.form.on("Partida de Presupuesto de Proyecto", {
	venta: calcular_totales,
	costo: calcular_totales,
	partidas_remove: calcular_totales,
});

function calcular_totales(frm, cdt, cdn) {
	if (cdt && cdn && locals[cdt] && locals[cdt][cdn]) {
		const row = locals[cdt][cdn];
		frappe.model.set_value(cdt, cdn, "margen", flt(row.venta) ? ((flt(row.venta) - flt(row.costo)) / flt(row.venta)) * 100 : 0);
	}
	const venta = (frm.doc.partidas || []).reduce((s, r) => s + flt(r.venta), 0);
	const costo = (frm.doc.partidas || []).reduce((s, r) => s + flt(r.costo), 0);
	frm.set_value("total_venta", venta);
	frm.set_value("total_costo", costo);
	frm.set_value("utilidad_estimada", venta - costo);
	frm.set_value("margen_estimado", venta ? ((venta - costo) / venta) * 100 : 0);
}

function cerrar_presupuesto(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Cerrar Presupuesto"),
		fields: [
			{
				fieldname: "fecha_cierre",
				fieldtype: "Date",
				label: __("Fecha de Cierre"),
				default: frappe.datetime.get_today(),
				reqd: 1,
			},
			{ fieldname: "resumen", fieldtype: "HTML" },
		],
		primary_action_label: __("Cerrar"),
		primary_action(values) {
			frappe
				.call({ method: `${METODO}.cerrar_presupuesto`, args: { name: frm.doc.name, fecha_cierre: values.fecha_cierre }, freeze: true })
				.then(({ message }) => {
					dialog.hide();
					if (message && message.journal_entry) {
						frappe.msgprint(
							__("Se creó el asiento de cierre {0} en borrador.", [
								`<a href="/app/journal-entry/${message.journal_entry}">${message.journal_entry}</a>`,
							])
						);
					}
					frm.reload_doc();
				});
		},
	});

	const mostrar = () => {
		frappe
			.call({ method: `${METODO}.get_cierre_propuesto`, args: { name: frm.doc.name, fecha_cierre: dialog.get_value("fecha_cierre") } })
			.then(({ message }) => {
				const c = message.calculo;
				const monto = flt(c.monto_del_mes);
				dialog.fields_dict.resumen.$wrapper.html(
					monto
						? `<p>${__("Se reversará el ingreso por percibir reconocido")}: <b>${format_currency(-monto, frm.doc.currency)}</b>
							(${__("asiento en borrador del {0}", [frappe.datetime.str_to_user(c.posting_date)])}).</p>`
						: `<p>${__("No hay ingreso por percibir que reversar.")}</p>`
				);
			});
	};
	dialog.fields_dict.fecha_cierre.df.onchange = mostrar;
	dialog.show();
	mostrar();
}
