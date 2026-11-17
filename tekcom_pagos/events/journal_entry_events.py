"""Journal Entries made by a Reconocimiento de Ingreso de Proyecto stay consistent with it."""

import frappe
from frappe import _
from frappe.utils import flt, get_link_to_form

DOCTYPE = "Reconocimiento de Ingreso de Proyecto"


def validate_reconocimiento(doc, method=None):
	"""Accounting may edit the draft (dates, remarks) but not the amount recognized."""
	nombre = doc.get("reconocimiento_de_ingreso_de_proyecto")
	if not nombre or doc.docstatus == 2:
		return
	rip = frappe.db.get_value(DOCTYPE, nombre, ["monto_del_mes", "cuenta_activo", "project", "docstatus"], as_dict=True)
	if not rip or rip.docstatus == 2:
		return

	neto = sum(flt(row.debit) - flt(row.credit) for row in doc.accounts if row.account == rip.cuenta_activo)
	if flt(neto, 2) != flt(rip.monto_del_mes, 2):
		frappe.throw(
			_("El asiento debe registrar {0} en {1}, como el reconocimiento {2}. Para cambiar el monto cancele el reconocimiento.").format(
				frappe.format(rip.monto_del_mes, "Currency"), rip.cuenta_activo, get_link_to_form(DOCTYPE, nombre)
			)
		)
	for row in doc.accounts:
		if row.project != rip.project:
			frappe.throw(_("Fila {0}: todas las filas deben llevar el proyecto {1}.").format(row.idx, rip.project))


def before_cancel_reconocimiento(doc, method=None):
	nombre = doc.get("reconocimiento_de_ingreso_de_proyecto")
	if not nombre or doc.flags.desde_reconocimiento:
		return
	if frappe.db.get_value(DOCTYPE, nombre, "docstatus") == 1:
		frappe.throw(
			_("Este asiento pertenece al reconocimiento {0}: cancele el reconocimiento, que también cancela el asiento.").format(
				get_link_to_form(DOCTYPE, nombre)
			)
		)
