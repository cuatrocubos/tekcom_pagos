# Copyright (c) 2025, Cuatrocubos Soluciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_link_to_form


class ConfiguracionesdePagosyViaticos(Document):
	def validate(self):
		self.has_user_changed();	
		self.validate_cuentas_reconocimiento()
		self.validate_cuentas_proyectos_en_proceso()

	def validate_cuentas_reconocimiento(self):
		for row in self.predeterminados_de_pagos_y_viaticos:
			for fieldname, root_type in (("cuenta_proyectos_en_proceso", "Asset"), ("cuenta_reconocimiento_ingreso", "Income")):
				account = row.get(fieldname)
				if not account:
					continue
				datos = frappe.get_cached_value("Account", account, ["company", "root_type", "is_group", "account_type"], as_dict=True)
				if datos.company != row.company or datos.root_type != root_type or datos.is_group:
					frappe.throw(
						_("Fila {0}: la cuenta {1} debe ser una cuenta de {2} de {3} que no sea grupo.").format(
							row.idx, frappe.bold(account), _(root_type), row.company
						)
					)
				if fieldname == "cuenta_proyectos_en_proceso" and datos.account_type in ("Receivable", "Payable", "Bank", "Cash", "Stock"):
					frappe.throw(
						_("Fila {0}: la cuenta {1} no puede ser de tipo {2}: el asiento de reconocimiento no lleva tercero.").format(
							row.idx, frappe.bold(account), _(datos.account_type)
						)
					)

	def validate_cuentas_proyectos_en_proceso(self):
		"""Expense leaf → asset leaf (no party type) of the same company, one row per expense account."""
		vistas = set()
		for row in self.get("cuentas_proyectos_en_proceso") or []:
			if row.cuenta_gasto in vistas:
				frappe.throw(_("Proyectos en proceso, fila {0}: la cuenta {1} está repetida.").format(row.idx, frappe.bold(row.cuenta_gasto)))
			vistas.add(row.cuenta_gasto)
			for account, root_type in ((row.cuenta_gasto, "Expense"), (row.cuenta_proyecto_en_proceso, "Asset")):
				datos = frappe.get_cached_value("Account", account, ["company", "root_type", "is_group", "account_type"], as_dict=True)
				if datos.company != row.company or datos.root_type != root_type or datos.is_group:
					frappe.throw(
						_("Proyectos en proceso, fila {0}: la cuenta {1} debe ser una cuenta de {2} de {3} que no sea grupo.").format(
							row.idx, frappe.bold(account), _(root_type), row.company
						)
					)
				if root_type == "Asset" and datos.account_type in ("Receivable", "Payable", "Bank", "Cash", "Stock"):
					frappe.throw(
						_("Proyectos en proceso, fila {0}: la cuenta {1} no puede ser de tipo {2}.").format(
							row.idx, frappe.bold(account), _(datos.account_type)
						)
					)

		antes = self.get_doc_before_save()
		if not antes:
			return
		ahora = {(r.company, r.cuenta_gasto): r.cuenta_proyecto_en_proceso for r in self.get("cuentas_proyectos_en_proceso") or []}
		cambiadas = [
			r.cuenta_gasto
			for r in antes.get("cuentas_proyectos_en_proceso") or []
			if ahora.get((r.company, r.cuenta_gasto)) != r.cuenta_proyecto_en_proceso
		]
		if cambiadas and frappe.db.sql(
			"""select 1 from `tabJournal Entry Account` jea join `tabJournal Entry` je on je.name = jea.parent
			where je.docstatus = 1 and je.tipo_asiento_presupuesto = 'Diferimiento de Costo' and jea.account in %s limit 1""",
			(cambiadas,),
		):
			frappe.msgprint(
				_("Ya hay costo diferido desde {0}: las liberaciones usarán la cuenta de proyecto en proceso configurada ahora.").format(
					", ".join(cambiadas)
				),
				indicator="orange",
			)

	def has_user_changed(self):
		old_doc = self.get_doc_before_save()
  
		if self.is_new():
			return

		if old_doc is not None:
			# Iterate through all fields in the document
			for field in self.meta.fields:
				# Check if the field type is 'Link' and the option is 'User'
				if field.fieldtype == 'Link' and field.options == 'User':
					fieldname = field.fieldname
					# Compare the value in the current document with the old document
					if self.get(fieldname) != old_doc.get(fieldname):
						# Determine the doctype based on the fieldname suffix
						if fieldname.endswith('_pagos'):
							doctype = "Solicitud de Pago"
						elif fieldname.endswith('_viaticos'):
							doctype = ["Solicitud de Viaticos", "Liquidacion de Viaticos"]
						else:
							continue

						# Perform bulk update for the determined doctype(s)
						if isinstance(doctype, list):
							for dt in doctype:
								frappe.db.bulk_update(dt, {
									fieldname.split('_')[0]: self.get(fieldname)
								}, "name", update_modified=False)
						else:
							frappe.db.bulk_update(doctype, {
								fieldname.split('_')[0]: self.get(fieldname)
							}, "name", update_modified=False)

