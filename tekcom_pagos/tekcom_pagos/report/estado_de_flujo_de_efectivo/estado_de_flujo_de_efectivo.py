# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

"""Cash flow statement (indirect method) laid out like accounting's EEFF workbook (FE TEKCOM M-M / A-A).

Each balance sheet account belongs to the line of its deepest group whose account number is mapped below, so one
mapping serves every company that shares the chart of accounts. A line is the movement (credit - debit) of its
accounts in the period, which is the balance sheet variation accounting computes by hand; the accounts under the
EFECTIVO groups are the cash being explained. Accounts under no mapped group land on "Sin clasificar", so the net
flow always equals the change in cash and "Diferencia" stays at zero."""

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.report.financial_statements import get_columns, get_period_list

EFECTIVO = ("1001",)
UTILIDAD = "utilidad"
SIN_CLASIFICAR = "sin_clasificar"

# (key, section, label of its total, lines); a line is (key, label, account numbers of the groups it takes)
SECCIONES = (
	(
		"operacion",
		"Actividades de Operación",
		"Flujo neto de actividades de operación",
		(
			(UTILIDAD, "Utilidad (pérdida) del período", ()),
			("utilidades_acumuladas", "Ajustes a utilidades acumuladas", ("3004", "3005")),
			("depreciacion", "Depreciación y amortización acumulada", ("110102",)),
			("cuentas_por_cobrar", "Cuentas por cobrar", ("1002", "1003", "1103")),
			("inventarios", "Inventarios", ("1004",)),
			(
				"cuentas_por_pagar",
				"Cuentas y documentos por pagar",
				# 20020103 SOBREGIRO BANCARIO sits under 2002 but accounting reports it with payables
				("2001", "2003", "2004", "2005", "2006", "22", "20020103"),
			),
			(SIN_CLASIFICAR, "Otras cuentas de balance (sin clasificar)", ()),
		),
	),
	(
		"inversion",
		"Actividades de Inversión",
		"Flujo neto de actividades de inversión",
		(
			("propiedad_planta_equipo", "Propiedad, planta y equipo", ("110101",)),
			("proyectos_en_desarrollo", "Proyectos en desarrollo", ("1006",)),
			("activos_diferidos", "Activos diferidos", ("1005", "1102")),
		),
	),
	(
		"financiamiento",
		"Actividades de Financiamiento",
		"Flujo neto de actividades de financiamiento",
		(
			("prestamos_corto_plazo", "Préstamos por pagar C/P", ("2002",)),
			("prestamos_largo_plazo", "Préstamos por pagar L/P", ("21",)),
			("capital", "Capital y reservas", ("3001", "3002", "3003")),
		),
	),
)

# shown after the line of its key: (key, label, lines it adds up)
SUBTOTALES = {"depreciacion": ("ganancia_ajustada", "Ganancia ajustada", (UTILIDAD, "utilidades_acumuladas", "depreciacion"))}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	period_list = get_period_list(
		filters.from_fiscal_year,
		filters.to_fiscal_year,
		filters.period_start_date,
		filters.period_end_date,
		filters.filter_based_on,
		filters.periodicity,
		accumulated_values=filters.accumulated_values,
		company=filters.company,
		reset_period_on_fy_change=False,
	)
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")
	linea_de_cuenta, cuentas_de_efectivo = clasificar_cuentas(filters.company)

	# line -> account -> period key -> amount
	movimientos = {}
	efectivo = {}
	for period in period_list:
		desde = period_list[0].from_date if filters.accumulated_values else period.from_date
		for cuenta, monto in get_movimientos(filters, desde, period.to_date).items():
			if cuenta in cuentas_de_efectivo:
				continue
			linea = linea_de_cuenta.get(cuenta, SIN_CLASIFICAR)
			movimientos.setdefault(linea, {}).setdefault(cuenta, {})[period.key] = monto
		efectivo[period.key] = (
			get_saldo_inicial(filters, cuentas_de_efectivo, desde, period.to_date),
			get_saldo(filters, cuentas_de_efectivo, period.to_date),
		)

	keys = [p.key for p in period_list]
	total_keys = keys[-1:] if filters.accumulated_values else keys
	rango = {"from_date": period_list[0].from_date, "to_date": period_list[-1].to_date}

	def fila(seccion, nombre, valores, parent=None, indent=0, total=True, **extra):
		row = {"section": seccion, "section_name": nombre, "parent_section": parent, "indent": indent,
			"currency": currency, **rango, **extra}
		row.update({k: flt(valores.get(k), 2) for k in keys if k in valores})
		if total:
			row["total"] = flt(sum(flt(valores.get(k)) for k in total_keys), 2)
		return row

	data, resumen, por_linea = [], [], {}
	flujo_neto = {k: 0.0 for k in keys}
	for seccion, titulo, titulo_total, lineas in SECCIONES:
		data.append(fila(seccion, _(titulo), {}, total=False))
		total_seccion = {k: 0.0 for k in keys}
		for linea, etiqueta, _numeros in lineas:
			cuentas = movimientos.get(linea, {})
			if linea == SIN_CLASIFICAR and not any(flt(v) for m in cuentas.values() for v in m.values()):
				continue
			valores = {k: sum(flt(m.get(k)) for m in cuentas.values()) for k in keys}
			por_linea[linea] = valores
			data.append(fila(linea, _(etiqueta), valores, seccion, 1, accounts=list(cuentas) or None))
			for cuenta, montos in sorted(cuentas.items()):
				if any(flt(v, 2) for v in montos.values()):
					data.append(fila(f"{linea}::{cuenta}", cuenta, montos, linea, 2, account=cuenta))
			for k in keys:
				total_seccion[k] += valores[k]
			if linea in SUBTOTALES:
				clave, etiqueta_sub, sumandos = SUBTOTALES[linea]
				valores = {k: sum(por_linea.get(s, {}).get(k, 0.0) for s in sumandos) for k in keys}
				data.append(fila(clave, _(etiqueta_sub), valores, seccion, 1))
		data.append(fila(f"total_{seccion}", _(titulo_total), total_seccion))
		data.append({})
		resumen.append((_(titulo_total), total_seccion))
		for k in keys:
			flujo_neto[k] += total_seccion[k]

	inicial = {k: efectivo[k][0] for k in keys}
	final = {k: inicial[k] + flujo_neto[k] for k in keys}
	en_caja = {k: efectivo[k][1] for k in keys}
	diferencia = {k: final[k] - en_caja[k] for k in keys}
	primero, ultimo = keys[:1], keys[-1:]
	for clave, etiqueta, valores, total_de in (
		("flujo_neto", "Flujo de efectivo neto", flujo_neto, total_keys),
		("saldo_inicial", "Saldo inicial", inicial, primero),
		("saldo_final", "Saldo final", final, ultimo),
		("saldo_en_caja", "Saldo en caja", en_caja, ultimo),
		("diferencia", "Diferencia", diferencia, ultimo),
	):
		row = fila(clave, _(etiqueta), valores, total=False)
		row["total"] = flt(sum(flt(valores[k]) for k in total_de), 2)
		if clave == "saldo_en_caja":
			row["accounts"] = sorted(cuentas_de_efectivo)
		data.append(row)

	columns = get_columns(filters.periodicity, period_list, filters.accumulated_values, filters.company, True)
	columns[0].update({"label": _("Concepto"), "fieldtype": "Data", "options": None, "width": 360})
	report_summary = [
		{"label": label, "value": sum(flt(v[k]) for k in total_keys), "datatype": "Currency", "currency": currency}
		for label, v in [*resumen, (_("Flujo de efectivo neto"), flujo_neto)]
	]
	return columns, data, None, None, report_summary


