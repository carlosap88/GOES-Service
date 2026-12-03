# Configuración

`config/settings.example.yaml` permite verificar el servicio sin credenciales. Copie este archivo a `config/settings.site.yaml` para configurar su instalación. `config/settings.yaml` corresponde a la configuración operativa suministrada con el proyecto. La CLI acepta `--config RUTA` antes del subcomando.

Las rutas relativas de datos, credenciales, SQLite y bloqueo se resuelven desde la raíz del proyecto. Si el archivo YAML se instala fuera del repositorio, `service.project_root` permite establecer esa raíz explícitamente. `domain_sources.directory` se resuelve desde el directorio del YAML principal, salvo que se indique una ruta absoluta.

En Windows, use rutas como `D:/GOES/data/input` en YAML. En una instalación Linux nueva con systemd, configure los datos persistentes bajo `/var/lib/goes-service` y conserve el archivo operativo en `/etc/goes-service/settings.yaml`.

Sin Google Sheets, el servicio crea solicitudes locales para el manifiesto. Para activar productos meteorológicos, configure las solicitudes, dominios y entradas de catálogo en Google Sheets. `products` muestra la configuración técnica cargada. `run --dry-run --skip-download` muestra las ejecuciones que corresponderían a escaneos disponibles.
