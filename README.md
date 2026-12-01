## Tekcom Pagos

Sistema de Gestion de Gastos de Viaje y Solicitudes de Pagos

#### Presupuestos de Proyecto

Módulo *Presupuestos* (`tekcom_pagos/presupuestos`):

- **Presupuesto de Proyecto**: valor del contrato y partidas de venta y costo por *Categoría de Presupuesto*
  (Equipo, Materiales, Mano de Obra, Otros). Un presupuesto enviado por proyecto.
- **Costo incurrido**: GL de cuentas de gasto con el proyecto (sin cierres de período); las cuentas se agrupan en
  categorías desde *Categoría de Presupuesto*. Comprometido = órdenes de compra abiertas sin facturar.
- **Reconocimiento de ingreso por percibir** (costo a costo): cada mes, por compañía, un *Proceso de Reconocimiento de
  Ingresos* calcula `% avance = costo incurrido / costo presupuestado`, `por percibir = % × contrato − facturado` y
  genera un *Reconocimiento de Ingreso de Proyecto* con su asiento **en borrador**
  (Dr Proyectos en Proceso / Cr Reconocimiento de Ingreso). Cerrar el presupuesto reversa lo reconocido.
- Cuentas por compañía en *Configuraciones de Pagos y Viáticos* (sección Reconocimiento de Ingresos de Proyectos).
- Reportes: *Presupuesto vs Ejecucion de Proyectos*, *Detalle de Gastos de Proyecto*.
- Los documentos toman el proyecto de su centro de costo cuando no lo traen (`events/proyecto_desde_centro_de_costo.py`).

*Presupuesto de Gastos* se retiró: el Presupuesto de Proyecto es el único presupuesto. El patch
`migrar_presupuestos_de_gastos` convierte los presupuestos enviados en Presupuestos de Proyecto en borrador.

#### License

MIT