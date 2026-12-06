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
| RGB temáticos | 15 compuestos registrados, incluidos Dust, Airmass y Ash. Pendiente una comparación de escenas reales por producto. |
| GLM | Adquisición y procesamiento pendientes. |

El catálogo incluye 57 directorios de reserva: 15 de imágenes multiespectrales, 19 de RGB, 8 de nubes CLAVR-x, 11 de microondas, 2 de GLM y 2 de nivel 2. Consulte [el plan de desarrollo](../ROADMAP.md) para la API, el dashboard y las métricas.

## Pendientes operativos

- Ejecutar la matriz de instalación en ambos sistemas y probar la programación con systemd y el Programador de tareas en los equipos destino.
- Ejecutar al menos 100 escaneos NOAA sin corrupción, comparar True Color con la referencia, verificar 72 horas sin doble ejecución y ensayar caída y rollback.
- Validar en DIRMA la recuperación de escaneos y la publicación tras una interrupción controlada.
- Aplicar y verificar los timeouts por producto y la retención de entradas y salidas. El comando `clean` actual limpia temporales y logs.

## Revisión de continuidad operativa

Se implementó la recuperación de PROCESSING, la selección de escaneos locales
completos, el control de reintentos por producto y la conexión del publicador
filesystem. Se añadieron alertas de vigencia basadas en la hora de observación,
verificación del destino de publicación y protección de `latest.png` frente al
reprocesamiento de escenas anteriores. Consulte [operación](OPERATIONS.md).

La recuperación NOAA está acotada a la ventana configurada. La aceptación aún
requiere una prueba en DIRMA con datos y credenciales reales, una interrupción
controlada y verificación de las salidas publicadas. El adaptador actual genera
alertas locales en logs y permite consultar `health` con un monitor externo.

### Auditoría del flujo de actualización

| Etapa | Corrección o verificación |
| --- | --- |
| NOAA y marcadores | El ciclo en vivo solicita el escaneo completo más reciente. Un marcador DONE solo permite omitir la descarga si los NetCDF siguen completos. La retención reconoce los marcadores con prefijo de satélite y los históricos. |
| Descubrimiento | Los archivos se indexan una vez por satélite. Los marcadores ilegibles y NetCDF vacíos se omiten. Si falta la fecha del marcador, se recupera del identificador ABI. |
| Configuración | Una referencia inválida o un producto sin implementación se registra y se omite de forma individual. `doctor` verifica la compatibilidad de canales y producto entre NOAA y el descubrimiento. |
| Procesamiento | Los escaneos recientes se priorizan. Si los datos siguen disponibles, las salidas faltantes o vacías se vuelven a generar. |
| Publicación | Se verifica la copia vigente antes de subir a Dropbox. Las pruebas cubren la recuperación y el rechazo del espejo desactualizado con un cliente simulado. |

Validación pendiente en el equipo DIRMA: ejecutar `doctor` con el YAML de `ExecStart`, verificar en el journal la hora de observación completa y comparar esa hora con la impresa en los PNG vigentes y publicados. La auditoría local no ejecutó el temporizador de DIRMA ni utilizó sus credenciales.
