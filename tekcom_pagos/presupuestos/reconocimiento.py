"""Recognition of project income to be perceived, by progress entered per category.

Mensual (draft filled in by the project, submitted by accounting):
    devengado   = Σ venta de la categoría × % avance de la categoría
    objetivo    = max(0, devengado − facturado a la fecha)
    monto       = max(0, objetivo − reconocido anterior)        never negative: decreases are the accountant's call
    Draft JE: Dr ingreso por percibir / Cr reconocimiento de ingreso (two rows, project and cost center).

Reversión (accounting, when it decides; usually after a Sales Invoice):
    monto       = −ingreso a reversar      (default: reconocido anterior − objetivo, if positive)
    liberación  = deferred Purchase Invoice cost per expense account going back to the expense
                  (default: diferido × min(1, facturado / contrato) − liberado, up to the balance)
    Draft JEs: Dr reconocimiento / Cr ingreso por percibir, and Dr gasto / Cr proyecto en proceso.

Cierre: a Reversión of everything still recognized and deferred; then the budget is Cerrado.

"Reconocido anterior" is the sum of the submitted Reconocimientos of the project (Reversiones are negative).
"""

import frappe
from frappe import _
from frappe.utils import flt, get_last_day, getdate

from tekcom_pagos.presupuestos.costeo import get_costo_por_categoria, get_facturado, get_reconocido
from tekcom_pagos.presupuestos.diferimiento import (
	TIPO_RECONOCIMIENTO,
	get_costo_diferido,
	get_mapa_proyectos_en_proceso,
	get_saldo_contable,
)
from tekcom_pagos.tekcom_pagos.doctype.configuraciones_de_pagos_y_viaticos.configuraciones_de_pagos_y_viaticos import (
	get_cuentas_reconocimiento,
)
from tekcom_pagos.viaticos.doctype.liquidacion_de_viaticos.liquidacion_de_viaticos import get_fecha_contabilizacion

DOCTYPE = "Reconocimiento de Ingreso de Proyecto"


def get_periodo(fecha):
	fecha = getdate(fecha)
	return f"{fecha.year:04d}-{fecha.month:02d}"


def get_fin_de_periodo(fecha):
	return get_last_day(getdate(fecha))


def get_posting_date(fecha, company):
	return get_fecha_contabilizacion(getdate(fecha), [company], "Journal Entry")


def get_cuentas(company):
	return get_cuentas_reconocimiento(company)


def get_ultimo_avance(project, hasta=None, excluir=None):
	"""Last submitted Mensual of the project: {name, fecha_periodo, porcentaje_avance, ingreso_devengado,
	categorias: {categoria: %}, ventas: {categoria: sale price used then}}."""
	filters = {"project": project, "docstatus": 1, "tipo": "Mensual"}
	if hasta:
		filters["fecha_periodo"] = ["<=", getdate(hasta)]
	if excluir:
		filters["name"] = ["!=", excluir]
	ultimo = frappe.get_all(
		DOCTYPE, filters=filters, fields=["name", "fecha_periodo", "porcentaje_avance", "ingreso_devengado"],
		order_by="fecha_periodo desc, creation desc", limit=1,
	)
	if not ultimo:
		return frappe._dict(categorias={}, ventas={}, porcentaje_avance=0.0, ingreso_devengado=0.0)
	ultimo = ultimo[0]
	filas = frappe.get_all(
		"Avance de Categoria de Reconocimiento",
		filters={"parent": ultimo.name, "parenttype": DOCTYPE},
		fields=["categoria", "porcentaje_avance", "venta"],
	)
	ultimo.categorias = {f.categoria: flt(f.porcentaje_avance) for f in filas}
	ultimo.ventas = {f.categoria: flt(f.venta) for f in filas}
	return ultimo


