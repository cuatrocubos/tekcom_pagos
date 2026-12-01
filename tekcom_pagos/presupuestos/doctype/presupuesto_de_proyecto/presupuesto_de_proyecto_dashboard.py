from frappe import _


def get_data():
	return {
		"fieldname": "presupuesto",
		"non_standard_fieldnames": {"Journal Entry": "presupuesto_de_proyecto"},
		"internal_links": {
			"Project": "project",
			"Sales Order": ["ordenes_de_venta", "sales_order"],
		},
		"transactions": [
			{"label": _("Proyecto"), "items": ["Project", "Sales Order"]},
			{"label": _("Reconocimiento"), "items": ["Reconocimiento de Ingreso de Proyecto", "Journal Entry"]},
			{"label": _("Ajustes"), "items": ["Ajuste de Presupuesto de Proyecto"]},
		],
	}
