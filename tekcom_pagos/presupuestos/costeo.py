"""Project spending and income from the ledger and the source documents.

Every function takes a list of projects and returns {project: value}. Amounts are in company currency and
exclude ISV: costs come from GL Entry on Expense accounts (taxes post to asset/liability accounts), billing from
the net amount of Sales Invoice items, commitments from Purchase Order item amounts.

Period Closing Voucher rows are always excluded: once GL rows carry the project, the year-end closing would cancel
the prior years' expenses of each project. Diferimiento / Liberación de Costo entries (diferimiento.py) are excluded
too: they only move the cost between the expense and the proyecto en proceso accounts.

Progress (% avance) is the one entered in the last submitted Mensual Reconocimiento; cost progress (% costo) is
only a reference.
"""

from collections import defaultdict

import frappe
from frappe.query_builder import Criterion, CustomFunction
from frappe.query_builder.functions import Coalesce, Sum
from frappe.utils import flt, getdate, now_datetime

from tekcom_pagos.presupuestos.diferimiento import TIPOS_COSTO, get_costo_diferido
from tekcom_pagos.tekcom_pagos.doctype.configuraciones_de_pagos_y_viaticos.configuraciones_de_pagos_y_viaticos import (
	get_cuentas_reconocimiento,
)

SIN_CATEGORIA = "Sin Categoría"

NullIf = CustomFunction("NULLIF", ["valor", "vacio"])


def _projects(projects):
	return [p for p in (projects or []) if p]


def sin_traslados_de_costo(gle):
	"""Criterion leaving out the GL rows of Diferimiento / Liberación de Costo Journal Entries."""
	je = frappe.qb.DocType("Journal Entry")
	traslados = frappe.qb.from_(je).select(je.name).where(je.tipo_asiento_presupuesto.isin(list(TIPOS_COSTO)))
	return (gle.voucher_type != "Journal Entry") | gle.voucher_no.notin(traslados)


def get_costo_incurrido(projects, company, hasta=None, desde=None, por_cuenta=False):
	"""GL debit − credit on Expense accounts per project (per project and account with `por_cuenta`).

	`desde` is a date or a {project: date} floor; rows before it are ignored."""
	projects = _projects(projects)
	if not projects:
		return {}

	gle = frappe.qb.DocType("GL Entry")
	account = frappe.qb.DocType("Account")
	query = (
		frappe.qb.from_(gle)
		.join(account)
		.on(account.name == gle.account)
		.select(gle.project, Sum(gle.debit - gle.credit).as_("monto"))
		.where(
			(gle.project.isin(projects))
			& (gle.company == company)
			& (gle.is_cancelled == 0)
			& (account.root_type == "Expense")
			& (gle.voucher_type != "Period Closing Voucher")
			& sin_traslados_de_costo(gle)
		)
		.groupby(gle.project)
	)
	if hasta:
		query = query.where(gle.posting_date <= getdate(hasta))
	if isinstance(desde, dict):
		pisos = {p: getdate(d) for p, d in desde.items() if d and p in projects}
		if pisos:
			query = query.where(
				Criterion.any(
					[(gle.project == p) & (gle.posting_date >= d) for p, d in pisos.items()]
					+ [gle.project.notin(list(pisos))]
				)
			)
	elif desde:
		query = query.where(gle.posting_date >= getdate(desde))

	if por_cuenta:
		query = query.select(gle.account).groupby(gle.account)
		resultado = defaultdict(dict)
		for row in query.run(as_dict=True):
			resultado[row.project][row.account] = flt(row.monto)
		return dict(resultado)

	return {row.project: flt(row.monto) for row in query.run(as_dict=True)}


def get_resolvedor_de_categorias(company):
	"""Function account -> category. An account belongs to the most specific mapped account (itself or a group
	above it); unmapped accounts go to the default category."""
	mapeos = frappe.db.sql(
		"""
		select cat.name categoria, acc.lft, acc.rgt
		from `tabCuenta de Categoria de Presupuesto` cc
		join `tabCategoria de Presupuesto` cat on cat.name = cc.parent
		join `tabAccount` acc on acc.name = cc.account
		where cc.company = %s and cc.parenttype = 'Categoria de Presupuesto' and ifnull(cat.disabled, 0) = 0
		order by acc.lft desc
		""",
		company,
		as_dict=True,
	)
	predeterminada = get_categoria_predeterminada()
	cache = {}

	def resolver(account):
		if account not in cache:
			lft, rgt = frappe.get_cached_value("Account", account, ["lft", "rgt"])
			cache[account] = next(
				(m.categoria for m in mapeos if m.lft <= lft and m.rgt >= rgt),
				predeterminada,
			)
		return cache[account]

	return resolver


