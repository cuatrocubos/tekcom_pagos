// Copyright (c) 2026, Cuatrocubos Soluciones and contributors
// For license information, please see license.txt

frappe.query_reports["Presupuesto vs Ejecucion de Proyectos"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{
			fieldname: "project",
			label: __("Proyecto"),
			fieldtype: "Link",
			options: "Project",
			get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company") } }),
		},
		{
			fieldname: "customer",
			label: __("Cliente"),
			fieldtype: "Link",
			options: "Customer",
		},
		{
			fieldname: "estado",
			label: __("Estado del Presupuesto"),
			fieldtype: "Select",
			options: ["", "Activo", "Cerrado"],
		},
		{
			fieldname: "hasta",
			label: __("Hasta"),
			fieldtype: "Date",
			description: __("Costos, facturas y reconocimientos hasta esta fecha. Lo comprometido es siempre a hoy."),
		},
		{
			fieldname: "por_categoria",
			label: __("Detalle por Categoría"),
			fieldtype: "Check",
		},
		{
			fieldname: "incluir_sin_presupuesto",
			label: __("Incluir Proyectos sin Presupuesto"),
			fieldtype: "Check",
		},
	],
	tree: true,
	name_field: "id",
	parent_field: "parent_id",
	initial_depth: 0,
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		if (data.bold) return value.bold();
		if (column.fieldname === "disponible" && flt(data.disponible) < 0) {
			return `<span style="color: var(--red-600)">${value}</span>`;
		}
		if (column.fieldname === "utilidad_a_la_fecha" && flt(data.utilidad_a_la_fecha) < 0) {
			return `<span style="color: var(--red-600)">${value}</span>`;
		}
		if (column.fieldname === "porcentaje_avance" && data.excede_presupuesto) {
			return `<span style="color: var(--red-600)">${value}</span>`;
		}
		return value;
	},
};
