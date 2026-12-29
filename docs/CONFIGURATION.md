# Configuración

`config/settings.example.yaml` permite verificar el servicio sin credenciales. Copie este archivo a `config/settings.site.yaml` para configurar su instalación. `config/settings.yaml` corresponde a la configuración operativa suministrada con el proyecto. La CLI acepta `--config RUTA` antes del subcomando.

Las rutas relativas de datos, credenciales, SQLite y bloqueo se resuelven desde la raíz del proyecto. Si el archivo YAML se instala fuera del repositorio, `service.project_root` permite establecer esa raíz explícitamente. `domain_sources.directory` se resuelve desde el directorio del YAML principal, salvo que se indique una ruta absoluta.

En Windows, use rutas como `D:/GOES/data/input` en YAML. En una instalación Linux nueva con systemd, configure los datos persistentes bajo `/var/lib/goes-service` y conserve el archivo operativo en `/etc/goes-service/settings.yaml`.

Sin Google Sheets, el servicio crea solicitudes locales para el manifiesto. Para activar productos meteorológicos, configure las solicitudes, dominios y entradas de catálogo en Google Sheets. `products` muestra la configuración técnica cargada. `run --dry-run --skip-download` muestra las ejecuciones que corresponderían a escaneos disponibles. Para adjuntar puntos geográficos, la columna actual es `ARCHIVO_ETIQUETAS`; se mantiene compatibilidad con el nombre anterior `ARCHIVO_PUNTOS`.

## Publicación Dropbox y entradas auxiliares

En `publishers.dropbox`, `image_format` admite `png` o `webp`. Con WebP, `webp_lossless: false` y `webp_quality: 85` producen la copia comprimida que se envía a Dropbox; los PNG locales permanecen intactos. Use `webp_lossless: true` para conservar los píxeles originales, o `image_format: png` para publicar el PNG. La calidad debe ser un entero entre 1 y 100. En modo sin pérdida, el valor controla el esfuerzo de compresión, no la fidelidad de los píxeles.

`provider.level2_enabled` habilita la adquisición adicional de entradas GLM/ABI Level 2 de GOES-19. Está desactivado por defecto y solo descarga insumos; no habilita procesadores de esos productos. Consulte el [catálogo de productos](../src/goes_service/products/PRODUCT_CATALOG.md) para distinguir adquisición disponible y procesamiento científico pendiente.

