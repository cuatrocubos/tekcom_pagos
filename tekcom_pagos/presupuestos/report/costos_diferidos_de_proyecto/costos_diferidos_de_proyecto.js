// Copyright (c) 2026, Cuatrocubos Soluciones and contributors
// For license information, please see license.txt

frappe.query_reports["Costos Diferidos de Proyecto"] = {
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
			fieldname: "presupuesto",
			label: __("Presupuesto"),
			fieldtype: "Link",
			options: "Presupuesto de Proyecto",
			get_query: () => ({ filters: { company: frappe.query_report.get_filter_value("company"), docstatus: 1 } }),
		},
		{ fieldname: "tipo", label: __("Tipo"), fieldtype: "Select", options: ["", "Diferimiento de Costo", "Liberación de Costo"] },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date" },
		{ fieldname: "incluir_borradores", label: __("Incluir Borradores"), fieldtype: "Check", default: 1 },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && data.docstatus === 0 && column.fieldname === "estado") {
			return `<span style="color: var(--orange-600)">${value}</span>`;
		}
		return value;
	},
};
