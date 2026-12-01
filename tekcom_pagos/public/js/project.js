// Presupuesto y ejecución del proyecto en el formulario de Project (tekcom_pagos)

frappe.ui.form.on("Project", {
	refresh(frm) {
		if (frm.is_new()) return;
		frappe
			.call({
				method: "tekcom_pagos.presupuestos.costeo.get_resumen_proyecto",
				args: { project: frm.doc.name },
			})
			.then(({ message }) => {
				if (!message || !message.resumen) return;
				mostrar_presupuesto(frm, message);
			});
	},
});

function mostrar_presupuesto(frm, { resumen: r, borrador, currency }) {
	const dinero = (v) => format_currency(v, currency);

	if (r.presupuesto) {
		frm.add_custom_button(__("Ver Presupuesto"), () => frappe.set_route("Form", "Presupuesto de Proyecto", r.presupuesto), __("Presupuesto"));
	} else if (borrador) {
		frm.add_custom_button(__("Ver Presupuesto (borrador)"), () => frappe.set_route("Form", "Presupuesto de Proyecto", borrador), __("Presupuesto"));
	} else {
		frm.add_custom_button(
			__("Crear Presupuesto"),
			() => frappe.new_doc("Presupuesto de Proyecto", { project: frm.doc.name }),
			__("Presupuesto")
		);
	}
	frm.add_custom_button(
		__("Presupuesto vs Ejecución"),
		() => frappe.set_route("query-report", "Presupuesto vs Ejecucion de Proyectos", {
			company: frm.doc.company,
			project: frm.doc.name,
			por_categoria: 1,
		}),
		__("Presupuesto")
	);

	const celda = (label, valor, color) =>
		`<div class="col-sm-3 col-xs-6" style="margin-bottom: var(--margin-sm)">
			<div class="text-muted small">${label}</div>
			<div class="bold" ${color ? `style="color: var(--${color}-600)"` : ""}>${valor}</div>
		</div>`;

	let html = `<div class="row">
		${celda(__("Venta Presupuestada"), r.presupuesto ? dinero(r.presupuesto_venta) : __("Sin presupuesto"))}
		${celda(__("Costo Presupuestado"), dinero(r.presupuesto_costo))}
		${celda(__("Comprometido (OC)"), dinero(r.comprometido))}
		${celda(__("Costo Incurrido"), dinero(r.incurrido), r.excede_presupuesto ? "red" : null)}
		${celda(__("% Avance / % Costo"), r.presupuesto ? `${flt(r.porcentaje_avance, 1)}% / ${flt(r.porcentaje_costo, 1)}%` : "-")}
		${celda(__("Ingreso por Percibir"), dinero(r.reconocido))}
		${celda(__("Facturado / Cobrado"), `${dinero(r.facturado)} / ${dinero(r.cobrado)}`)}
		${celda(__("Utilidad a la Fecha"), dinero(r.utilidad_a_la_fecha), r.utilidad_a_la_fecha < 0 ? "red" : "green")}
	</div>`;

	if ((r.por_categoria || []).length) {
		const filas = r.por_categoria
			.map(
				(c) => `<tr>
					<td>${frappe.utils.escape_html(c.categoria)}</td>
					<td class="text-right">${c.porcentaje_avance != null ? `${flt(c.porcentaje_avance, 1)}%` : "-"}</td>
					<td class="text-right" style="color: var(--${c.incurrido > c.presupuesto_costo ? "red" : "gray"}-600)">
						${c.presupuesto_costo ? `${flt((c.incurrido / c.presupuesto_costo) * 100, 1)}%` : "-"}</td>
					<td class="text-right">${dinero(c.presupuesto_costo)}</td>
					<td class="text-right">${dinero(c.incurrido)}</td>
					<td class="text-right" style="color: var(--${c.incurrido > c.presupuesto_costo ? "red" : "gray"}-600)">
						${dinero(c.presupuesto_costo - c.incurrido)}</td>
				</tr>`
			)
			.join("");
		html += `<table class="table table-sm table-bordered small" style="margin-top: var(--margin-sm)">
			<thead><tr><th>${__("Categoría")}</th><th class="text-right">${__("% Avance")}</th>
			<th class="text-right">${__("% Costo")}</th><th class="text-right">${__("Presupuesto")}</th>
			<th class="text-right">${__("Ejecutado")}</th><th class="text-right">${__("Disponible")}</th></tr></thead>
			<tbody>${filas}</tbody></table>`;
	}

	const seccion = frm.dashboard.add_section(html, __("Presupuesto"));
	seccion.attr("data-presupuesto-proyecto", 1);
	frm.dashboard.show();

	if (r.presupuesto) {
		frm.dashboard.add_indicator(
			__("Avance {0}%", [flt(r.porcentaje_avance, 1)]),
			r.excede_presupuesto ? "red" : r.porcentaje_avance >= 100 ? "green" : "blue"
		);
	}
}
