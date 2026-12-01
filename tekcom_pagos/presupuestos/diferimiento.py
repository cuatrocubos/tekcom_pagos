"""Deferred project cost: the cost of a Purchase Invoice on a mapped expense account moves to its "proyecto en
proceso" asset account until accounting releases it with a Reversión or the Cierre of the project.

    Diferimiento de Costo  (submitted, one per invoice):   Dr proyecto en proceso / Cr gasto
    Liberación de Costo    (draft, from a Reconocimiento): Dr gasto / Cr proyecto en proceso

The mapping expense account → proyecto en proceso account is per company in Configuraciones de Pagos y Viaticos.
Every row carries the project and the cost center of the original GL row. Costo incurrido (costeo) ignores both
kinds of entry, so deferring or releasing never changes a project's cost.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt, get_link_to_form, getdate

TIPO_RECONOCIMIENTO = "Reconocimiento de Ingreso"
TIPO_DIFERIMIENTO = "Diferimiento de Costo"
TIPO_LIBERACION = "Liberación de Costo"
TIPOS_COSTO = (TIPO_DIFERIMIENTO, TIPO_LIBERACION)


def get_mapa_proyectos_en_proceso(company):
	"""{cuenta de gasto: cuenta de proyecto en proceso} of `company`."""
	return dict(
		frappe.get_all(
			"Cuenta de Proyecto en Proceso",
			filters={
				"parent": "Configuraciones de Pagos y Viaticos",
				"parentfield": "cuentas_proyectos_en_proceso",
				"company": company,
			},
			fields=["cuenta_gasto", "cuenta_proyecto_en_proceso"],
			as_list=True,
		)
	)


def _proyectos_activos(projects, company):
	"""{project: Activo budget}"""
	from tekcom_pagos.presupuestos.costeo import get_presupuestos

	return {p: b.name for p, b in get_presupuestos(projects, company, estados=("Activo",)).items()}


def get_costo_de_factura(factura, company, projects=None, mapa=None):
	"""Cost of a submitted Purchase Invoice that has to be deferred, from its GL rows.

	Returns (filas, sin_mapa): filas = [{project, presupuesto, cost_center, cuenta_gasto, cuenta_proyecto_en_proceso, monto}] for
	projects with an Activo budget (limited to `projects` when given); sin_mapa = expense accounts of those projects
	that have no proyecto en proceso account."""
	mapa = get_mapa_proyectos_en_proceso(company) if mapa is None else mapa
	rows = frappe.db.sql(
		"""
		select gle.project, gle.cost_center, gle.account, sum(gle.debit - gle.credit) monto
		from `tabGL Entry` gle
		join `tabAccount` acc on acc.name = gle.account
		where gle.voucher_type = 'Purchase Invoice' and gle.voucher_no = %s and gle.company = %s
			and gle.is_cancelled = 0 and acc.root_type = 'Expense' and ifnull(gle.project, '') != ''
		group by gle.project, gle.cost_center, gle.account
		""",
		(factura, company),
		as_dict=True,
	)
	if projects is not None:
		rows = [r for r in rows if r.project in projects]
	activos = _proyectos_activos({r.project for r in rows}, company)

	filas, sin_mapa = [], set()
	for r in rows:
		if r.project not in activos or not flt(r.monto, 2):
			continue
		if r.account not in mapa:
			sin_mapa.add(r.account)
			continue
		filas.append(
			frappe._dict(
				project=r.project,
				presupuesto=activos[r.project],
				cost_center=r.cost_center,
				cuenta_gasto=r.account,
				cuenta_proyecto_en_proceso=mapa[r.account],
				monto=flt(r.monto, 2),
			)
		)
	return filas, sorted(sin_mapa)


def crear_diferimiento(factura, posting_date=None, projects=None):
	"""Submitted Diferimiento de Costo of a Purchase Invoice (doc or name), one per project so each entry belongs to
	one budget. Returns (journal entries, expense accounts without mapping)."""
	if isinstance(factura, str):
		factura = frappe.get_doc("Purchase Invoice", factura)
	filas, sin_mapa = get_costo_de_factura(factura.name, factura.company, projects=projects)

	por_proyecto = defaultdict(list)
	for fila in filas:
		por_proyecto[fila.project].append(fila)

	jes = []
	for project, filas_proyecto in sorted(por_proyecto.items()):
		titulo = _("Diferimiento de costo {0} {1}").format(project, factura.name)
		je = frappe.new_doc("Journal Entry")
		je.voucher_type = "Journal Entry"
		je.company = factura.company
		je.posting_date = getdate(posting_date or factura.posting_date)
		je.title = titulo
		je.user_remark = f"{titulo}\n{factura.supplier_name or factura.supplier or ''}"
		je.tipo_asiento_presupuesto = TIPO_DIFERIMIENTO
		je.factura_de_compra_diferida = factura.name
		je.presupuesto_de_proyecto = filas_proyecto[0].presupuesto
		for fila in filas_proyecto:
			_agregar_traslado(je, fila, desde=fila.cuenta_gasto, hacia=fila.cuenta_proyecto_en_proceso, monto=fila.monto)
		je.flags.ignore_permissions = True
		je.insert()
		je.submit()
		jes.append(je)
	return jes, sin_mapa


def _agregar_traslado(je, fila, desde, hacia, monto):
	"""Two rows moving `monto` from `desde` to `hacia` (negative amounts move it back)."""
	comun = {"project": fila.project, "cost_center": fila.cost_center}
	monto = flt(monto, 2)
	debe, haber = (hacia, desde) if monto > 0 else (desde, hacia)
	je.append("accounts", dict(comun, account=debe, debit_in_account_currency=abs(monto)))
	je.append("accounts", dict(comun, account=haber, credit_in_account_currency=abs(monto)))


# --- Purchase Invoice events --------------------------------------------------------------------------------------


def on_submit_purchase_invoice(doc, method=None):
	"""Defer the project cost of the invoice. A failure does not stop the invoice: it is logged and the invoice
	stays pending, so accounting can defer it later from the budget (Diferir Facturas Pendientes)."""
	if not get_mapa_proyectos_en_proceso(doc.company):
		return
	frappe.db.savepoint("diferimiento_factura")
	try:
		jes, sin_mapa = crear_diferimiento(doc)
	except Exception as e:
		frappe.db.rollback(save_point="diferimiento_factura")
		frappe.log_error(title=f"Diferimiento de costo {doc.name}", reference_doctype=doc.doctype, reference_name=doc.name)
		frappe.msgprint(
			_("No se pudo trasladar el costo de proyecto a proyectos en proceso: {0}. Contabilidad puede hacerlo desde el presupuesto del proyecto (Diferir Facturas Pendientes).").format(
				frappe.utils.strip_html(str(e))
			),
			indicator="orange",
			title=_("Costo de proyecto no diferido"),
		)
		return

	if jes:
		frappe.msgprint(
			_("Costo de proyecto trasladado a proyectos en proceso: {0}").format(
				", ".join(get_link_to_form("Journal Entry", je.name) for je in jes)
			),
			alert=True,
			indicator="green",
		)
	if sin_mapa:
		frappe.msgprint(
			_("Estas cuentas de gasto no tienen cuenta de proyecto en proceso y su costo quedó en el gasto: {0}").format(
				", ".join(sin_mapa)
			),
			indicator="orange",
			title=_("Costo de proyecto no diferido"),
		)


def before_cancel_purchase_invoice(doc, method=None):
	"""Cancel (or delete, if draft) the deferral of the invoice so it can be cancelled."""
	jes = frappe.get_all(
		"Journal Entry",
		filters={"factura_de_compra_diferida": doc.name, "docstatus": ["<", 2]},
		fields=["name", "docstatus"],
	)
	if not jes:
		return

	projects = set(
		frappe.get_all("Journal Entry Account", filters={"parent": ["in", [j.name for j in jes]]}, pluck="project")
	)
	cerrados = frappe.get_all(
		"Presupuesto de Proyecto",
		filters={"project": ["in", list(projects)], "docstatus": 1, "estado": "Cerrado"},
		pluck="project",
	)
	if cerrados:
		frappe.throw(
			_("La factura tiene costo diferido de proyectos con presupuesto cerrado ({0}). Reabra el presupuesto para cancelarla.").format(
				", ".join(cerrados)
			)
		)

	for j in jes:
		if j.docstatus == 1:
			je = frappe.get_doc("Journal Entry", j.name)
			je.flags.ignore_permissions = True
			je.cancel()
		else:
			frappe.delete_doc("Journal Entry", j.name, ignore_permissions=True)


# --- Pending invoices (catch-up) ----------------------------------------------------------------------------------


def get_facturas_pendientes(project, company):
	"""Submitted Purchase Invoices with cost of `project` on a mapped expense account and no deferral for the
	project. Only meaningful while the budget is Activo (deferral needs it)."""
	mapa = get_mapa_proyectos_en_proceso(company)
	if not mapa:
		return []
	rows = frappe.db.sql(
		"""
		select gle.voucher_no factura, pi.posting_date, pi.supplier, pi.supplier_name, sum(gle.debit - gle.credit) monto
		from `tabGL Entry` gle
		join `tabPurchase Invoice` pi on pi.name = gle.voucher_no
		where gle.voucher_type = 'Purchase Invoice' and gle.project = %(project)s and gle.company = %(company)s
			and gle.is_cancelled = 0 and gle.account in %(cuentas)s
			and not exists (
				select 1 from `tabJournal Entry` je
				join `tabJournal Entry Account` jea on jea.parent = je.name
				where je.factura_de_compra_diferida = gle.voucher_no and je.docstatus < 2 and jea.project = %(project)s
			)
		group by gle.voucher_no, pi.posting_date, pi.supplier, pi.supplier_name
		having round(sum(gle.debit - gle.credit), 2) != 0
		order by pi.posting_date, gle.voucher_no
		""",
		{"project": project, "company": company, "cuentas": list(mapa)},
		as_dict=True,
	)
	return rows


def diferir_facturas(project, company, facturas, posting_date):
	"""Deferral of the project's cost in each invoice, on `posting_date`. Returns the Journal Entries created."""
	pendientes = {r.factura for r in get_facturas_pendientes(project, company)}
	creados = []
	for factura in facturas:
		if factura not in pendientes:
			frappe.throw(_("La factura {0} no tiene costo pendiente de diferir para {1}.").format(factura, project))
		jes, _sin_mapa = crear_diferimiento(factura, posting_date=posting_date, projects={project})
		creados.extend(je.name for je in jes)
	return creados


