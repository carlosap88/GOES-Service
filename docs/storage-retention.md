# Retención de almacenamiento GOES

## Política operacional DIRMA

El proveedor aplica la retención NetCDF ABI y Level 2 dentro del ciclo, después
de la descarga NOAA y de liberar su bloqueo. Antes de borrar, vuelve a adquirir
el bloqueo del descargador para no competir con otro proceso. Si está ocupado
o el ciclo fue interrumpido, omite esa limpieza.

La limpieza completa de imágenes, temporales y logs se ejecuta mediante el
drop-in opcional `ExecStartPost` del servicio systemd, después del ciclo.
El comando manual `clean` coordina los bloqueos del servicio y del descargador.
No existe un temporizador separado de limpieza.

| Recurso | Retención | Regla |
|---|---:|---|
| NetCDF ABI-RadF y `.nc.aux.xml` | 12 horas | Solo escaneos con marcador DONE y vencidos |
| Entradas auxiliares GLM/ABI Level 2 | 12 horas | Por hora de observación, si existen insumos gestionados |
| Imágenes procesadas | 12 horas | Por fecha de modificación, recursivo |
| Alias `*_latest.png` y equivalentes | Permanente | Se conservan para publicación y sobrescritura |
| Temporales | 6 horas | Limpieza posterior al ciclo |
| Logs | 15 días | Se conserva el log activo y los respaldos recientes |
| SQLite y marcadores | Sin borrado automático | Estado operativo e histórico |

Los escaneos ABI-RadF READY, PROCESSING, ERROR o sin marcador DONE se preservan.
Las entradas auxiliares GLM/ABI Level 2 no participan todavía en el flujo de
procesamiento y se vencen por su hora de observación cuando se configura
`retention.netcdf_max_age_hours`. Si ese límite es `null`/no está definido,
no se les aplica una expiración implícita. Su limpieza sigue activa aunque se
deshabilite la adquisición Level 2, para poder retirar insumos gestionados en
ciclos anteriores. Los enlaces simbólicos no se siguen ni se eliminan. La limpieza GOES solo actúa
sobre las rutas configuradas en GOES-Service y no toca GFS, WRF ni respaldos
externos.

`retention.enabled: false` deshabilita toda la limpieza. Los parámetros de
retención se validan al cargar la configuración.

## Simulación

Desde la raíz del repositorio:

```bash
source .venv/bin/activate
python -m goes_service --config config/settings.site.yaml clean --dry-run
```

La simulación informa los archivos candidatos ABI, Level 2, imágenes, temporales y logs; no elimina ninguno.

## Limpieza manual

```bash
source .venv/bin/activate
python -m goes_service --config config/settings.site.yaml clean --wait-for-lock --lock-timeout 300
```

No eliminar manualmente `runtime/goes-service.lock`. Con `filelock`, el
archivo puede permanecer vacío después de liberar el bloqueo; el bloqueo real
lo mantiene el sistema operativo.

## Automatización DIRMA

El único temporizador operativo es `goes-service-cycle.timer`, programado
cada cinco minutos. Los scripts `scripts/enable.sh` y `scripts/disable.sh`
administran ese temporizador. El drop-in `systemd/goes-service-cycle.service.d/retention.conf`
ejecuta el comando `clean` al finalizar el ciclo para completar la limpieza
de imágenes, temporales y logs.

Instalar o actualizar el drop-in desde la raíz del repositorio:

```bash
sudo install -D -m 0644 systemd/goes-service-cycle.service.d/retention.conf /etc/systemd/system/goes-service-cycle.service.d/retention.conf
sudo install -D -m 0644 systemd/goes-service-cycle.timer /etc/systemd/system/goes-service-cycle.timer
sudo systemctl daemon-reload
```

**Antes de instalarlo**, actualice en `retention.conf` tanto el ejecutable como
la ruta de configuración para que apunten a la carpeta y YAML que realmente
usa el servicio en el servidor. No reutilice una ruta de una versión anterior.

Verificar las unidades efectivas:

```bash
systemctl cat goes-service-cycle.service
systemctl cat goes-service-cycle.timer
systemctl list-timers --all | grep goes-service
journalctl -u goes-service-cycle.service -n 100 --no-pager
```
