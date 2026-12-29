# Changelog

## 2.1.1 - 2026-12-29

- Alinea la retención operacional: NetCDF e imágenes 12 h, temporales 6 h y logs 15 días.
- Preserva los alias `*_latest` durante la limpieza de imágenes.
- Valida los parámetros de retención al cargar la configuración.
- Habilita el respaldo NOAA en orden GOES-19, GOES-16 y GOES-18.
- Evita reportar como exitosa una descarga omitida por bloqueo ocupado.
- Alinea el timer del repositorio con la frecuencia operacional de cinco minutos.
- Evita que un fallo de limpieza posterior marque como fallido un ciclo de procesamiento correcto.
- Añade compresión WebP configurable para Dropbox (calidad predeterminada 85), con modo sin pérdida reversible; los PNG locales no se modifican.
- Amplía las etiquetas INI con colores independientes para texto y marcador, contorno negro, formas configurables y desplazamientos.
- Documenta las recetas RGB disponibles y distingue las familias registradas de las que siguen pendientes de integración científica.
- Añade pruebas de regresión para compresión WebP, reversión sin pérdida y estilos de etiquetas INI.
- Valida el formato de imagen y los parámetros WebP durante la carga de configuración, antes de iniciar la publicación.
- Refuerza la lectura de Google Sheets: compatibilidad entre `SOLICITUDES` y `PRODUCTOS_CONFIGURADOS`, diagnóstico de pestañas y validación de encabezados.
- Añade prevalidación de la configuración operativa antes de procesar solicitudes; `doctor` comprueba la conexión y las referencias reales de Google Sheets.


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
