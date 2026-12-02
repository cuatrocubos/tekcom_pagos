// Copyright (c) 2026, Cuatrocubos Soluciones and contributors
// For license information, please see license.txt

frappe.query_reports["Estado de Flujo de Efectivo"] = $.extend({}, erpnext.financial_statements, {
	name_field: "section",
	parent_field: "parent_section",
	initial_depth: 1,
	filters: erpnext.financial_statements.filters
		.filter((f) => !["presentation_currency", "cost_center", "project"].includes(f.fieldname))
		.concat([
			{
				fieldname: "accumulated_values",
				label: __("Acumulado desde el inicio del rango"),
				fieldtype: "Check",
				default: 0,
			},
			{
				fieldname: "include_default_book_entries",
				label: __("Include Default FB Entries"),
				fieldtype: "Check",
				default: 1,
			},
		]),
});
