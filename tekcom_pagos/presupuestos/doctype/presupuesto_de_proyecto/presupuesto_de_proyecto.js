// Copyright (c) 2026, Cuatrocubos Soluciones and contributors
// For license information, please see license.txt

const METODO = "tekcom_pagos.presupuestos.doctype.presupuesto_de_proyecto.presupuesto_de_proyecto";

frappe.ui.form.on("Presupuesto de Proyecto", {
	setup(frm) {
		frm.set_query("project", () => ({ filters: { status: ["!=", "Cancelled"] } }));
		frm.set_query("sales_order", "ordenes_de_venta", () => {
			const filters = { docstatus: 1 };
			if (frm.doc.company) filters.company = frm.doc.company;
			if (frm.doc.customer) filters.customer = frm.doc.customer;
			if (frm.doc.project) filters.project = ["in", [frm.doc.project, ""]];
			const elegidas = (frm.doc.ordenes_de_venta || []).map((r) => r.sales_order).filter(Boolean);
			if (elegidas.length) filters.name = ["not in", elegidas];
			return { filters };
		});
		frm.set_query("categoria", "partidas", () => ({ filters: { disabled: 0 } }));
	},

	refresh(frm) {
		if (frm.doc.docstatus === 0) {
			frm.add_custom_button(
				__("Obtener Órdenes de Venta"),
				() => {
					if (!frm.doc.project) return frappe.msgprint(__("Seleccione primero el proyecto."));
					cargar_ordenes_de_venta(frm, { avisar: true });
				},
				__("Acciones")
			);
		}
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

	// En un presupuesto nuevo, el proyecto trae sus órdenes de venta enviadas.
	project(frm) {
		if (!frm.is_new()) return;
		frm.clear_table("ordenes_de_venta");
		frm.refresh_field("ordenes_de_venta");
		cargar_ordenes_de_venta(frm);
	},

	// customer llega por fetch desde project, y ese fetch no dispara el de
	// customer.customer_name en el cliente: se completa aquí.
	customer(frm) {
		if (!frm.doc.customer) return frm.set_value("customer_name", "");
		frappe.db.get_value("Customer", frm.doc.customer, "customer_name").then(({ message }) => {
			frm.set_value("customer_name", message?.customer_name || "");
		});
	},

});

frappe.ui.form.on("Orden de Venta de Presupuesto de Proyecto", {
	sales_order(frm, cdt, cdn) {
		const so = locals[cdt][cdn].sales_order;
		if (!so || frm.doc.customer) return;
		frappe.db.get_value("Sales Order", so, "customer").then(({ message }) => {
			if (message?.customer && !frm.doc.customer) frm.set_value("customer", message.customer);
		});
	},
	monto: sumar_ordenes_de_venta,
	ordenes_de_venta_remove: sumar_ordenes_de_venta,
});

// Agrega las órdenes de venta enviadas del proyecto que aún no están en la tabla.
function cargar_ordenes_de_venta(frm, { avisar = false } = {}) {
	if (!frm.doc.project) return;
	const project = frm.doc.project;
	// company del proyecto (el fetch de company puede no haber llegado aún)
	return frappe.db
		.get_value("Project", project, "company")
		.then(({ message }) =>
			frappe.db.get_list("Sales Order", {
				filters: { project, company: message.company, docstatus: 1 },
				fields: ["name", "transaction_date", "base_net_total"],
				order_by: "transaction_date asc",
				limit: 0,
			})
		)
		.then((ordenes) => {
			if (frm.doc.project !== project) return; // cambió mientras cargaba
			const existentes = new Set((frm.doc.ordenes_de_venta || []).map((r) => r.sales_order));
			const nuevas = ordenes.filter((so) => !existentes.has(so.name));
			for (const so of nuevas) {
				frm.add_child("ordenes_de_venta", {
					sales_order: so.name,
					fecha: so.transaction_date,
					monto: so.base_net_total,
				});
			}
			frm.refresh_field("ordenes_de_venta");
			sumar_ordenes_de_venta(frm);
			if (avisar) {
				frappe.show_alert({
					message: nuevas.length
						? __("Se agregaron {0} órdenes de venta.", [nuevas.length])
						: __("No hay órdenes de venta nuevas para el proyecto."),
					indicator: nuevas.length ? "green" : "blue",
				});
			}
		});
}

// El valor del contrato es la suma de las órdenes de venta; sigue siendo editable
// para contratos sin orden de venta.
function sumar_ordenes_de_venta(frm) {
	const total = (frm.doc.ordenes_de_venta || []).reduce((s, r) => s + flt(r.monto), 0);
	if (total && flt(frm.doc.valor_contrato) !== flt(total)) frm.set_value("valor_contrato", total);
}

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