@frappe.whitelist()
def get_configuraciones_de_pagos(company, cost_center=None):
	configuracion_pagos_viaticos = frappe.get_doc('Configuraciones de Pagos y Viaticos')

	configuracion_predeterminada = configuracion_pagos_viaticos.predeterminados_de_pagos_y_viaticos
	configuracion_centro_costos = configuracion_pagos_viaticos.predeterminados_centro_costos

	revisor_predeterminado = None
	aprobador_predeterminado = None
	pagador_predeterminado = None
	cuenta_cobrar_empleado = None
	cuenta_anticipo_viaticos = None

	# Filter configuracion_predeterminada by company
	predeterminado = next((ele for ele in configuracion_predeterminada if ele.company == company), None)
	if predeterminado:
		revisor_predeterminado = predeterminado.revisor_predeterminado_pagos
		aprobador_predeterminado = predeterminado.aprobador_predeterminado_pagos
		pagador_predeterminado = predeterminado.pagador_predeterminado_pagos
		cuenta_cobrar_empleado = predeterminado.cuenta_cobrar_empleado
		cuenta_anticipo_viaticos = predeterminado.cuenta_anticipo_viaticos

	# Filter configuracion_centro_costos by company and cost_center
	if cost_center is not None:
		cc_predeterminado = next((ele for ele in configuracion_centro_costos if ele.company == company and ele.cost_center == cost_center), None)
		if cc_predeterminado:
			revisor_predeterminado = cc_predeterminado.revisor_predeterminado_pagos
			aprobador_predeterminado = cc_predeterminado.aprobador_predeterminado_pagos
			pagador_predeterminado = cc_predeterminado.pagador_predeterminado_pagos

	return {
		"revisor_predeterminado": revisor_predeterminado,
		"aprobador_predeterminado": aprobador_predeterminado,
		"pagador_predeterminado": pagador_predeterminado,
		"cuenta_cobrar_empleado": cuenta_cobrar_empleado,
		"cuenta_anticipo_viaticos": cuenta_anticipo_viaticos
	}

@frappe.whitelist()
def get_configuraciones_de_viaticos(company, cost_center=None):
	configuracion_pagos_viaticos = frappe.get_doc('Configuraciones de Pagos y Viaticos')

	configuracion_predeterminada = configuracion_pagos_viaticos.predeterminados_de_pagos_y_viaticos
	configuracion_centro_costos = configuracion_pagos_viaticos.predeterminados_centro_costos

	revisor_predeterminado = None
	aprobador_predeterminado = None
	pagador_predeterminado = None

	# Filter configuracion_predeterminada by company
	predeterminado = next((ele for ele in configuracion_predeterminada if ele.company == company), None)
	if predeterminado:
		revisor_predeterminado = predeterminado.revisor_predeterminado_viaticos
		aprobador_predeterminado = predeterminado.aprobador_predeterminado_viaticos
		pagador_predeterminado = predeterminado.pagador_predeterminado_viaticos

	# Filter configuracion_centro_costos by company and cost_center
	if cost_center is not None:
		cc_predeterminado = next((ele for ele in configuracion_centro_costos if ele.company == company and ele.cost_center == cost_center), None)
		if cc_predeterminado:
			revisor_predeterminado = cc_predeterminado.revisor_predeterminado_viaticos
			aprobador_predeterminado = cc_predeterminado.aprobador_predeterminado_viaticos
			pagador_predeterminado = cc_predeterminado.pagador_predeterminado_viaticos

	return {
		"revisor_predeterminado": revisor_predeterminado,
		"aprobador_predeterminado": aprobador_predeterminado,
		"pagador_predeterminado": pagador_predeterminado
	}
 
