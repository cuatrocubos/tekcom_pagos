# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, getdate

from tekcom_pagos.presupuestos.costeo import _ordenar_categorias

MESES = ("Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic")
DOCTYPE = "Reconocimiento de Ingreso de Proyecto"


def execute(filters=None):
	"""Progress entered each month per project and category (Mensual Reconocimientos): one column per month,
	the project row has the progress weighted by sale price. Months without a Reconocimiento stay empty."""
	filters = frappe._dict(filters or {})
	valor = "ingreso_devengado" if filters.valor == "Ingreso Devengado" else "porcentaje_avance"
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")

	condiciones = {"company": filters.company, "tipo": "Mensual", "docstatus": ["<", 2] if filters.incluir_borradores else 1}
	if filters.project:
		condiciones["project"] = filters.project
	if filters.presupuesto:
		condiciones["presupuesto"] = filters.presupuesto
	fechas = []
	if filters.from_date:
		fechas.append([DOCTYPE, "fecha_periodo", ">=", getdate(filters.from_date)])
	if filters.to_date:
		fechas.append([DOCTYPE, "fecha_periodo", "<=", getdate(filters.to_date)])

	reconocimientos = frappe.get_all(
		DOCTYPE,
		filters=[[DOCTYPE, k, *(v if isinstance(v, list) else ["=", v])] for k, v in condiciones.items()] + fechas,
		fields=["name", "project", "project_name", "periodo", "docstatus", "porcentaje_avance", "ingreso_devengado", "valor_contrato"],
		order_by="periodo",
	)
	if not reconocimientos:
		return get_columns([], valor), []

	periodos = sorted({r.periodo for r in reconocimientos})
	avance = frappe.get_all(
		"Avance de Categoria de Reconocimiento",
		filters={"parent": ["in", [r.name for r in reconocimientos]], "parenttype": DOCTYPE},
		fields=["parent", "categoria", "venta", "porcentaje_avance", "ingreso_devengado"],
	)
	por_rip = {r.name: r for r in reconocimientos}

	proyectos = {}
	for r in reconocimientos:
		p = proyectos.setdefault(r.project, frappe._dict(nombre=r.project_name, venta=flt(r.valor_contrato), meses={}, categorias={}, borradores=set()))
		p.meses[r.periodo] = flt(r.get(valor))
		p.venta = flt(r.valor_contrato) or p.venta
		if r.docstatus == 0:
			p.borradores.add(r.periodo)
	for a in avance:
		r = por_rip[a.parent]
		cat = proyectos[r.project].categorias.setdefault(a.categoria, frappe._dict(venta=0, meses={}))
		cat.venta = flt(a.venta)
		cat.meses[r.periodo] = flt(a.get(valor))

	data = []
	for project in sorted(proyectos):
		p = proyectos[project]
		fila = {"id": project, "parent_id": "", "indent": 0, "nombre": f"{project}: {p.nombre}", "project": project,
			"venta": p.venta, "currency": currency, "borradores": ", ".join(sorted(p.borradores))}
		fila.update({_campo(periodo): v for periodo, v in p.meses.items()})
		fila["actual"] = p.meses[max(p.meses)]
		data.append(fila)
		for categoria in _ordenar_categorias(set(p.categorias)):
			c = p.categorias[categoria]
			fila = {"id": f"{project}::{categoria}", "parent_id": project, "indent": 1, "nombre": categoria, "project": project,
				"venta": c.venta, "currency": currency}
			fila.update({_campo(periodo): v for periodo, v in c.meses.items()})
			fila["actual"] = c.meses[max(c.meses)] if c.meses else None
			data.append(fila)

	return get_columns(periodos, valor), data, None, get_chart(proyectos, periodos, valor)


def _campo(periodo):
	return "m_" + periodo.replace("-", "_")


def _etiqueta(periodo):
	anio, mes = periodo.split("-")
	return f"{MESES[int(mes) - 1]} {anio}"


def get_columns(periodos, valor):
	tipo = {"fieldtype": "Currency", "options": "currency", "width": 120} if valor == "ingreso_devengado" else {"fieldtype": "Percent", "width": 90}
	return [
		{"fieldname": "nombre", "label": _("Proyecto / Categoría"), "fieldtype": "Data", "width": 300},
		{"fieldname": "venta", "label": _("Precio de Venta"), "fieldtype": "Currency", "options": "currency", "width": 120},
		*({"fieldname": _campo(p), "label": _etiqueta(p), **tipo} for p in periodos),
		{"fieldname": "actual", "label": _("Último"), **tipo},
		{"fieldname": "borradores", "label": _("Meses en Borrador"), "fieldtype": "Data", "width": 130},
		{"fieldname": "project", "label": _("Proyecto"), "fieldtype": "Link", "options": "Project", "hidden": 1},
		{"fieldname": "currency", "label": _("Moneda"), "fieldtype": "Link", "options": "Currency", "hidden": 1},
	]


def get_chart(proyectos, periodos, valor):
	"""One project: a line per category. Several: a line per project (weighted progress)."""
	if len(periodos) < 1:
		return None
	if len(proyectos) == 1:
		categorias = next(iter(proyectos.values())).categorias
		series = {c: categorias[c].meses for c in _ordenar_categorias(set(categorias))}
	else:
		series = {p: v.meses for p, v in list(proyectos.items())[:10]}
	return {
		"data": {
			"labels": [_etiqueta(p) for p in periodos],
			"datasets": [{"name": nombre, "values": [flt(meses.get(p)) for p in periodos]} for nombre, meses in series.items()],
		},
		"type": "line",
		"fieldtype": "Currency" if valor == "ingreso_devengado" else "Percent",
	}
