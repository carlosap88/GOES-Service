# Changelog

## Mejoras complementarias sobre la base 2.1.0 - 2026-12-29

- Recupera el punto de partida funcional `009b41b` y conserva las mejoras de etiquetas del commit `684e4e4`.
- Permite configurar desde INI el color del texto, color del marcador, tipo de marcador, tamaño y desplazamientos; el texto mantiene borde negro y color predeterminado gold.
- Publica en Dropbox una copia WebP con calidad configurable (predeterminada 85) y compresión con pérdida; los PNG locales originales no se modifican.
- Permite volver a WebP sin pérdida mediante `publishers.dropbox.webp_lossless: true`.
- Configura la prioridad NOAA GOES-19 → GOES-16 → GOES-18.
- Documenta por separado los productos registrados y las familias que siguen pendientes de integración científica.
- Añade pruebas de regresión para estilos INI, marcadores, compresión WebP y restauración sin pérdida.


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