def clasificar_cuentas(company):
	"""Line of each leaf account and the set of cash accounts. The deepest mapped group containing an account
	decides its line; income and expense accounts make up the profit line."""
	cuentas = frappe.get_all(
		"Account",
		filters={"company": company},
		fields=["name", "account_number", "lft", "rgt", "root_type", "is_group"],
	)
	linea_de_numero = {n: "efectivo" for n in EFECTIVO}
	for _seccion, _titulo, _total, lineas in SECCIONES:
		for linea, _etiqueta, numeros in lineas:
			linea_de_numero.update({n: linea for n in numeros})
	grupos = sorted(
		((c.lft, c.rgt, linea_de_numero[c.account_number]) for c in cuentas if c.account_number in linea_de_numero),
		reverse=True,
	)

	linea_de_cuenta, efectivo = {}, set()
	for c in cuentas:
		if c.is_group:
			continue
		if c.root_type in ("Income", "Expense"):
			linea_de_cuenta[c.name] = UTILIDAD
			continue
		linea = next((g[2] for g in grupos if g[0] <= c.lft and c.rgt <= g[1]), SIN_CLASIFICAR)
		if linea == "efectivo":
			efectivo.add(c.name)
		else:
			linea_de_cuenta[c.name] = linea
	return linea_de_cuenta, efectivo


def condiciones_gl(filters):
	"""Finance book and opening entry conditions, as ERPNext's Cash Flow applies them."""
	cond = " and is_cancelled = 0"
	libros = [filters.finance_book] if filters.finance_book else []
	if filters.include_default_book_entries:
		libro_empresa = frappe.get_cached_value("Company", filters.company, "default_finance_book")
		if libro_empresa:
			libros.append(libro_empresa)
	libros = ", ".join(frappe.db.escape(b) for b in ["", *libros])
	cond += f" and ifnull(finance_book, '') in ({libros})"
	return cond


def excluir_apertura():
	return not frappe.get_single_value("Accounts Settings", "ignore_is_opening_check_for_reporting")


def get_movimientos(filters, desde, hasta):
	"""credit - debit per account in the range, without period closing vouchers (their profit is already on the
	profit line) and, unless Accounts Settings says otherwise, without opening entries (they belong to the
	opening balance)."""
	cond = condiciones_gl(filters)
	if excluir_apertura():
		cond += " and is_opening != 'Yes'"
	return dict(
		frappe.db.sql(
			f"""select account, sum(credit) - sum(debit) from `tabGL Entry`
			where company = %(company)s and posting_date between %(desde)s and %(hasta)s
				and voucher_type != 'Period Closing Voucher' {cond}
			group by account""",
			{"company": filters.company, "desde": desde, "hasta": hasta},
		)
	)


def get_saldo(filters, cuentas, hasta, desde=None, solo_apertura=False):
	if not cuentas:
		return 0.0
	cond = condiciones_gl(filters)
	if desde:
		cond += " and posting_date >= %(desde)s"
	if solo_apertura:
		cond += " and is_opening = 'Yes'"
	return flt(
		frappe.db.sql(
			f"""select sum(debit) - sum(credit) from `tabGL Entry`
			where company = %(company)s and account in %(cuentas)s and posting_date <= %(hasta)s {cond}""",
			{"company": filters.company, "cuentas": tuple(cuentas), "desde": desde, "hasta": hasta},
		)[0][0]
	)


def get_saldo_inicial(filters, cuentas, desde, hasta):
	"""Cash before the range, plus opening entries inside it when those are left out of the movements."""
	saldo = get_saldo(filters, cuentas, frappe.utils.add_days(desde, -1))
	if excluir_apertura():
		saldo += get_saldo(filters, cuentas, hasta, desde=desde, solo_apertura=True)
	return saldo
