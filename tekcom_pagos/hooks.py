from . import __version__ as app_version

app_name = "tekcom_pagos"
app_title = "Tekcom Pagos"
app_publisher = "Cuatrocubos Soluciones"
app_description = "Sistema de Gestion de Gastos de Viaje y Solicitudes de Pagos"
app_email = "jgiron@cuatrocubos.com"
app_license = "MIT"

fixtures = [
  { "dt": "Custom Field", "filters": [["module","in",["Tekcom Pagos","Solicitudes de Pagos","Viaticos y Pagos","Viaticos","Presupuestos"]]] }
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/tekcom_pagos/css/tekcom_pagos.css"
# app_include_js = "/assets/tekcom_pagos/js/tekcom_pagos.js"

# include js, css files in header of web template
# web_include_css = "/assets/tekcom_pagos/css/tekcom_pagos.css"
# web_include_js = "/assets/tekcom_pagos/js/tekcom_pagos.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "tekcom_pagos/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
doctype_js = {
  "Purchase Order": "public/js/purchase_order.js",
  "Purchase Invoice": "public/js/purchase_invoice.js",
  "Project": "public/js/project.js",
}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
#	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
#	"methods": "tekcom_pagos.utils.jinja_methods",
#	"filters": "tekcom_pagos.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "tekcom_pagos.install.before_install"
# after_install = "tekcom_pagos.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "tekcom_pagos.uninstall.before_uninstall"
# after_uninstall = "tekcom_pagos.uninstall.after_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "tekcom_pagos.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

permission_query_conditions = {
#	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
  "Solicitud de Pago": "tekcom_pagos.permissions.solicitud_de_pago_query",
  "Solicitud de Viaticos": "tekcom_pagos.permissions.solicitud_de_viaticos_query"
}
#
# has_permission = {
#	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
#	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
#	"*": {
#		"on_update": "method",
#		"on_cancel": "method",
#		"on_trash": "method"
#	}
# }
# Project from cost center (see events/proyecto_desde_centro_de_costo.py): before_validate, so the standard
# validations (e.g. Sales Invoice customer vs project) see the project
_PROYECTO_DESDE_CENTRO_DE_COSTO = "tekcom_pagos.events.proyecto_desde_centro_de_costo.set_project_from_cost_center"

doc_events = {
  "Purchase Order": {
    "before_validate": [
      "tekcom_pagos.events.purchase_order_events.before_validate_event",
      _PROYECTO_DESDE_CENTRO_DE_COSTO,
    ]
  },
  **{
    doctype: {"before_validate": _PROYECTO_DESDE_CENTRO_DE_COSTO}
    for doctype in (
      "Material Request",
      "Purchase Receipt",
      "Purchase Invoice",
      "Sales Order",
      "Sales Invoice",
      "Payment Entry",
      "Stock Entry",
      "Expense Claim",
      "Solicitud de Pago",
      "Solicitud de Viaticos",
      "Liquidacion de Viaticos",
      "Gastos Varios",
    )
  },
  "Journal Entry": {
    "before_validate": _PROYECTO_DESDE_CENTRO_DE_COSTO,
    "validate": "tekcom_pagos.events.journal_entry_events.validate_reconocimiento",
    "before_cancel": "tekcom_pagos.events.journal_entry_events.before_cancel_reconocimiento",
  },
  "Project": {
    "validate": "tekcom_pagos.events.project_events.validate_cost_center_unico",
    "on_update": "tekcom_pagos.events.project_events.on_project_change",
    "on_trash": "tekcom_pagos.events.project_events.on_project_change",
  },
  "Cost Center": {
    "after_insert": "tekcom_pagos.events.cost_center_events.link_project_after_insert",
  },
}

# Project cost of a submitted Purchase Invoice moves to its proyecto en proceso account (presupuestos/diferimiento.py)
doc_events["Purchase Invoice"].update({
  "on_submit": "tekcom_pagos.presupuestos.diferimiento.on_submit_purchase_invoice",
  "before_cancel": "tekcom_pagos.presupuestos.diferimiento.before_cancel_purchase_invoice",
})

# Scheduled Tasks
# ---------------

scheduler_events = {
  "daily": [
    "tekcom_pagos.presupuestos.tasks.actualizar_resumenes",
  ],
  "monthly": [
    "tekcom_pagos.presupuestos.tasks.crear_procesos_mensuales",
  ],
}

# scheduler_events = {
#	"all": [
#		"tekcom_pagos.tasks.all"
#	],
#	"daily": [
#		"tekcom_pagos.tasks.daily"
#	],
#	"hourly": [
#		"tekcom_pagos.tasks.hourly"
#	],
#	"weekly": [
#		"tekcom_pagos.tasks.weekly"
#	],
#	"monthly": [
#		"tekcom_pagos.tasks.monthly"
#	],
# }

# Testing
# -------

# before_tests = "tekcom_pagos.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"erpnext.erpnext.accounts.doctype.payment_request.payment_request.make_payment_request": "tekcom_pagos.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
#	"Task": "tekcom_pagos.task.get_dashboard_data"
# }
override_doctype_dashboards = {
  "Project": "tekcom_pagos.presupuestos.dashboard.get_project_dashboard_data",
}

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["tekcom_pagos.utils.before_request"]
# after_request = ["tekcom_pagos.utils.after_request"]

# Job Events
# ----------
# before_job = ["tekcom_pagos.utils.before_job"]
# after_job = ["tekcom_pagos.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
#	{
#		"doctype": "{doctype_1}",
#		"filter_by": "{filter_by}",
#		"redact_fields": ["{field_1}", "{field_2}"],
#		"partial": 1,
#	},
#	{
#		"doctype": "{doctype_2}",
#		"filter_by": "{filter_by}",
#		"partial": 1,
#	},
#	{
#		"doctype": "{doctype_3}",
#		"strict": False,
#	},
#	{
#		"doctype": "{doctype_4}"
#	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
#	"tekcom_pagos.auth.validate"
# ]

after_migrate = "tekcom_pagos.migrations.after_migrate.execute"