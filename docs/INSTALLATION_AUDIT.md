# Auditoría de instalación y productos

## Cobertura

Se revisaron los iniciadores, dependencias, configuración, bloqueo, automatización, catálogo, orquestación y criterios de aceptación. En Linux se probaron la instalación de dependencias, la CLI, el diagnóstico, un ciclo sin descarga y la suite del repositorio. La instalación en un host Windows se verifica con la matriz de CI, cuando GitHub Actions esté habilitado. La aceptación de producción requiere escenas reales, recursos cartográficos, solicitudes y credenciales de DIRMA.

## Productos

| Producto | Estado |
| --- | --- |
| Manifiesto | Disponible en el perfil local y cubierto por las pruebas de integración del flujo. |
| True Color | Plugin nativo y pruebas. Pendiente comparar imágenes reales diurnas, transiciones de iluminación, tratamiento Rayleigh, dominio y resolución. |
| C01–C16 | Motor y catálogo por canal. Pendiente comprobar salidas, unidades y paletas con escenas reales. |
| C09 alternativo | Producto especializado y CPT. Pendiente verificar escala en K, barra de color y salida de producción. |
| Simple Water Vapor | RGB nativo C13/C08/C10, leyenda y pruebas de producto. Pendiente cotejo científico real. |
| Bands | Vistas rápidas en grises a partir de los canales disponibles. Pendiente revisar utilidad operativa frente a las bandas individuales. |
| GLM, Dust, Airmass y Ash | Hito 2.1.0 pendiente. Requiere fuentes, algoritmos, registro, configuración y pruebas para los nuevos productos. |

El catálogo incluye 57 directorios de reserva: 15 de imágenes multiespectrales, 19 de RGB, 8 de nubes CLAVR-x, 11 de microondas, 2 de GLM y 2 de nivel 2. Consulte [el plan de desarrollo](../ROADMAP.md) para la API, el dashboard y las métricas.

## Pendientes operativos

- Ejecutar la matriz de instalación en ambos sistemas y probar la programación con systemd y el Programador de tareas en los equipos destino.
- Ejecutar al menos 100 escaneos NOAA sin corrupción, comparar True Color con la referencia, verificar 72 horas sin doble ejecución y ensayar caída y rollback.
- Completar recuperación de escaneos y revalidar estados y reintentos tras interrupción. `recover` es informativo.
- Conectar la publicación al ciclo o definir explícitamente el consumidor de archivos de salida. El adaptador existe, pero el orquestador no lo invoca.
- Aplicar y verificar los timeouts por producto y la retención de entradas y salidas. El comando `clean` actual limpia temporales y logs.
