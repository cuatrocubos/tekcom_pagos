from frappe import _


def get_project_dashboard_data(data):
	"""Budget and recognitions on the Project dashboard (hook `override_doctype_dashboards`)."""
	data.setdefault("non_standard_fieldnames", {})
	data.setdefault("transactions", []).append(
		{"label": _("Presupuesto"), "items": ["Presupuesto de Proyecto", "Reconocimiento de Ingreso de Proyecto"]}
	)
	return data
