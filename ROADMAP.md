# Plan de desarrollo

| Hito | Alcance previsto | Estado en v2.1.0 |
| --- | --- | --- |
| 2.0.1 | Migrar True Color a procesamiento nativo | Código y pruebas unitarias disponibles. Falta la aceptación comparativa con escenas reales. |
| 2.0.2 | Motor multibanda y paletas | Implementados los canales C01–C16, C09 alternativo y vistas rápidas en gris. Falta la aceptación de la salida por canal, dominio y paleta. |
| 2.1.0 | GLM, Dust, Airmass y Ash | Dust, Airmass y Ash se generan con ABI y tienen pruebas de integración. Falta la comparación con escenas reales y la adquisición y procesamiento GLM. |
| 2.2.0 | API REST y dashboard | Pendientes. El estado actual se consulta mediante la CLI. |
| 2.3.0 | Métricas Prometheus/Grafana | Pendientes. Hay logs y estados de ejecución en SQLite. |

También están implementados el RGB Simple Water Vapor y el manifiesto técnico. Consulte [el catálogo](src/goes_service/products/PRODUCT_CATALOG.md) para el inventario de familias y [los criterios de producción](docs/PRODUCTION_ACCEPTANCE.md) para la validación pendiente.
