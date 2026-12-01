// Copyright (c) 2026, Cuatrocubos Soluciones and contributors
// For license information, please see license.txt

const METODO_AJUSTE = "tekcom_pagos.presupuestos.doctype.ajuste_de_presupuesto_de_proyecto.ajuste_de_presupuesto_de_proyecto";

frappe.ui.form.on("Ajuste de Presupuesto de Proyecto", {
	presupuesto(frm) {
		if (frm.is_new() && frm.doc.presupuesto) {
			frm.clear_table("partidas");
			cargar_presupuesto(frm);
		}
	},

	setup(frm) {
		frm.set_query("presupuesto", () => ({ filters: { docstatus: 1, estado: "Activo" } }));
		frm.set_query("categoria", "partidas", () => ({ filters: { disabled: 0 } }));
		frm.set_query("sales_order", "ordenes_de_venta", () => {
			const filters = { docstatus: 1 };
			if (frm.doc.company) filters.company = frm.doc.company;
			if (frm.doc.project) filters.project = ["in", [frm.doc.project, ""]];
			const elegidas = (frm.doc.ordenes_de_venta || []).map((r) => r.sales_order).filter(Boolean);
			if (elegidas.length) filters.name = ["not in", elegidas];
			return { filters };
		});
	},

	refresh(frm) {
		if (frm.is_new() && frm.doc.presupuesto && !(frm.doc.partidas || []).length) cargar_presupuesto(frm);
		const indicador = { Pendiente: "orange", Aprobado: "green", Rechazado: "red" }[frm.doc.estado];
		if (indicador && !frm.is_new()) frm.page.set_indicator(__(frm.doc.estado), indicador);

		if (frm.doc.docstatus === 0 && frm.doc.estado === "Pendiente" && !frm.is_new()) {
			const puede_aprobar = frappe.model.can_submit(frm.doctype);
			frm.set_intro(
				puede_aprobar
					? __("Revise el ajuste y apruébelo con Enviar; el presupuesto cambia al aprobarlo. También puede rechazarlo.")
					: __("Contabilidad debe aprobar este ajuste; el presupuesto no cambia hasta entonces. Si lo guardó por error, elimínelo (Menú → Eliminar)."),
				"orange"
			);
			if (puede_aprobar) {
				frm.add_custom_button(__("Rechazar"), () => {
					frappe.prompt(
						{ fieldname: "comentario", fieldtype: "Small Text", label: __("Motivo del rechazo"), reqd: 1 },
						({ comentario }) =>
							frappe
								.call({ method: `${METODO_AJUSTE}.rechazar`, args: { name: frm.doc.name, comentario }, freeze: true })
								.then(() => frm.reload_doc()),
						__("Rechazar Ajuste"),
						__("Rechazar")
					);
				});
			}
		}
		if (frm.doc.docstatus === 0 && frm.doc.estado !== "Rechazado" && frm.doc.project) {
			frm.add_custom_button(__("Obtener Órdenes de Venta"), () => cargar_ordenes(frm));
		}
		if (frm.doc.presupuesto && !frm.is_new()) {
			frm.add_custom_button(__("Presupuesto"), () => frappe.set_route("Form", "Presupuesto de Proyecto", frm.doc.presupuesto), __("Ver"));
		}
	},
});

// New, unsaved adjustment: bring the budget's current lines (nothing is stored until Save).
function cargar_presupuesto(frm) {
	if (frm._cargando_presupuesto) return;
	frm._cargando_presupuesto = true;
	frappe
		.call({ method: `${METODO_AJUSTE}.get_valores_iniciales`, args: { presupuesto: frm.doc.presupuesto } })
		.then(({ message: d }) => {
			if (!d || !frm.is_new()) return;
			const campos = [
				"project", "project_name", "company", "currency", "valor_contrato", "valor_contrato_anterior",
				"total_venta_anterior", "total_venta", "diferencia_venta", "total_costo_anterior", "total_costo",
				"diferencia_costo", "margen_anterior", "margen", "ajuste_reconocimiento_estimado",
			];
			campos.forEach((f) => (frm.doc[f] = d[f]));
			for (const tabla of ["partidas", "ordenes_de_venta"]) {
				frm.clear_table(tabla);
				(d[tabla] || []).forEach((row) => {
					const { name, parent, parenttype, parentfield, idx, doctype, ...valores } = row;
					frm.add_child(tabla, valores);
				});
			}
			frm.refresh_fields();
			frm.set_intro(__("Ajuste nuevo, aún no guardado: modifique las partidas, indique el motivo y guarde para enviarlo a aprobación de contabilidad."), "blue");
		})
		.always(() => (frm._cargando_presupuesto = false));
}

frappe.ui.form.on("Partida de Ajuste de Presupuesto", {
	venta: recalcular,
	costo: recalcular,
	partidas_remove: recalcular,
});

frappe.ui.form.on("Orden de Venta de Presupuesto de Proyecto", {
	monto: sumar_ordenes,
	ordenes_de_venta_remove: sumar_ordenes,
});

function recalcular(frm, cdt, cdn) {
	const row = cdt && cdn && locals[cdt] && locals[cdt][cdn];
	if (row) {
		frappe.model.set_value(cdt, cdn, "diferencia_venta", flt(row.venta) - flt(row.venta_anterior));
		frappe.model.set_value(cdt, cdn, "diferencia_costo", flt(row.costo) - flt(row.costo_anterior));
	}
	const venta = (frm.doc.partidas || []).reduce((s, r) => s + flt(r.venta), 0);
	const costo = (frm.doc.partidas || []).reduce((s, r) => s + flt(r.costo), 0);
	frm.set_value({
		total_venta: venta,
		total_costo: costo,
		diferencia_venta: venta - flt(frm.doc.total_venta_anterior),
		diferencia_costo: costo - flt(frm.doc.total_costo_anterior),
		margen: venta ? ((venta - costo) / venta) * 100 : 0,
	});
	// sin órdenes de venta, el valor del contrato sigue a las partidas
	if (!(frm.doc.ordenes_de_venta || []).length) frm.set_value("valor_contrato", venta);
}

function sumar_ordenes(frm) {
	const total = (frm.doc.ordenes_de_venta || []).reduce((s, r) => s + flt(r.monto), 0);
	if (total) frm.set_value("valor_contrato", total);
}

function cargar_ordenes(frm) {
	frappe.db
		.get_list("Sales Order", {
			filters: { project: frm.doc.project, company: frm.doc.company, docstatus: 1 },
			fields: ["name", "transaction_date", "base_net_total"],
			order_by: "transaction_date asc",
			limit: 0,
		})
		.then((ordenes) => {
			const existentes = new Set((frm.doc.ordenes_de_venta || []).map((r) => r.sales_order));
			const nuevas = ordenes.filter((so) => !existentes.has(so.name));
			nuevas.forEach((so) =>
				frm.add_child("ordenes_de_venta", { sales_order: so.name, fecha: so.transaction_date, monto: so.base_net_total })
			);
			frm.refresh_field("ordenes_de_venta");
			sumar_ordenes(frm);
			frappe.show_alert({
				message: nuevas.length ? __("Se agregaron {0} órdenes de venta.", [nuevas.length]) : __("No hay órdenes de venta nuevas para el proyecto."),
				indicator: nuevas.length ? "green" : "blue",
			});
		});
}