def get_categoria_predeterminada():
	return (
		frappe.db.get_value("Categoria de Presupuesto", {"es_predeterminada": 1, "disabled": 0}, "name")
		or SIN_CATEGORIA
	)


def get_costo_por_categoria(projects, company, hasta=None, desde=None):
	"""{project: {categoria: monto}}"""
	por_cuenta = get_costo_incurrido(projects, company, hasta=hasta, desde=desde, por_cuenta=True)
	resolver = get_resolvedor_de_categorias(company)
	resultado = {}
	for project, cuentas in por_cuenta.items():
		categorias = defaultdict(float)
		for account, monto in cuentas.items():
			categorias[resolver(account)] += monto
		resultado[project] = dict(categorias)
	return resultado


def get_comprometido(projects, company):
	"""Open Purchase Orders not yet billed (same rule as erpnext Budget `get_ordered_amount`)."""
	projects = _projects(projects)
	if not projects:
		return {}
	po = frappe.qb.DocType("Purchase Order")
	poi = frappe.qb.DocType("Purchase Order Item")
	project = Coalesce(NullIf(poi.project, ""), po.project)
	rows = (
		frappe.qb.from_(poi)
		.join(po)
		.on(po.name == poi.parent)
		.select(project.as_("project"), Sum((poi.amount - poi.billed_amt) * Coalesce(po.conversion_rate, 1)).as_("monto"))
		.where(
			(po.docstatus == 1)
			& (po.company == company)
			& (po.status.notin(["Closed", "Completed"]))
			& (poi.amount > poi.billed_amt)
			& (project.isin(projects))
		)
		.groupby(project)
		.run(as_dict=True)
	)
	return {row.project: flt(row.monto) for row in rows}


def _facturas_por_proyecto(projects, company, hasta=None):
	si = frappe.qb.DocType("Sales Invoice")
	sii = frappe.qb.DocType("Sales Invoice Item")
	project = Coalesce(NullIf(sii.project, ""), si.project)
	query = (
		frappe.qb.from_(sii)
		.join(si)
		.on(si.name == sii.parent)
		.select(
			project.as_("project"),
			si.name.as_("invoice"),
			Sum(sii.base_net_amount).as_("neto"),
			si.currency,
			si.party_account_currency,
			si.grand_total,
			si.rounded_total,
			si.base_grand_total,
			si.base_rounded_total,
			si.outstanding_amount,
		)
		.where((si.docstatus == 1) & (si.company == company) & (project.isin(projects)))
		.groupby(project, si.name)
	)
	if hasta:
		query = query.where(si.posting_date <= getdate(hasta))
	return query.run(as_dict=True)


def get_facturado(projects, company, hasta=None):
	"""Net (sin ISV) amount of submitted Sales Invoice items per project; the item's project, else the header's."""
	projects = _projects(projects)
	if not projects:
		return {}
	resultado = defaultdict(float)
	for row in _facturas_por_proyecto(projects, company, hasta):
		resultado[row.project] += flt(row.neto)
	return dict(resultado)


def get_cobrado(projects, company, hasta=None):
	"""Part of the billed net amount already collected, in proportion to what each invoice has paid."""
	projects = _projects(projects)
	if not projects:
		return {}
	resultado = defaultdict(float)
	for row in _facturas_por_proyecto(projects, company, hasta):
		if row.party_account_currency == row.currency:
			total = flt(row.rounded_total) or flt(row.grand_total)
		else:
			total = flt(row.base_rounded_total) or flt(row.base_grand_total)
		pendiente = flt(row.outstanding_amount) / total if total else 0
		resultado[row.project] += flt(row.neto) * (1 - min(max(pendiente, 0), 1))
	return dict(resultado)


def get_reconocido(projects, hasta=None, excluir=None):
	"""Income to be perceived recognized so far: sum of submitted Reconocimientos (any type)."""
	projects = _projects(projects)
	if not projects:
		return {}
	filters = {"project": ["in", projects], "docstatus": 1}
	if hasta:
		filters["fecha_periodo"] = ["<=", getdate(hasta)]
	if excluir:
		filters["name"] = ["!=", excluir]
	rows = frappe.get_all(
		"Reconocimiento de Ingreso de Proyecto",
		filters=filters,
		fields=["project", "sum(monto_del_mes) as monto"],
		group_by="project",
	)
	return {row.project: flt(row.monto) for row in rows}


def get_reconocido_contabilizado(projects, company):
	"""Credit − debit of the recognition income account per project in the GL (submitted JEs only)."""
	projects = _projects(projects)
	cuenta = get_cuentas_reconocimiento(company, throw=False).ingreso
	if not projects or not cuenta:
		return {}
	gle = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gle)
		.select(gle.project, Sum(gle.credit - gle.debit).as_("monto"))
		.where((gle.project.isin(projects)) & (gle.account == cuenta) & (gle.is_cancelled == 0))
		.groupby(gle.project)
		.run(as_dict=True)
	)
	return {row.project: flt(row.monto) for row in rows}


