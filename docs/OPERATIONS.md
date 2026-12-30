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

Con `publishers.filesystem.enabled` y `flat_latest` activos, la carpeta
`data/published` recibe un único PNG vigente por satélite, producto y dominio,
sin subcarpetas. Por ejemplo, `G19_TRUECOLOR_PERU_latest.png` y
`G19_TRUECOLOR_LIMA_latest.png` son salidas distintas. El histórico fechado
se escribe en `paths.output`; la modalidad plana no guarda otra copia de
`latest` allí ni replica el histórico en el publicador local. La copia
vigente se actualiza de forma atómica y preserva la observación más reciente
al recuperar escaneos anteriores. Los archivos que existían antes de esta
migración permanecen disponibles.

Dropbox usa el directorio de cada serie y el nombre habitual sin dominio
en el archivo, como `G19_TRUECOLOR_latest.png`. El MP4 se genera desde el
histórico de la serie en el disco de salida. Para recuperar publicaciones sin
descargar ni recalcular, ejecute
`goes-service --config config/settings.site.yaml publish-media`.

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

## Dropbox y animaciones

El ciclo principal de GOES-Service publica en Dropbox al completar cada
producto con una imagen vigente en el publicador local. Envía la imagen primero y luego renderiza y publica
el MP4 con las últimas 10 escenas de esa serie, ordenadas por hora de
observación. Dropbox conserva las rutas fijas `<satélite>_<producto>_latest.png` y `animation.mp4`
por dominio, satélite y producto, con reemplazo y sin renombrado automático.
Los PNG fechados y los NetCDF se conservan en DIRMA según su configuración.
Si falla Dropbox o FFmpeg, el producto local conserva su estado y el
siguiente ciclo recupera la sincronización sin recalcular el producto.

### Autorizar una cuenta

