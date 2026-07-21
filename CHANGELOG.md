# Changelog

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
