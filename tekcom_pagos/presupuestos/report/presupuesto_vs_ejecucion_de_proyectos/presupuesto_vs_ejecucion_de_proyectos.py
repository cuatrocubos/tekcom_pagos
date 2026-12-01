# Copyright (c) 2026, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from tekcom_pagos.presupuestos.costeo import get_presupuestos, get_resumen

COLUMNAS_SUMA = (
	"presupuesto_venta",
	"presupuesto_costo",
	"comprometido",
	"incurrido",
	"disponible",
	"ingreso_devengado",
	"reconocido",
	"reconocido_contabilizado",
	"facturado",
	"cobrado",
	"utilidad_estimada",
	"utilidad_a_la_fecha",
	"utilidad_proyectada",
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")
	projects = get_projects(filters)
	resumen = get_resumen(projects, filters.company, hasta=filters.hasta, por_categoria=filters.por_categoria)
	nombres = dict(frappe.get_all("Project", filters={"name": ["in", projects or [""]]}, fields=["name", "project_name"], as_list=True))

	data = []
	for project in projects:
		r = resumen[project]
		if not r.presupuesto and not (r.incurrido or r.comprometido or r.facturado):
			continue
		fila = dict(r)
		fila.update(
			id=project,
			parent_id="",
			indent=0,
			nombre=nombres.get(project),
			disponible=r.presupuesto_costo - r.incurrido if r.presupuesto else 0,
			currency=currency,
		)
		fila.pop("por_categoria", None)
		data.append(fila)

		for c in r.get("por_categoria") or []:
			data.append({
				"id": f"{project}::{c.categoria}",
				"parent_id": project,
				"indent": 1,
				"nombre": c.categoria,
				"presupuesto_venta": c.presupuesto_venta,
				"presupuesto_costo": c.presupuesto_costo,
				"incurrido": c.incurrido,
				"disponible": c.presupuesto_costo - c.incurrido,
				"porcentaje_avance": c.porcentaje_avance,
				"porcentaje_costo": c.incurrido / c.presupuesto_costo * 100 if c.presupuesto_costo else None,
				"currency": currency,
			})

	proyectos = [d for d in data if not d["indent"]]
	if len(proyectos) > 1:
		total = {k: sum(flt(d.get(k)) for d in proyectos) for k in COLUMNAS_SUMA}
		total.update(id="total", parent_id="", indent=0, nombre=_("Total"), currency=currency, bold=1)
		total["porcentaje_avance"] = total["ingreso_devengado"] / total["presupuesto_venta"] * 100 if total["presupuesto_venta"] else None
		total["porcentaje_costo"] = total["incurrido"] / total["presupuesto_costo"] * 100 if total["presupuesto_costo"] else None
		data.append(total)

	return get_columns(), data, None, get_chart(proyectos, currency)


def get_projects(filters):
	if filters.project:
		return [filters.project]

	estados = [filters.estado] if filters.estado else ["Activo", "Cerrado"]
	presupuestos = get_presupuestos(company=filters.company, estados=estados)
	projects = set(presupuestos)
	if filters.customer:
		projects = {p for p, b in presupuestos.items() if b.customer == filters.customer}

	if filters.incluir_sin_presupuesto and not filters.estado:
		project_filters = {"company": filters.company, "status": ["!=", "Cancelled"]}
		if filters.customer:
			project_filters["customer"] = filters.customer
		projects |= set(frappe.get_all("Project", filters=project_filters, pluck="name"))

	return sorted(projects)


def get_columns():
	def moneda(fieldname, label, width=120):
		return {"fieldname": fieldname, "label": label, "fieldtype": "Currency", "options": "currency", "width": width}

	return [
		{"fieldname": "project", "label": _("Proyecto"), "fieldtype": "Link", "options": "Project", "width": 90},
		{"fieldname": "nombre", "label": _("Nombre / Categoría"), "fieldtype": "Data", "width": 240},
		{"fieldname": "customer", "label": _("Cliente"), "fieldtype": "Link", "options": "Customer", "width": 90},
		{"fieldname": "estado", "label": _("Estado"), "fieldtype": "Data", "width": 80},
		{"fieldname": "presupuesto", "label": _("Presupuesto"), "fieldtype": "Link", "options": "Presupuesto de Proyecto", "width": 110},
		moneda("presupuesto_venta", _("Venta Presupuestada")),
		moneda("presupuesto_costo", _("Costo Presupuestado")),
		moneda("comprometido", _("Comprometido (OC)")),
		moneda("incurrido", _("Costo Incurrido")),
		moneda("disponible", _("Costo Disponible")),
		{"fieldname": "porcentaje_avance", "label": _("% Avance"), "fieldtype": "Percent", "width": 80},
		{"fieldname": "porcentaje_costo", "label": _("% Costo"), "fieldtype": "Percent", "width": 80},
		moneda("ingreso_devengado", _("Ingreso Devengado")),
		moneda("reconocido", _("Por Percibir Reconocido")),
		moneda("reconocido_contabilizado", _("Por Percibir Contabilizado")),
		moneda("facturado", _("Facturado")),
		moneda("cobrado", _("Cobrado")),
		moneda("utilidad_estimada", _("Utilidad Estimada")),
		moneda("utilidad_a_la_fecha", _("Utilidad a la Fecha")),
		moneda("utilidad_proyectada", _("Utilidad Proyectada")),
		{"fieldname": "currency", "label": _("Moneda"), "fieldtype": "Link", "options": "Currency", "hidden": 1},
	]


def get_chart(proyectos, currency):
	filas = sorted((d for d in proyectos if d.get("presupuesto")), key=lambda d: -flt(d.get("presupuesto_costo")))[:15]
	if not filas:
		return None
	return {
		"data": {
			"labels": [d["project"] for d in filas],
			"datasets": [
				{"name": _("Costo Presupuestado"), "values": [flt(d["presupuesto_costo"]) for d in filas]},
				{"name": _("Costo Incurrido"), "values": [flt(d["incurrido"]) for d in filas]},
				{"name": _("Comprometido"), "values": [flt(d["comprometido"]) for d in filas]},
			],
		},
		"type": "bar",
		"fieldtype": "Currency",
		"options": currency,
	}