# --- Balances and release -----------------------------------------------------------------------------------------


def get_costo_diferido(project, company):
	"""{cuenta de gasto: {diferido, liberado, saldo, cuenta_proyecto_en_proceso}} of the project, from the
	Diferimiento and Liberación entries (draft and submitted), so a release waiting for approval is not offered
	twice."""
	rows = frappe.db.sql(
		"""
		select jea.account, je.tipo_asiento_presupuesto tipo, sum(jea.debit - jea.credit) neto
		from `tabJournal Entry Account` jea
		join `tabJournal Entry` je on je.name = jea.parent
		join `tabAccount` acc on acc.name = jea.account
		where je.docstatus < 2 and je.company = %s and jea.project = %s and acc.root_type = 'Expense'
			and je.tipo_asiento_presupuesto in %s
		group by jea.account, je.tipo_asiento_presupuesto
		""",
		(company, project, TIPOS_COSTO),
		as_dict=True,
	)
	mapa = get_mapa_proyectos_en_proceso(company)
	resultado = defaultdict(lambda: frappe._dict(diferido=0.0, liberado=0.0))
	for r in rows:
		if r.tipo == TIPO_DIFERIMIENTO:
			resultado[r.account].diferido += -flt(r.neto)  # credit to the expense account
		else:
			resultado[r.account].liberado += flt(r.neto)  # debit to the expense account
	for cuenta, d in resultado.items():
		d.saldo = flt(d.diferido - d.liberado, 2)
		# the mapping is the one in force now: changing it while a project has deferred cost strands that cost
		d.cuenta_proyecto_en_proceso = mapa.get(cuenta)
	return dict(resultado)