def calcular_reconocimiento(presupuesto, fecha_periodo, tipo="Mensual", avance=None, monto_a_reversar=None,
		liberacion=None, excluir=None):
	"""Numbers of a Reconocimiento of `presupuesto` (Presupuesto de Proyecto doc) at `fecha_periodo`.

	avance: {categoria: %} entered for a Mensual (missing categories keep the previous %).
	monto_a_reversar: income to reverse in a Reversión (None = suggested amount).
	liberacion: {cuenta de gasto: monto} to release in a Reversión (None = suggested amounts)."""
	project = presupuesto.project
	company = presupuesto.company
	fecha_periodo = getdate(fecha_periodo)
	advertencias = []

	anterior_avance = get_ultimo_avance(project, excluir=excluir)
	costos = get_costo_por_categoria([project], company, hasta=fecha_periodo, desde=presupuesto.fecha_inicio_costos).get(project, {})

	filas = []
	for partida in presupuesto.partidas:
		pct_anterior = flt(anterior_avance.categorias.get(partida.categoria))
		pct = pct_anterior
		if tipo == "Mensual" and avance is not None and partida.categoria in avance:
			pct = flt(avance[partida.categoria])
		incurrido_cat = flt(costos.get(partida.categoria))
		filas.append(frappe._dict(
			categoria=partida.categoria,
			venta=flt(partida.venta),
			costo=flt(partida.costo),
			costo_incurrido=incurrido_cat,
			porcentaje_costo=flt(incurrido_cat / flt(partida.costo) * 100, 2) if flt(partida.costo) else 0,
			porcentaje_anterior=pct_anterior,
			porcentaje_avance=pct,
			ingreso_devengado=flt(flt(partida.venta) * pct / 100, 2),
		))

	venta = sum(f.venta for f in filas)
	costo = flt(presupuesto.total_costo)
	incurrido = flt(sum(costos.values()), 2)
	contrato = flt(presupuesto.valor_contrato)
	devengado = flt(sum(f.ingreso_devengado for f in filas), 2)
	# progress already recognized, revalued at today's sale prices, minus what it was worth then: the catch-up
	# from budget adjustments (sale price changes, categories added or removed) that this month recognizes
	ajuste_presupuesto = 0.0
	if tipo == "Mensual" and anterior_avance.get("name"):
		revaluado = sum(flt(f.venta * f.porcentaje_anterior / 100, 2) for f in filas)
		ajuste_presupuesto = flt(revaluado - flt(anterior_avance.ingreso_devengado), 2)
	facturado = flt(get_facturado([project], company, hasta=fecha_periodo).get(project), 2)
	anterior = flt(get_reconocido([project], excluir=excluir).get(project), 2)
	objetivo = max(0.0, flt(devengado - facturado, 2))
	sugerida = max(0.0, flt(anterior - objetivo, 2))
	if facturado >= contrato > 0:
		sugerida = anterior

	if tipo == "Mensual":
		monto = max(0.0, flt(objetivo - anterior, 2))
		if ajuste_presupuesto:
			advertencias.append(
				_("El devengado incluye {0} por ajuste del presupuesto: el avance anterior revaluado con los precios de venta actuales.").format(
					_moneda(ajuste_presupuesto)
				)
			)
		if sugerida > 0:
			advertencias.append(
				_("Lo reconocido ({0}) excede lo devengado no facturado ({1}): contabilidad puede registrar una Reversión de {2}.").format(
					_moneda(anterior), _moneda(objetivo), _moneda(sugerida)
				)
			)
		if filas and all(f.porcentaje_avance == f.porcentaje_anterior for f in filas):
			advertencias.append(_("El avance no cambió respecto al período anterior."))
		if any(f.porcentaje_avance < f.porcentaje_anterior for f in filas):
			advertencias.append(_("Hay categorías con avance menor al del período anterior."))
	elif tipo == "Reversión":
		reversar = sugerida if monto_a_reversar is None else flt(monto_a_reversar, 2)
		monto = -reversar
	else:  # Cierre
		monto = -anterior

	liberar = []
	if tipo != "Mensual":
		liberar = _calcular_liberacion(project, company, tipo, contrato, facturado, liberacion, advertencias)

	if venta <= 0:
		advertencias.append(_("El presupuesto no tiene precio de venta por categoría: no se reconoce ingreso."))
	if costo and incurrido > costo:
		advertencias.append(_("El costo incurrido ({0}) excede el presupuestado ({1}).").format(_moneda(incurrido), _moneda(costo)))
	if tipo == "Mensual" and facturado >= contrato > 0:
		advertencias.append(_("El contrato ya está facturado: considere cerrar el presupuesto."))
	if not presupuesto.cost_center:
		advertencias.append(_("El proyecto no tiene centro de costo."))

	posting_date = get_posting_date(fecha_periodo, company)
	if posting_date != fecha_periodo:
		advertencias.append(_("Período cerrado: se contabiliza el {0}.").format(frappe.format(posting_date, "Date")))

	return frappe._dict(
		project=project,
		presupuesto=presupuesto.name,
		company=company,
		fecha_periodo=fecha_periodo,
		periodo=get_periodo(fecha_periodo),
		posting_date=posting_date,
		cost_center=presupuesto.cost_center,
		valor_contrato=contrato,
		costo_presupuestado=costo,
		costo_incurrido_acumulado=incurrido,
		porcentaje_costo=flt(incurrido / costo * 100, 2) if costo else 0,
		porcentaje_avance=flt(devengado / venta * 100, 2) if venta else 0,
		ingreso_devengado=devengado,
		ajuste_por_presupuesto=ajuste_presupuesto,
		facturado_a_la_fecha=facturado,
		ingreso_reconocido_acumulado_anterior=anterior,
		ingreso_reconocido_acumulado=flt(anterior + monto, 2),
		reversion_sugerida=sugerida,
		monto_a_reversar=-monto if tipo != "Mensual" else 0,
		monto_del_mes=flt(monto, 2),
		avance=filas,
		liberacion=liberar,
		total_liberacion=flt(sum(f.monto for f in liberar), 2),
		advertencias=advertencias,
	)