def get_presupuestos(projects=None, company=None, estados=("Activo", "Cerrado")):
	"""Submitted budget per project (one per project is enforced on submit)."""
	filters = {"docstatus": 1, "estado": ["in", list(estados)]}
	if projects is not None:
		projects = _projects(projects)
		if not projects:
			return {}
		filters["project"] = ["in", projects]
	if company:
		filters["company"] = company
	presupuestos = frappe.get_all(
		"Presupuesto de Proyecto",
		filters=filters,
		fields=[
			"name", "project", "project_name", "customer", "company", "estado", "valor_contrato", "total_venta",
			"total_costo", "fecha_inicio_costos", "cost_center", "reconocer_ingresos", "fecha_cierre",
		],
		order_by="creation desc",
	)
	resultado = {}
	for p in presupuestos:
		resultado.setdefault(p.project, p)
	return resultado


def get_partidas(presupuestos):
	"""{presupuesto: {categoria: {venta, costo}}}"""
	if not presupuestos:
		return {}
	resultado = defaultdict(lambda: defaultdict(lambda: {"venta": 0.0, "costo": 0.0}))
	for row in frappe.get_all(
		"Partida de Presupuesto de Proyecto",
		filters={"parent": ["in", list(presupuestos)], "parenttype": "Presupuesto de Proyecto"},
		fields=["parent", "categoria", "venta", "costo"],
	):
		resultado[row.parent][row.categoria]["venta"] += flt(row.venta)
		resultado[row.parent][row.categoria]["costo"] += flt(row.costo)
	return resultado


def get_avance(projects, hasta=None):
	"""Progress of the last submitted Mensual of each project: {project: {porcentaje_avance, categorias: {c: %}}}."""
	projects = _projects(projects)
	if not projects:
		return {}
	filters = {"project": ["in", projects], "docstatus": 1, "tipo": "Mensual"}
	if hasta:
		filters["fecha_periodo"] = ["<=", getdate(hasta)]
	ultimos = {}
	for row in frappe.get_all(
		"Reconocimiento de Ingreso de Proyecto",
		filters=filters,
		fields=["name", "project", "porcentaje_avance"],
		order_by="fecha_periodo desc, creation desc",
	):
		ultimos.setdefault(row.project, row)
	categorias = defaultdict(dict)
	if ultimos:
		por_nombre = {r.name: r.project for r in ultimos.values()}
		for row in frappe.get_all(
			"Avance de Categoria de Reconocimiento",
			filters={"parent": ["in", list(por_nombre)], "parenttype": "Reconocimiento de Ingreso de Proyecto"},
			fields=["parent", "categoria", "porcentaje_avance"],
		):
			categorias[por_nombre[row.parent]][row.categoria] = flt(row.porcentaje_avance)
	return {
		p: frappe._dict(porcentaje_avance=flt(r.porcentaje_avance), categorias=categorias.get(p, {}))
		for p, r in ultimos.items()
	}


def porcentaje_avance(costo_incurrido, costo_presupuestado):
	"""Cost-to-cost progress as a fraction, capped at 1."""
	if flt(costo_presupuestado) <= 0:
		return 0.0
	return min(1.0, max(0.0, flt(costo_incurrido) / flt(costo_presupuestado)))


