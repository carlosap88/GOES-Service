# Changelog

## 2.1.0 — correcciones críticas de auditoría

- Validar los 60 identificadores del catálogo con NOAA GOES-19 y CIRA SLIDER: 55 PNG reales, 5 pendientes; corregir DQF_Overall/DQF_Retrieval de TPW y el esquema de bits diurnos COD/CPS de LWP. Ver [matriz de validación](docs/CATALOG_VALIDATION_2027-01-02.md).

- Integrar FLS IFR NOAA, DMW C14 NOAA, estimación diurna LWP (DCOMP) y FED con CSPP Geo v1.1; conservar encabezado, logo, cartografía y publicación DIRMA, con validación sintética y límites operativos documentados. Ver [fase 2](docs/CATALOG_EXPANSION_PHASE2.md).

- Ampliar el catálogo con 17 visualizaciones CIRA SLIDER y dos flujos NOAA Level 2 independientes (ACHA, TPW). Control de tiempos, calidad, retención y WebP sin pérdida. Ver [alcance y validación](docs/CATALOG_EXPANSION.md).

- Incorporar GOES_CLOUD_TOP_PHASE: clasificación oficial NOAA ABI-L2-ACTPF, flujo independiente L2, navegación categórica, política DQF, leyenda en español y WebP sin pérdida. Consultar [documentación ACTP](docs/CLOUD_TOP_PHASE.md).

- Remapeo ABI empaquetado con pyproj, independiente de GDAL y de rutas del repositorio.
- Protección de NoData, escala/offset, DQF y navegación por banda; filtro True Color sin propagación de NaN.
- Validación de esquemas alternativos de Sheets, estados, referencias e inventarios; limpieza Dropbox deshabilitada por defecto y limitada a archivos gestionados.
- Pruebas de regresión con NetCDF sintético, Sheets y Dropbox simulados.
- Interrupción de NOAA (130): finalizar el ciclo y propagar el código a la CLI, sin retención, procesamiento ni publicación posteriores.
- Restringir la publicación y restauración de latest a observaciones dentro de `monitoring.max_image_age_minutes`; conservar históricos sin republicarlos y normalizar rutas de ambos layouts.

- Omitir filas completamente vacías de Sheets sin descartar estados FALSE/0. Mantener el bloqueo por datos incompletos.
- Conciliar los archivos GOES en Dropbox con el inventario completo de solicitudes activas: retirar imágenes y animaciones inactivas o ausentes, incluso si no queda ninguna activa. Conservar carpetas, históricos y archivos ajenos; mantener las dos opciones explícitas de autorización del borrado.

- RGB Día/Noche DIRMA: composición por capas válidas, respaldo monocanal y magenta para NoData; rechazo de imágenes totalmente inválidas. Realce diurno logarítmico, Rayleigh adaptada a C13, nubes nocturnas altas/bajas y mezcla solar suave 80–88°. Corrección de altura de navegación en PyOrbital y nitidez espacial sin mezcla RGB.
- Inventario de Sheets: diagnóstico por hoja y fila, exclusión de referencias ambiguas y estado de inventario explícito en `health`. Diagnóstico de bloqueo concurrente sin traceback.
- Documentación científica, diferencias con GeoColor CIRA y pruebas sintéticas de calidad de imagen.

## 2.1.0 - 2026-07-21

- Descubrimiento basado en marcadores `*.ready`.
- Agrupación de los canales C01, C02, C03, C04, C05, C06, C07, C09, C13 y C15 en un único escaneo.
- Separación de `paths.input` y `paths.ready`.
- Rechazo configurable de escaneos incompletos.
- `run --skip-download` agregado a la CLI.
- `dry-run` ahora es realmente no destructivo: no modifica SQLite, marcadores ni archivos.
- Manifiesto por escaneo completo con hashes de cada NetCDF.
- Variables de entorno legacy con marcador, scan ID y lista JSON de archivos.
- Pruebas de descubrimiento, integridad, idempotencia y dry-run.