def _calcular_liberacion(project, company, tipo, contrato, facturado, liberacion, advertencias):
	diferidos = get_costo_diferido(project, company)
	factor = min(1.0, facturado / contrato) if contrato > 0 else 1.0
	filas = []
	for cuenta, d in sorted(diferidos.items()):
		if d.saldo <= 0 and not (liberacion and liberacion.get(cuenta)):
			continue
		if not d.cuenta_proyecto_en_proceso:
			advertencias.append(
				_("La cuenta {0} tiene costo diferido pero ya no tiene cuenta de proyecto en proceso configurada.").format(cuenta)
			)
			continue
		if tipo == "Cierre":
			monto = d.saldo
		elif liberacion is not None and cuenta in liberacion:
			monto = flt(liberacion[cuenta], 2)
		else:
			monto = max(0.0, min(d.saldo, flt(d.diferido * factor - d.liberado, 2)))
		filas.append(frappe._dict(
			cuenta_gasto=cuenta,
			cuenta_proyecto_en_proceso=d.cuenta_proyecto_en_proceso,
			diferido=flt(d.diferido, 2),
			liberado_anterior=flt(d.liberado, 2),
			saldo=d.saldo,
			monto=monto,
		))
	return filas


def verificar_saldos_de_cierre(reconocimiento):
	"""After the Cierre entries, the project's por percibir and proyecto en proceso balances must be zero.
	Returns warnings (entries posted by hand can leave a balance the Cierre does not know about)."""
	cuentas = get_cuentas_reconocimiento(reconocimiento.company, throw=False)
	advertencias = []
	por_percibir = get_saldo_contable(reconocimiento.project, reconocimiento.company, [cuentas.activo])
	if por_percibir:
		advertencias.append(
			_("Después del cierre, {0} queda con saldo {1} para el proyecto.").format(cuentas.activo, _moneda(por_percibir))
		)
	wip = list(set(get_mapa_proyectos_en_proceso(reconocimiento.company).values()))
	en_proceso = get_saldo_contable(reconocimiento.project, reconocimiento.company, wip)
	if en_proceso:
		advertencias.append(
			_("Después del cierre, las cuentas de proyectos en proceso quedan con saldo {0} para el proyecto.").format(_moneda(en_proceso))
		)
	return advertencias


