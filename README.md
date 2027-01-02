# GOES Service v2.1.0

Servicio de la DIRMA para descargar datos NOAA GOES-19, detectar escaneos ABI completos y procesar productos satelitales. Consulte [el catálogo de productos](src/goes_service/products/PRODUCT_CATALOG.md) y [el plan de desarrollo](ROADMAP.md).

## Instalación local

Consulte el [manual Linux y formato de Google Sheets](docs/LINUX_AND_SHEETS.md) y la [matriz de validación del catálogo](docs/CATALOG_VALIDATION_2027-01-02.md).

Use Python de 64 bits y Git. La matriz de instalación cubre Python 3.11 y 3.12. Ejecute los comandos desde la raíz del repositorio. Los instaladores crean `.venv` y preparan las dependencias NOAA, científicas y de pruebas.

### Linux

En Debian o Ubuntu, instale previamente el paquete `python3-venv` que corresponda a su Python.

```bash
bash scripts/bootstrap.sh
.venv/bin/goes-service --config config/settings.example.yaml doctor
.venv/bin/goes-service --config config/settings.example.yaml run --dry-run --skip-download
.venv/bin/python -m pytest -q
```

### Windows

Instale Python con el lanzador `py`. Si su instalación expone `python.exe` directamente, ejecute el script con `-Python python`.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\bootstrap.ps1
.\.venv\Scripts\goes-service.exe --config config/settings.example.yaml doctor
.\.venv\Scripts\goes-service.exe --config config/settings.example.yaml run --dry-run --skip-download
.\.venv\Scripts\python.exe -m pytest -q
```

La configuración de ejemplo usa rutas locales, NOAA como proveedor y el manifiesto como solicitud local. El comando de simulación omite la descarga. Al ejecutar `run` se consultará NOAA y podrán descargarse escaneos completos.

## Procesamiento científico

El flujo operativo genera productos para las solicitudes activas de Google Sheets. Configure una copia de `config/settings.example.yaml` dentro de `config/`, active `google_sheets` e indique el ID de su hoja y la ruta del JSON de la cuenta de servicio. Comparta la hoja con dicha cuenta. Mantenga el JSON fuera del control de versiones. El servicio utiliza `PRODUCTOS_CONFIGURADOS`, `DETALLE_PRODUCTOS`, `DOMINIOS` y `CATALOGO_PRODUCTOS`, con compatibilidad para `SOLICITUDES`. La limpieza remota requiere leer la hoja de solicitudes indicada en la configuración; si falta y se usa la alternativa, el procesamiento puede continuar sin borrar archivos en Dropbox.

Ejecute `goes-service --config config/settings.site.yaml doctor` y luego `run --dry-run --skip-download` con la misma opción global. Para el procesamiento cartográfico, verifique las paletas CPT, la leyenda y los límites requeridos por cada producto. Cartopy y PySpectral pueden necesitar acceso a sus recursos en la primera ejecución.

### RGB Día/Noche DIRMA

El compuesto local utiliza visible y Rayleigh adaptada a la temperatura de nube
durante el día, y capas térmicas C13/C07 sobre un fondo nocturno de NASA. Se conserva
la transición solar 80–88° y se usan mediciones monocanal como respaldo en lugar de
manchas negras artificiales; el magenta indica ausencia de datos. Véase
[el método científico y la bibliografía NOAA/CIRA/NASA](docs/GEOCOLOR_DIRMA.md).
No equivale exactamente al producto oficial `GOES_GEOCOLOR_CIRA`.

### Protección del procesamiento y Dropbox

- El remapeo ABI usa NetCDF4 y PROJ (pyproj), incluidos en `[science]`; no requiere GDAL ni `osgeo`. Cada banda usa sus propios ejes de navegación, con vecino más cercano, decodificación del empaquetado una sola vez y NoData conservado como NaN. Cuando existe DQF, solo se admiten píxeles con calidad 0.
- La limpieza automática de archivos inactivos en Dropbox queda **deshabilitada** por defecto, incluso para instalaciones anteriores con `prune_inactive: true`. Solo se permite si también se configura expresamente `publishers.dropbox.allow_delete_inactive: true`. Antes de habilitar ambas opciones, revise el inventario y la hoja de solicitudes. Se omiten filas completamente vacías al consultar las hojas; las filas con datos pero sin estado válido bloquean la limpieza. El log identifica la hoja y la fila de las inconsistencias; `health` marca un inventario externo inválido como no saludable. Solo se retiran imágenes latest y MP4 gestionados que no correspondan a una solicitud activa, dentro de `/Dirma_Products/GOES Service`; se conservan carpetas, históricos y archivos ajenos. Un inventario incompleto o inválido bloquea el borrado, pero un inventario válido sin productos activos permite retirar el último producto. La ausencia de coincidencias remotas no impide retirar productos obsoletos. La publicación de productos activos requiere una observación vigente.
- La cancelación de una descarga NOAA (130) finaliza el ciclo sin más procesamiento ni publicación. Los productos activos solo se publican como vigentes si su hora de observación UTC está dentro de `monitoring.max_image_age_minutes` (25 por defecto); los archivos históricos se conservan, pero no se reenvían como latest. Las rutas de ambos layouts se normalizan a dominio/satélite/producto.
- Valide en una instalación separada antes de actualizar producción; compare productos con datos ABI reales y ejecute `doctor` y `pytest`.

## Servicio programado

En Linux con systemd, `GOES_USER=usuario bash scripts/install.sh` instala el commit actual bajo `/opt/goes-service` y crea una configuración inicial en `/etc/goes-service/settings.yaml`. La instalación requiere sudo. Los datos de una instalación nueva quedan en `/var/lib/goes-service`. La cuenta Linux debe existir. Revise la configuración y complete [la aceptación operativa](docs/PRODUCTION_ACCEPTANCE.md) antes de ejecutar `bash scripts/enable.sh`.

En Windows, el Programador de tareas puede ejecutar el `goes-service.exe` del entorno virtual. Indique como argumentos `--config config/settings.site.yaml run` y como directorio de inicio la raíz del proyecto. Use una cuenta con acceso a la configuración, a los datos y a las credenciales correspondientes.

## Comandos

`goes-service` ofrece `version`, `config-check`, `doctor`, `products`, `status`, `discover`, `process`, `run`, `clean`, `health`, `publish` y `recover`. Coloque `--config RUTA` antes del subcomando. Consulte [operación](docs/OPERATIONS.md) para recuperación, publicación y alertas de vigencia.

## Fase del tope nuboso NOAA (ACTP)

El producto `GOES_CLOUD_TOP_PHASE` utiliza directamente `ABI-L2-ACTPF` de GOES-19, con procesamiento independiente de las bandas ABI L1b, leyenda categórica, política DQF y WebP sin pérdida. Se activa desde AppSheet. Consulte [la guía de implementación científica y operativa](docs/CLOUD_TOP_PHASE.md).

- [Integración FLS, DMW, LWP y FED (fase 2)](docs/CATALOG_EXPANSION_PHASE2.md).
