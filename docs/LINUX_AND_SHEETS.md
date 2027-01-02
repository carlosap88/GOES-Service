# Instalación Linux y configuración de Google Sheets

## Requisitos
Python 64 bits >=3.11 (matriz documentada 3.11/3.12; otras versiones requieren pruebas), Git, Bash, acceso HTTPS a NOAA, Google y Dropbox según configuración. En Ubuntu/Debian: `sudo apt install git python3 python3-venv ffmpeg ca-certificates`. GH es opcional. systemd y sudo solo para instalación como servicio. Si faltan wheels científicos, consultar los requisitos de compilación de cada biblioteca; GDAL no es requisito del remapeador ABI. Disponer de espacio para NetCDF y productos, permisos de escritura y recursos cartográficos.

## Clonar y probar
```bash
git clone https://github.com/carlosap88/GOES-Service.git
cd GOES-Service
# Para evaluar el PR 13 antes de su fusión: gh pr checkout 13
bash scripts/bootstrap.sh
source .venv/bin/activate
python -m pip check
python -m pytest -q
goes-service --config config/settings.example.yaml doctor
goes-service --config config/settings.example.yaml run --dry-run --skip-download
```
El bootstrap instala los extras aws, science, dev y dropbox. Las versiones mínimas y restricciones se mantienen en pyproject.toml; no se garantiza reproducibilidad exacta sin un lockfile. Copiar settings.example.yaml a settings.site.yaml y editar rutas, credenciales y proveedores. No versionar secretos. Para systemd usar GOES_USER=usuario bash scripts/install.sh, revisar /etc/goes-service/settings.yaml y seguir PRODUCTION_ACCEPTANCE.md antes de scripts/enable.sh. No ejecutar el instalador sobre una instalación activa sin detener sus unidades y respaldar configuración.

## Hoja de cálculo propia
Crear un spreadsheet, habilitar Google Sheets API y Drive API en el proyecto de Google Cloud, crear cuenta de servicio y compartir la hoja y adjuntos necesarios con su correo. Guardar JSON fuera del repositorio con permisos 0600. Configurar google_sheets con spreadsheet_id, credentials_file y nombres de pestañas conforme a settings.example.yaml. El lector usa scopes de solo lectura. No es necesario usar la hoja DIRMA.

Cabeceras compatibles con GoogleSheetsRepository:

| Pestaña | Columnas |
|---|---|
| DOMINIOS | DOMINIO_ID,NOMBRE,ESTADO,PROYECCION,LEFT,BOTTOM,RIGHT,TOP |
| CATALOGO_PRODUCTOS | PRODUCTO_ID,FUENTE,ACTIVO,CATEGORIA,SUBPRODUCTO,NIVEL,DESCRIPCION |
| PRODUCTOS_CONFIGURADOS | CONFIGURACION_ID,DOMINIO_ID,ESTADO,PRODUCTO_ID,GENERAR_ANIMACION,CANTIDAD_IMAGENES,ARCHIVO_PUNTOS |
| DETALLE_PRODUCTOS (opcional) | DETALLE_ID,CONFIGURACION_ID,PRODUCTO_ID,ESTADO,GENERAR_ANIMACION,CANTIDAD_IMAGENES,ARCHIVO_PUNTOS |
| SOLICITUDES (compatibilidad) | SOLICITUD_ID,DOMINIO_ID,PRODUCTO_ID,ESTADO |

Ejemplo plano (CSV, una fila por pestaña; sin DETALLE_PRODUCTOS):
```csv
DOMINIO_ID,NOMBRE,ESTADO,PROYECCION,LEFT,BOTTOM,RIGHT,TOP
PERU,PERU,TRUE,EPSG:4326,-86,-20.7,-66,2
```
```csv
PRODUCTO_ID,FUENTE,ACTIVO,CATEGORIA,SUBPRODUCTO,NIVEL,DESCRIPCION
GOES_CLOUD_TOP_PHASE,GOES,TRUE,NUBES,ACTP,L2,Fase del tope nuboso
```
```csv
CONFIGURACION_ID,DOMINIO_ID,ESTADO,PRODUCTO_ID,GENERAR_ANIMACION,CANTIDAD_IMAGENES,ARCHIVO_PUNTOS
ACTP_PERU,PERU,TRUE,GOES_CLOUD_TOP_PHASE,TRUE,10,
```
IDs únicos, estados booleanos TRUE/FALSE, referencias existentes. En modo padre/detalle el padre aporta dominio y el detalle aporta producto. Para proyección ABI nativa los límites no son obligatorios; no todos los productos soportan esa proyección. Resolución geográfica calculada por el lector. No activar borrados Dropbox hasta validar snapshot y revisar inventario. Las rutas de ejemplo no son obligatorias.

## Catálogo y aceptación
- [Catálogo de productos](../src/goes_service/products/PRODUCT_CATALOG.md).
- [Matriz de 60 identificadores y validación real del 2 de enero de 2027](CATALOG_VALIDATION_2027-01-02.md): 55 con PNG real, cinco pendientes. No confundir implementación con disponibilidad de origen o aceptación operacional.
- [Aceptación operacional](PRODUCTION_ACCEPTANCE.md).

## Política de mantenimiento
Cada cambio de producto debe actualizar catálogo, dependencias, prerrequisitos, esquema Sheets, ejemplos, documentación científica, limitaciones y pruebas. Registrar resultados reales de CI y aceptación sin declarar pruebas no ejecutadas. Validar instalación limpia y actualización desde la versión anterior. Mantener secretos fuera del repositorio.

## ACTP + niveles de vuelo (pendiente de implementación)
ID propuesto GOES_CLOUD_TOP_PHASE_FL, independiente de ACTP. Emparejar ACTPF y presión de tope NOAA (verificar PRES en ACHAF o el flujo CTPF y sus metadatos reales). Convertir presión a altitud ISA; HT geométrica no es FL. Contornos cada FL030 configurables, etiquetas FL180/FL240, sin cruzar NoData ni cielo despejado. Mantener DQF separado de Phase, validar metadatos, preservar vecino más próximo para categorías y sincronizar escenas. No activar el ID hasta integrar registro, dependencias múltiples, publicación, pruebas y aceptación real. ACTP no diagnostica por sí solo engelamiento.