def get_resumen(projects, company, hasta=None, por_categoria=False):
	"""Everything the reports and the Project form show, per project."""
	projects = _projects(projects)
	if not projects:
		return {}

	presupuestos = get_presupuestos(projects)
	desde = {p: b.fecha_inicio_costos for p, b in presupuestos.items() if b.fecha_inicio_costos}
	incurrido = get_costo_incurrido(projects, company, hasta=hasta, desde=desde)
	comprometido = get_comprometido(projects, company)
	facturado = get_facturado(projects, company, hasta=hasta)
	cobrado = get_cobrado(projects, company, hasta=hasta)
	reconocido = get_reconocido(projects, hasta=hasta)
	contabilizado = get_reconocido_contabilizado(projects, company)
	avance = get_avance(projects, hasta=hasta)
	categorias = get_costo_por_categoria(projects, company, hasta=hasta, desde=desde) if por_categoria else {}
	partidas = get_partidas([b.name for b in presupuestos.values()]) if por_categoria else {}

	resultado = {}
	for project in projects:
		b = presupuestos.get(project) or frappe._dict()
		venta = flt(b.valor_contrato)
		costo = flt(b.total_costo)
		gasto = flt(incurrido.get(project))
		pct = flt((avance.get(project) or {}).get("porcentaje_avance")) / 100
		ingreso = flt(reconocido.get(project)) + flt(facturado.get(project))
		fila = frappe._dict(
			project=project,
			presupuesto=b.name,
			estado=b.estado,
			customer=b.customer,
			presupuesto_venta=venta,
			presupuesto_costo=costo,
			comprometido=flt(comprometido.get(project)),
			incurrido=gasto,
			porcentaje_avance=pct * 100,
			porcentaje_costo=porcentaje_avance(gasto, costo) * 100 if costo else 0,
			ingreso_devengado=pct * venta,
			reconocido=flt(reconocido.get(project)),
			reconocido_contabilizado=flt(contabilizado.get(project)),
			facturado=flt(facturado.get(project)),
			cobrado=flt(cobrado.get(project)),
			utilidad_estimada=venta - costo if b.name else 0,
			utilidad_a_la_fecha=ingreso - gasto,
			utilidad_proyectada=(venta - max(costo, gasto + flt(comprometido.get(project)))) if b.name else 0,
			excede_presupuesto=bool(b.name and costo and gasto > costo),
		)
		if por_categoria:
			gastos = categorias.get(project, {})
			plan = partidas.get(b.name, {}) if b.name else {}
			avance_cat = (avance.get(project) or {}).get("categorias") or {}
			fila.por_categoria = [
				frappe._dict(
					categoria=categoria,
					presupuesto_venta=flt(plan.get(categoria, {}).get("venta")),
					presupuesto_costo=flt(plan.get(categoria, {}).get("costo")),
					incurrido=flt(gastos.get(categoria)),
					porcentaje_avance=avance_cat.get(categoria),
				)
				for categoria in _ordenar_categorias(set(plan) | set(gastos))
			]
		resultado[project] = fila
	return resultado


def _ordenar_categorias(categorias):
	orden = {c.name: (c.orden or 0) for c in frappe.get_all("Categoria de Presupuesto", fields=["name", "orden"])}
	return sorted(categorias, key=lambda c: (orden.get(c, 9999), c))


@frappe.whitelist()
def get_resumen_proyecto(project):
	frappe.has_permission("Project", "read", project, throw=True)
	company = frappe.db.get_value("Project", project, "company")
	resumen = get_resumen([project], company, por_categoria=True).get(project)
	borrador = frappe.db.get_value("Presupuesto de Proyecto", {"project": project, "docstatus": 0}, "name")
	return {"resumen": resumen, "borrador": borrador, "currency": frappe.get_cached_value("Company", company, "default_currency")}


def _actualizar_partidas(presupuesto, por_categoria):
	"""% avance and % costo of each budget line (its category)."""
	categorias = {c.categoria: c for c in por_categoria or []}
	for row in frappe.get_all(
		"Partida de Presupuesto de Proyecto",
		filters={"parent": presupuesto, "parenttype": "Presupuesto de Proyecto"},
		fields=["name", "categoria", "costo"],
	):
		c = categorias.get(row.categoria) or frappe._dict()
		frappe.db.set_value(
			"Partida de Presupuesto de Proyecto",
			row.name,
			{
				"porcentaje_avance": flt(c.porcentaje_avance),
				"porcentaje_costo": flt(c.incurrido) / flt(row.costo) * 100 if flt(row.costo) else 0,
			},
			update_modified=False,
		)


def actualizar_resumen_presupuestos(presupuestos):
	"""Store the summary on the budgets (list/number cards only; reports compute live)."""
	por_compania = defaultdict(list)
	for name, project, company in frappe.get_all(
		"Presupuesto de Proyecto",
		filters={"name": ["in", list(presupuestos)], "docstatus": 1},
		fields=["name", "project", "company"],
		as_list=True,
	):
		por_compania[company].append((name, project))

	ahora = now_datetime()
	for company, filas in por_compania.items():
		resumen = get_resumen([project for _, project in filas], company, por_categoria=True)
		for name, project in filas:
			r = resumen[project]
			_actualizar_partidas(name, r.por_categoria)
			diferido = sum(d.saldo for d in get_costo_diferido(project, company).values())
			frappe.db.set_value(
				"Presupuesto de Proyecto",
				name,
				{
					"costo_incurrido": r.incurrido,
					"comprometido": r.comprometido,
					"costo_diferido": diferido,
					"porcentaje_avance": r.porcentaje_avance,
					"porcentaje_costo": r.porcentaje_costo,
					"ingreso_reconocido": r.reconocido,
					"facturado": r.facturado,
					"cobrado": r.cobrado,
					"utilidad_a_la_fecha": r.utilidad_a_la_fecha,
					"resumen_actualizado": ahora,
				},
				update_modified=False,
			)
