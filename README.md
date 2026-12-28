# GOES Service v2.1.1

Servicio de la DIRMA para descargar datos NOAA GOES-19, detectar escaneos ABI completos y procesar productos satelitales. Consulte [el catálogo de productos](src/goes_service/products/PRODUCT_CATALOG.md) y [el plan de desarrollo](ROADMAP.md).

## Instalación local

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

El flujo operativo genera productos para las solicitudes activas de Google Sheets. Configure una copia de `config/settings.example.yaml` dentro de `config/`, active `google_sheets` e indique el ID de su hoja y la ruta del JSON de la cuenta de servicio. Comparta la hoja con dicha cuenta. Mantenga el JSON fuera del control de versiones. El servicio utiliza las pestañas `PRODUCTOS_CONFIGURADOS`, `DOMINIOS` y `CATALOGO_PRODUCTOS` por defecto. `DETALLE_PRODUCTOS` es opcional. El comando `doctor` verifica la conexión real, las pestañas, los encabezados y la consistencia de las referencias antes de ejecutar el ciclo.

Ejecute `goes-service --config config/settings.site.yaml doctor` y luego `run --dry-run --skip-download` con la misma opción global. Para el procesamiento cartográfico, verifique las paletas CPT, la leyenda y los límites requeridos por cada producto. Cartopy y PySpectral pueden necesitar acceso a sus recursos en la primera ejecución.

## Servicio programado

En Linux con systemd, `GOES_USER=usuario bash scripts/install.sh` instala el commit actual bajo `/opt/goes-service` y crea una configuración inicial en `/etc/goes-service/settings.yaml`. La instalación requiere sudo. Los datos de una instalación nueva quedan en `/var/lib/goes-service`. La cuenta Linux debe existir. Revise la configuración y complete [la aceptación operativa](docs/PRODUCTION_ACCEPTANCE.md) antes de ejecutar `bash scripts/enable.sh`.

En Windows, el Programador de tareas puede ejecutar el `goes-service.exe` del entorno virtual. Indique como argumentos `--config config/settings.site.yaml run` y como directorio de inicio la raíz del proyecto. Use una cuenta con acceso a la configuración, a los datos y a las credenciales correspondientes.

## Comandos

`goes-service` ofrece `version`, `config-check`, `doctor`, `products`, `status`, `discover`, `process`, `run`, `clean`, `health`, `publish` y `recover`. Coloque `--config RUTA` antes del subcomando. Consulte [operación](docs/OPERATIONS.md) para recuperación, publicación y alertas de vigencia.