1. Cree una aplicación en la [consola de Dropbox](https://www.dropbox.com/developers/apps).
   Seleccione **Scoped access**, **App folder** y los permisos
   `files.content.write` y `files.metadata.read`. Guarde los permisos y copie
   el **App key**.
2. Instale FFmpeg y el extra de Dropbox en el entorno virtual del proyecto.

   ```bash
   sudo apt update && sudo apt install ffmpeg
   .venv/bin/python -m pip install -e '.[dropbox]'
   ```

3. Guarde la configuración de Dropbox en una copia local y autorice desde
   la terminal del usuario que ejecutará el servicio.

   ```bash
   cp -n config/settings.yaml config/settings.site.yaml
   .venv/bin/goes-service --config config/settings.site.yaml dropbox-authorize --app-key SU_APP_KEY
   ```

   Abra el enlace, apruebe la conexión y pegue el código en esa misma terminal.
   La configuración incluida guarda la autorización en
   `secrets/dropbox.credentials.json`. El SDK renueva el acceso durante las
   ejecuciones programadas. El archivo queda fuera de Git.

4. Establezca `publishers.dropbox.enabled: true` en `config/settings.site.yaml`.
   Mantenga habilitado `publishers.filesystem` y ejecute una primera prueba.

   ```bash
   .venv/bin/goes-service --config config/settings.site.yaml publish-media
   ```

   El publicador crea `/Dirma_Products/GOES Service` si falta. Con acceso
   **App folder**, esa ruta es relativa a la carpeta asignada, normalmente
   `Apps/<nombre de la app>/Dirma_Products/GOES Service`. Una carpeta ubicada
   en la raíz general de la cuenta está fuera de esa autorización. La opción
   histórica `/GOES-Service` se interpreta como la nueva ruta, y cualquier
   otro destino se rechaza. La migración no elimina publicaciones antiguas.

### Ejecutar y verificar en Ubuntu

Habilite Dropbox en el archivo que usa el temporizador principal y mantenga
`goes-service-cycle.timer`. Si activó un temporizador separado en una versión
anterior, desactívelo:

```bash
sudo systemctl disable --now goes-service-dropbox.timer
sudo systemctl stop goes-service-dropbox.service
```

Se puede ejecutar un primer ciclo con el comando `run` o esperar el próximo
disparo del temporizador. Consulte las publicaciones en el journal principal.

```bash
sudo journalctl -u goes-service-cycle.service -n 60 --no-pager
```

El MP4 usa 4 fotogramas por segundo y un lado máximo de 1280 px por defecto.
Hasta reunir 10 escenas se usan las disponibles, con un mínimo de dos.
`publish-media` queda disponible para recuperar publicaciones manualmente
sin consultar NOAA. Utilice la misma configuración del ciclo principal para
que ambos comandos compartan el bloqueo. El historial de versiones que
gestiona Dropbox depende de la cuenta.

### Retirar productos desactivados o eliminados de AppSheet

Para habilitar la conciliación en ciclos automáticos completos, configure
ambas opciones en el bloque existente de `publishers.dropbox` del YAML local:

```yaml
publishers:
  dropbox:
    enabled: true
    prune_inactive: true
    allow_delete_inactive: true
    folder: "/Dirma_Products/GOES Service"
```

No reemplace las demás opciones de publicación ni las credenciales. El
servicio omite las filas completamente vacías de Google Sheets y reconoce
los valores booleanos TRUE/FALSE; una fila con información pero sin estado
válido sigue bloqueando el borrado. En cada ciclo completo se retiran los
latest y MP4 gestionados que no tengan una solicitud GOES activa en su
dominio, incluso si el inventario validado contiene cero solicitudes
activas. Las animaciones de productos activos que se deshabiliten también
se retiran. Se mantienen las carpetas de dominio y ANIMACIONES, los históricos
y los archivos fuera del esquema gestionado, incluido GFS. Una lectura
incompleta de Sheets o Dropbox, la ausencia de la hoja de solicitudes
configurada, una solicitud activa no interpretable y las
ejecuciones parciales / simuladas no autorizan esta limpieza.

### Listar carpetas Dropbox

Para consultar las carpetas de la aplicación publicadora, ejecute
`goes-service --config config/settings.site.yaml dropbox-list --recursive`.
Puede indicar una carpeta con `--path "/Dirma_Products/GOES Service"`.

Para inventariar la cuenta completa, cree una aplicación separada con acceso
**Full Dropbox** y habilite solamente `files.metadata.read`. Autorice esa
aplicación con `dropbox-authorize --inventory --app-key SU_APP_KEY` y consulte
su raíz con `dropbox-list --inventory`. Agregue `--recursive` para incluir
subcarpetas. La autorización de inventario se guarda en
`secrets/dropbox-inventory.credentials.json`. El publicador sigue utilizando
su propia autorización.

## Entrada NetCDF en el disco compartido de DIRMA

En la configuración local que usa el servicio de descarga, establezca
`paths.input: /data/Input/GOES`. El proveedor NOAA añade automáticamente
`G19/ABI-L1b-RadF/B01` a `B16` y escribe los archivos allí. Use el directorio
base, porque el descubridor añade el satélite y el producto de la misma manera.
Los marcadores READY y la base SQLite continúan en las rutas configuradas.

Si el destino es un archivo compartido con otros sistemas, establezca
`retention.netcdf_enabled: false` para impedir la limpieza automática de
NetCDF por GOES-Service. Al habilitarla, el limpiador solo recorre los productos
y satélites configurados. Verifique el montaje y los permisos de la cuenta
del servicio antes de iniciar un ciclo. Para conservar los escaneos previos
del clon, puede copiar el contenido de `data/input/G19/ABI-L1b-RadF/` a
`/data/Input/GOES/G19/ABI-L1b-RadF/` sin sobrescribir los archivos existentes.

Para aplicar el límite de 24 horas a los NetCDF, use
`retention.netcdf_enabled: true` y `retention.netcdf_max_age_hours: 24`. La
configuración DIRMA ya incluye esos valores. Esta modalidad reemplaza la
retención por número de escaneos, calcula la edad con el inicio de observación
UTC del NetCDF y exige el marcador READY correspondiente al satélite y
producto. Los archivos sin marcador coincidente quedan fuera de la limpieza
para proteger datos de otros procesos que usen el mismo disco.

## Productos PNG en el disco de DIRMA

La configuración operativa organiza la salida con
`service.output_layout: dirma` y `paths.output: /data/Output/GOES`. Un producto
de banda 1 para Perú queda en `/data/Output/GOES/G19/Peru/B01/`. Las bandas
individuales usan `B01` a `B16`, la variante alternativa usa `B09_ALT` y los
RGB usan `TrueColor` o `Simple_Water_Vapor`. Las vistas rápidas en gris
se archivan como series independientes bajo `Bands_C01`, `Bands_C02` y las demás bandas.

La publicación traduce la ruta local a la estructura habitual
`<dominio>/<GOESnn>/<identificador de producto>` para no cambiar las rutas de
Dropbox. Los PNG ya generados en `data/output` permanecen allí. El publicador
puede seguir recuperando salidas previas registradas bajo ese directorio.

Los PNG meteorológicos incorporan el logo oficial de DIRMA en la esquina
inferior izquierda. El rectángulo que encierra el logo, tras recortar los
márgenes transparentes del archivo original, ocupa aproximadamente el 2 %
del área del PNG final. El logo mantiene su proporción y la barra de colores
deja libre esa esquina. Las animaciones lo incorporan conforme entran nuevos
PNG en sus secuencias.

Si una subida manual funciona y el ciclo automático no publica, ejecute
`doctor` con el mismo YAML de `ExecStart`. Las filas `dropbox:*` indican si
está activado el publicador y muestran la ruta y el número de PNG vigentes del
espejo local. El ciclo automático descarga el escaneo NOAA completo más reciente y procesa como máximo un escaneo pendiente por ciclo, empezando por el más reciente disponible localmente. Dropbox comprueba que el PNG local corresponda al archivo vigente antes de transmitirlo. El registro `Dropbox GOES` distingue publicaciones nuevas,
archivos que ya estaban sincronizados y errores. Cada ciclo recupera también
las series activas presentes en el espejo aunque no haya escaneos nuevos.


Los PNG históricos siguen el formato `G19_<PRODUCTO>_AAAAMMDDTHHMMZ.png`
con la hora de observación UTC. La imagen vigente se llama
`G19_<PRODUCTO>_latest.png`. Por ejemplo, True Color usa
`G19_TRUECOLOR_20261204T0010Z.png` y `G19_TRUECOLOR_latest.png`.
El archivo vigente se publica en Dropbox en la carpeta habitual de su serie.
Se retiran las versiones de nombre anterior solo tras verificar el reemplazo.
Las animaciones siguen llamándose `animation.mp4` y pueden usar PNG
históricos de ambos formatos, con un fotograma por minuto de observación.

## Capas de puntos por solicitud de AppSheet

Agregue una columna opcional `ARCHIVO_PUNTOS` en la pestaña `SOLICITUDES`.
En AppSheet, regenere la tabla y configure esa columna con el tipo **File**.
Adjunte el INI a la solicitud. Puede dejar el campo vacío para generar el
producto habitual.

GOES-Service admite la ruta relativa que guarda AppSheet y enlaces HTTPS de
`drive.google.com` con ID de archivo. Las rutas relativas se buscan desde la
carpeta que contiene la hoja. Si AppSheet usa otra base, indique el ID de su
carpeta en `google_sheets.labels_folder_id`. Comparta la carpeta de carga con
la misma cuenta de servicio que utiliza GOES-Service, con permiso de lectura,
y habilite Google Drive API en su proyecto de Google Cloud.

```yaml
google_sheets:
  labels_column: ARCHIVO_PUNTOS
  labels_directory: ./utils/labels
  # labels_folder_id: ID_DE_LA_CARPETA_BASE
```

Los INI se guardan como `utils/labels/<id-de-Drive>.ini`. Ajuste la ruta a un
directorio escribible por la cuenta del servicio si ejecuta GOES-Service desde
una instalación empaquetada. El servicio comprueba la integridad de la
descarga y reutiliza el archivo local si el contenido sigue siendo el mismo.

Cada sección del INI define `label`, `lon`, `lat` y, opcionalmente, tamaño,
desplazamiento en grados, color y símbolo. Se dibujan los puntos dentro del
dominio o del disco ABI visible. El nombre y la carpeta de cada salida con
capa incluyen el ID de la solicitud, por ejemplo `B01__SOL-101`. Así pueden
coexistir capas distintas para el mismo producto y dominio. Si falla un
adjunto, el servicio registra el error de esa solicitud y continúa con las demás
según la configuración de reintentos.

Al reemplazar un adjunto en AppSheet, su nueva ruta provoca un reprocesamiento aunque el escaneo local ya se haya procesado para la capa anterior. Se mantienen el nombre de la capa y las rutas de salida.