@frappe.whitelist()
def get_configuraciones_de_compras(company, cost_center=None):
	configuracion_pagos_viaticos = frappe.get_doc('Configuraciones de Pagos y Viaticos')

	configuracion_predeterminada = configuracion_pagos_viaticos.predeterminados_de_pagos_y_viaticos
	configuracion_centro_costos = configuracion_pagos_viaticos.predeterminados_centro_costos

	revisor_predeterminado = None
	aprobador_predeterminado = None

	# Filter configuracion_predeterminada by company
	predeterminado = next((ele for ele in configuracion_predeterminada if ele.company == company), None)
	if predeterminado:
		revisor_predeterminado = predeterminado.revisor_predeterminado_compras
		aprobador_predeterminado = predeterminado.aprobador_predeterminado_compras

	# Filter configuracion_centro_costos by company and cost_center
	if cost_center is not None:
		cc_predeterminado = next((ele for ele in configuracion_centro_costos if ele.company == company and ele.cost_center == cost_center), None)
		if cc_predeterminado:
			revisor_predeterminado = cc_predeterminado.revisor_predeterminado_compras
			aprobador_predeterminado = cc_predeterminado.aprobador_predeterminado_compras
  
	return {
		"revisor_predeterminado": revisor_predeterminado,
		"aprobador_predeterminado": aprobador_predeterminado,
	}
 
@frappe.whitelist()
def get_configuraciones_cuentas(company):
	configuracion_pagos_viaticos = frappe.get_doc('Configuraciones de Pagos y Viaticos')

	configuracion_predeterminada = configuracion_pagos_viaticos.contabilidad

	parte_customer = None
	parte_supplier = None

	# Filter configuracion_predeterminada by company
	predeterminado = next((ele for ele in configuracion_predeterminada if ele.company == company), None)
	if predeterminado:
		parte_customer = predeterminado.customer
		parte_supplier = predeterminado.supplier
		

	return {
		"parte_customer": parte_customer,
		"parte_supplier": parte_supplier
	}
def get_componentes_viaticos():
	"""Salary components that settle a liquidacion's balance in payroll"""
	deduccion, reembolso, deduccion_intercompania = frappe.db.get_value(
		"Configuraciones de Pagos y Viaticos",
		None,
		["componente_deduccion_viaticos", "componente_reembolso_viaticos", "componente_deduccion_viaticos_intercompania"],
	)
	if not (deduccion and reembolso):
		frappe.throw(
			_("Configure los componentes de deducción y reembolso de viáticos en {0}").format(
				get_link_to_form("Configuraciones de Pagos y Viaticos", "Configuraciones de Pagos y Viaticos")
			)
		)

	# only needed when the employee moved to another company; checked where it is used
	return frappe._dict(deduccion=deduccion, reembolso=reembolso, deduccion_intercompania=deduccion_intercompania)


def get_cuentas_reconocimiento(company, throw=True):
	"""Accounts of the monthly project income recognition for `company`."""
	row = frappe.db.get_value(
		"Predeterminados Pagos y Viaticos",
		{"parent": "Configuraciones de Pagos y Viaticos", "parentfield": "predeterminados_de_pagos_y_viaticos", "company": company},
		["cuenta_proyectos_en_proceso", "cuenta_reconocimiento_ingreso", "generar_proceso_reconocimiento_mensual"],
		as_dict=True,
	) or frappe._dict()
	if throw and not (row.cuenta_proyectos_en_proceso and row.cuenta_reconocimiento_ingreso):
		frappe.throw(
			_("Configure las cuentas de Reconocimiento de Ingresos de Proyectos de {0} en {1}").format(
				frappe.bold(company), get_link_to_form("Configuraciones de Pagos y Viaticos", "Configuraciones de Pagos y Viaticos")
			)
		)
	return frappe._dict(
		activo=row.cuenta_proyectos_en_proceso,
		ingreso=row.cuenta_reconocimiento_ingreso,
		generar_mensual=row.generar_proceso_reconocimiento_mensual,
	)
