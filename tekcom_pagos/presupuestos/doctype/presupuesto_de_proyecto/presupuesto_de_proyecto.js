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

		frappe.db
			.get_value("Ajuste de Presupuesto de Proyecto", { presupuesto: frm.doc.name, docstatus: 0, estado: "Pendiente" }, "name")
			.then(({ message }) => {
				if (message?.name) {
					frm.dashboard.add_comment(
						__("Ajuste {0} pendiente de aprobación de contabilidad.", [
							`<a href="/app/ajuste-de-presupuesto-de-proyecto/${message.name}">${message.name}</a>`,
						]),
						"orange",
						true
					);
				}
			});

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
			__("Avance Mensual por Categoría"),
			() => frappe.set_route("query-report", "Avance Mensual por Categoria", {
				company: frm.doc.company,
				project: frm.doc.project,
			}),
			__("Ver")
		);
		frm.add_custom_button(
			__("Costos Diferidos"),
			() => frappe.set_route("query-report", "Costos Diferidos de Proyecto", {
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
			if (frm.doc.reconocer_ingresos) {
				frm.add_custom_button(__("Registrar Avance"), () => registrar_avance(frm), __("Acciones"));
			}
			frm.add_custom_button(
				__("Reversar Reconocimiento"),
				() =>
					frappe
						.call({ method: `${METODO}.nueva_reversion`, args: { name: frm.doc.name }, freeze: true })
						.then(({ message }) => frappe.set_route("Form", "Reconocimiento de Ingreso de Proyecto", message)),
				__("Acciones")
			);
			frm.add_custom_button(__("Diferir Facturas Pendientes"), () => diferir_facturas_pendientes(frm), __("Acciones"));
			frm.add_custom_button(
				__("Ajustar Presupuesto"),
				() =>
					frappe
						.call({ method: `${METODO}.ajustar_presupuesto`, args: { name: frm.doc.name }, freeze: true })
						.then(({ message }) =>
							// a saved pending adjustment opens; otherwise a new one that only exists once saved
							message
								? frappe.set_route("Form", "Ajuste de Presupuesto de Proyecto", message)
								: frappe.new_doc("Ajuste de Presupuesto de Proyecto", { presupuesto: frm.doc.name })
						),
				__("Acciones")
			);
			frm.add_custom_button(__("Cerrar Presupuesto"), () => cerrar_presupuesto(frm), __("Acciones"));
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
					const asientos = [message?.journal_entry, message?.journal_entry_costo].filter(Boolean);
					if (asientos.length) {
						frappe.msgprint(
							__("Se crearon en borrador los asientos de cierre: {0}", [
								asientos.map((je) => `<a href="/app/journal-entry/${je}">${je}</a>`).join(", "),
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
				const costo = flt(c.total_liberacion);
				const fecha = frappe.datetime.str_to_user(c.posting_date);
				dialog.fields_dict.resumen.$wrapper.html(
					(monto
						? `<p>${__("Se reversará el ingreso por percibir reconocido")}: <b>${format_currency(-monto, frm.doc.currency)}</b>.</p>`
						: `<p>${__("No hay ingreso por percibir que reversar.")}</p>`) +
						(costo
							? `<p>${__("Se liberará al gasto el costo diferido en proyectos en proceso")}: <b>${format_currency(costo, frm.doc.currency)}</b>.</p>`
							: `<p>${__("No hay costo diferido que liberar.")}</p>`) +
						(monto || costo ? `<p class="text-muted">${__("Asientos en borrador del {0}.", [fecha])}</p>` : "")
				);
			});
	};
	dialog.fields_dict.fecha_cierre.df.onchange = mostrar;
	dialog.show();
	mostrar();
}

// Borrador mensual donde el proyecto registra su % de avance por categoría.
function registrar_avance(frm) {
	const fin_mes_anterior = frappe.datetime.add_days(frappe.datetime.month_start(), -1);
	frappe.prompt(
		{ fieldname: "fecha_periodo", fieldtype: "Date", label: __("Mes"), default: fin_mes_anterior, reqd: 1 },
		({ fecha_periodo }) =>
			frappe
				.call({ method: `${METODO}.registrar_avance`, args: { name: frm.doc.name, fecha_periodo }, freeze: true })
				.then(({ message }) => frappe.set_route("Form", "Reconocimiento de Ingreso de Proyecto", message)),
		__("Registrar Avance"),
		__("Abrir")
	);
}

// Facturas de compra del proyecto cuyo costo aún está en el gasto: contabilidad elige cuáles trasladar.
function diferir_facturas_pendientes(frm) {
	frappe.call({ method: `${METODO}.get_facturas_pendientes_de_diferir`, args: { name: frm.doc.name } }).then(({ message }) => {
		const facturas = message || [];
		if (!facturas.length) {
			return frappe.msgprint(__("No hay facturas de compra con costo pendiente de diferir para este proyecto."));
		}
		const dialog = new frappe.ui.Dialog({
			title: __("Diferir Facturas Pendientes"),
			size: "large",
			fields: [
				{
					fieldname: "posting_date",
					fieldtype: "Date",
					label: __("Fecha de Contabilización"),
					default: frappe.datetime.get_today(),
					reqd: 1,
				},
				{
					fieldname: "ayuda",
					fieldtype: "HTML",
					options: `<p class="text-muted">${__("Seleccione las facturas cuyo costo se trasladará a proyectos en proceso. Se crea un asiento enviado por factura.")}</p>`,
				},
				{
					fieldname: "facturas",
					fieldtype: "Table",
					cannot_add_rows: true,
					in_place_edit: false,
					data: facturas.map((f) => ({ ...f, proveedor: f.supplier_name || f.supplier })),
					fields: [
						{ fieldname: "factura", fieldtype: "Link", options: "Purchase Invoice", label: __("Factura"), in_list_view: 1, read_only: 1 },
						{ fieldname: "posting_date", fieldtype: "Date", label: __("Fecha"), in_list_view: 1, read_only: 1 },
						{ fieldname: "proveedor", fieldtype: "Data", label: __("Proveedor"), in_list_view: 1, read_only: 1 },
						{ fieldname: "monto", fieldtype: "Currency", label: __("Costo"), in_list_view: 1, read_only: 1 },
					],
				},
			],
			primary_action_label: __("Diferir Seleccionadas"),
			primary_action(values) {
				const elegidas = dialog.fields_dict.facturas.grid.get_selected_children().map((r) => r.factura);
				if (!elegidas.length) return frappe.msgprint(__("Seleccione al menos una factura."));
				frappe
					.call({
						method: `${METODO}.diferir_facturas_pendientes`,
						args: { name: frm.doc.name, facturas: elegidas, posting_date: values.posting_date },
						freeze: true,
					})
					.then(({ message }) => {
						dialog.hide();
						frappe.show_alert({ message: __("Se crearon {0} asientos de diferimiento.", [(message || []).length]), indicator: "green" });
						frappe.call({ method: `${METODO}.actualizar_resumen`, args: { name: frm.doc.name } }).then(() => frm.reload_doc());
					});
			},
		});
		dialog.show();
	});
}