def crear_liberacion(reconocimiento):
	"""Draft Liberación de Costo of a submitted Reconocimiento (Reversión or Cierre). Never submitted here."""
	filas = [r for r in reconocimiento.liberacion if flt(r.monto, 2) > 0]
	if not filas:
		return None

	if reconocimiento.tipo == "Cierre":
		titulo = _("Cierre: liberación de costo de proyecto {0}").format(reconocimiento.project)
	else:
		titulo = _("Liberación de costo de proyecto {0}").format(reconocimiento.project)

	je = frappe.new_doc("Journal Entry")
	je.voucher_type = "Journal Entry"
	je.company = reconocimiento.company
	je.posting_date = reconocimiento.posting_date
	je.title = titulo
	je.user_remark = f"{titulo}\n{reconocimiento.name}"
	je.reconocimiento_de_ingreso_de_proyecto = reconocimiento.name
	je.presupuesto_de_proyecto = reconocimiento.presupuesto
	je.tipo_asiento_presupuesto = TIPO_LIBERACION
	fila_base = frappe._dict(project=reconocimiento.project, cost_center=reconocimiento.cost_center)
	for r in filas:
		_agregar_traslado(je, fila_base, desde=r.cuenta_proyecto_en_proceso, hacia=r.cuenta_gasto, monto=r.monto)

	je.flags.ignore_permissions = True
	je.insert()
	return je


def get_saldo_contable(project, company, accounts):
	"""Debit − credit of `accounts` for the project: GL (submitted) plus draft Journal Entries."""
	accounts = [a for a in accounts if a]
	if not accounts:
		return 0.0
	gl = frappe.db.sql(
		"""select sum(debit - credit) from `tabGL Entry`
		where project = %s and company = %s and is_cancelled = 0 and account in %s""",
		(project, company, accounts),
	)[0][0]
	borradores = frappe.db.sql(
		"""select sum(jea.debit - jea.credit) from `tabJournal Entry Account` jea
		join `tabJournal Entry` je on je.name = jea.parent
		where je.docstatus = 0 and je.company = %s and jea.project = %s and jea.account in %s""",
		(company, project, accounts),
	)[0][0]
	return flt(flt(gl) + flt(borradores), 2)