def _moneda(valor):
	return frappe.format(valor, "Currency")


def crear_journal_entry(reconocimiento):
	"""Draft income Journal Entry of a submitted Reconocimiento. Never submitted here."""
	monto = flt(reconocimiento.monto_del_mes, 2)
	if not monto:
		return None

	if reconocimiento.tipo == "Cierre":
		titulo = _("Cierre de reconocimiento de ingreso {0}").format(reconocimiento.project)
	elif reconocimiento.tipo == "Reversión":
		titulo = _("Reversión de reconocimiento de ingreso {0}").format(reconocimiento.project)
	else:
		titulo = _("Reconocimiento de ingreso {0} {1}").format(reconocimiento.project, reconocimiento.periodo)

	detalle = _("Avance {0}% | devengado {1} | contrato {2} | facturado {3}").format(
		flt(reconocimiento.porcentaje_avance, 2),
		_moneda(reconocimiento.ingreso_devengado),
		_moneda(reconocimiento.valor_contrato),
		_moneda(reconocimiento.facturado_a_la_fecha),
	)
	if flt(reconocimiento.get("ajuste_por_presupuesto")):
		detalle += _(" | incluye ajuste de presupuesto {0}").format(_moneda(reconocimiento.ajuste_por_presupuesto))

	je = frappe.new_doc("Journal Entry")
	je.voucher_type = "Journal Entry"
	je.company = reconocimiento.company
	je.posting_date = reconocimiento.posting_date
	je.title = titulo
	je.user_remark = f"{titulo}\n{reconocimiento.name}\n{detalle}"
	je.reconocimiento_de_ingreso_de_proyecto = reconocimiento.name
	je.presupuesto_de_proyecto = reconocimiento.presupuesto
	je.tipo_asiento_presupuesto = TIPO_RECONOCIMIENTO

	activo, ingreso = ("debit_in_account_currency", "credit_in_account_currency")
	if monto < 0:
		activo, ingreso = ingreso, activo
	comun = {"project": reconocimiento.project, "cost_center": reconocimiento.cost_center, "user_remark": detalle}
	je.append("accounts", dict(comun, account=reconocimiento.cuenta_activo, **{activo: abs(monto)}))
	je.append("accounts", dict(comun, account=reconocimiento.cuenta_ingreso, **{ingreso: abs(monto)}))

	je.flags.ignore_permissions = True
	je.insert()
	return je


def nuevo_reconocimiento(presupuesto, fecha_periodo, tipo="Mensual", proceso=None):
	doc = frappe.new_doc(DOCTYPE)
	doc.presupuesto = presupuesto.name
	doc.project = presupuesto.project
	doc.company = presupuesto.company
	doc.tipo = tipo
	doc.fecha_periodo = fecha_periodo
	doc.proceso = proceso
	return doc


def crear_reconocimiento(presupuesto, fecha_periodo, tipo="Mensual", proceso=None, submit=True):
	doc = nuevo_reconocimiento(presupuesto, fecha_periodo, tipo, proceso)
	doc.flags.ignore_permissions = True
	doc.insert()
	if submit:
		doc.submit()
	return doc


def get_borrador_mensual(project, periodo):
	return frappe.db.get_value(DOCTYPE, {"project": project, "periodo": periodo, "tipo": "Mensual", "docstatus": 0}, "name")


def get_o_crear_borrador_mensual(presupuesto, fecha_periodo, proceso=None):
	"""Draft Mensual of the period, created (pre-filled with the previous progress) when missing."""
	fecha_periodo = get_fin_de_periodo(fecha_periodo)
	nombre = get_borrador_mensual(presupuesto.project, get_periodo(fecha_periodo))
	if nombre:
		return frappe.get_doc(DOCTYPE, nombre)
	doc = nuevo_reconocimiento(presupuesto, fecha_periodo, "Mensual", proceso)
	doc.flags.ignore_permissions = True
	doc.insert()
	return doc
