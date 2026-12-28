# Changelog

## 2.1.1 - 2026-12-28

- Prevalidación de la instantánea de Google Sheets antes de preparar ejecuciones GOES.
- El ciclo se detiene cuando la configuración leída contiene referencias o estructura inválidas.
- `doctor` comprueba conexión, pestañas, encabezados y consistencia de solicitudes mediante la lectura real de Google Sheets.
- Se mantiene `PRODUCTOS_CONFIGURADOS` como hoja principal y `DETALLE_PRODUCTOS` como opcional.
- Pruebas unitarias para la validez de la instantánea y el bloqueo de ejecuciones.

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
