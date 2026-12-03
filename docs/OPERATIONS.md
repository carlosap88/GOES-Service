# Operación

Use `doctor`, `status`, `run --dry-run` y luego timers. Los logs se guardan en `logs/goes-service.log`. SQLite está en `runtime/`.

## Continuidad de GOES en DIRMA

Ejecute `goes-service --config config/settings.yaml run` mediante el temporizador
systemd. El ciclo completo consulta NOAA, registra los escaneos locales completos,
reanuda los interrumpidos y procesa los productos pendientes. Tras un corte, la
búsqueda NOAA revisa por defecto las 3 horas anteriores, con un máximo de 24
escaneos en la configuración operativa. Los escaneos completos que sigan en disco
se pueden procesar incluso si NOAA o la red fallan durante ese ciclo. Las
credenciales y la conexión a Google Sheets son necesarias para obtener las
solicitudes vigentes.

`workflow.max_attempts` limita los fallos por escaneo y producto. Los productos
completados y los omitidos de forma terminal se conservan en SQLite. El
subcomando `recover` devuelve a READY los escaneos que quedaron en PROCESSING.
El ciclo regular hace esta recuperación bajo el mismo bloqueo que protege la
ejecución.

## Publicación y monitoreo

Con `publishers.filesystem.enabled` activo, los PNG se copian a
`publishers.filesystem.destination` conservando su estructura de carpetas. La
copia se escribe en un archivo temporal y reemplaza el destino al terminar. Si
falla se registra el producto como fallido y puede reintentarse en otro ciclo.
Al recuperar un escaneo antiguo, el alias `latest.png` de cada serie fechada
sigue apuntando a su observación más reciente. Cada ciclo restaura las
publicaciones que falten a partir de los últimos PNG locales registrados en
SQLite. Para hacerlo sin consultar NOAA ni recalcular imágenes, ejecute
`goes-service --config config/settings.yaml publish`.

`goes-service --config config/settings.yaml health` devuelve la edad del PNG
más reciente de cada solicitud meteorológica activa, calculada desde la hora de
observación. Comprueba los archivos de salida y, si se activó el publicador, los
archivos del destino. Devuelve código 2 ante imágenes ausentes, no publicadas o
atrasadas. `monitoring.max_image_age_minutes` controla el umbral, 25 minutos por
defecto. Los ciclos también registran las advertencias `GOES_IMAGE_HEALTH` en
el log de la aplicación y en el journal cuando se ejecutan bajo systemd.

Para revisar la continuidad en servidor, consulte el temporizador, el journal y
el informe `health`. Valide la recuperación con una interrupción controlada en
un entorno de prueba. Registre los tiempos de observación, descarga y publicación
antes y después de la recuperación.
