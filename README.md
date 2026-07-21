# GOES Service v2.1.0

Plataforma modular para descargar, validar, procesar, publicar y supervisar productos satelitales GOES de la DIRMA.

## Qué es esta entrega

Esta es la arquitectura **v2 real**: núcleo desacoplado, workflow persistente, catálogo de escaneos, plugins de productos, adaptadores de descarga/publicación, CLI, health checks, systemd, pruebas y fuentes científicas originales conservadas para migración verificable.

> La plataforma y el pipeline operativo están implementados. Los algoritmos científicos TrueColor y Bands se incluyen mediante adaptadores `legacy_subprocess` para conservar resultados. Antes de sustituir producción, debe ejecutarse en paralelo y validarse con datos reales, recursos Cartopy/GDAL, shapefiles, logos y credenciales del servidor DIRMA.

## Ruta de desarrollo recomendada

```text
/home/ws-modelamiento/DIRMA_Workspace/Projects/GOES_Service/dev
```

## Inicio rápido

```bash
unzip GOES_Service_v2.1.0.zip
cd GOES_Service_v2.1.0
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
cp config/settings.example.yaml config/settings.yaml
goes-service doctor --config config/settings.yaml
goes-service status --config config/settings.yaml
goes-service run --config config/settings.yaml --dry-run
pytest -q
```

## Ejecución real

1. Ajuste rutas en `config/settings.yaml`.
2. Copie assets científicos con `scripts/import_legacy_assets.sh`.
3. Verifique `goes-service doctor`.
4. Ejecute primero en modo sombra: `goes-service run --dry-run`.
5. Compare salidas con producción.
6. Active timers únicamente después de validación.

## Arquitectura

```text
CLI / systemd
      │
      ▼
Application Service
      │
      ├── Discovery + Scan Catalog
      ├── Downloader Provider
      ├── Workflow Engine
      ├── Product Registry
      ├── Processing Plugins
      ├── Publisher Adapters
      ├── Retention / Recovery
      └── Health / Metrics
```

## Productos incluidos

- `truecolor_legacy`: adaptador seguro al procesador TrueColor validado.
- `bands_legacy`: adaptador seguro al procesador Bands existente, desactivado inicialmente.
- `manifest`: producto nativo v2 para verificar el pipeline sin dependencias científicas.

## Comandos

```bash
goes-service run
goes-service discover
goes-service process
goes-service status
goes-service products
goes-service doctor
goes-service recover
goes-service clean
goes-service config-check
goes-service version
```

## Seguridad operacional

- Lock de proceso.
- Escrituras atómicas.
- Estados idempotentes.
- Reintentos controlados.
- Timeout por producto.
- Marcadores READY/PROCESSING/DONE/ERROR.
- No borra producción ni cron antiguos.
- Rollback por release versionada.

Consulte `docs/PRODUCTION_ACCEPTANCE.md` antes del cambio definitivo.


## Prueba segura v2.1

```bash
cp config/settings.production-example.yaml config/settings.local.yaml
goes-service --config config/settings.local.yaml doctor
goes-service --config config/settings.local.yaml discover
goes-service --config config/settings.local.yaml run --dry-run --skip-download
```

La salida debe contar marcadores `.ready` completos, no archivos NetCDF individuales.
