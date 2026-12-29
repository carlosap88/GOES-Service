# Retención de almacenamiento GOES

## Política operacional DIRMA

La retención se ejecuta dentro del ciclo principal de GOES-Service, después
de que finaliza la descarga NOAA y se libera su bloqueo. Antes de borrar NetCDF,
el proveedor vuelve a adquirir el bloqueo de descarga para evitar competir con
otro descargador. Si el bloqueo está ocupado o el ciclo fue interrumpido, la
limpieza automática se omite. No se requiere un drop-in ni un temporizador de
limpieza independiente. El comando manual `clean` también coordina los
bloqueos del servicio y del descargador.

| Recurso | Retención | Regla |
|---|---:|---|
| NetCDF ABI-RadF y `.nc.aux.xml` | 12 horas | Solo escaneos con marcador DONE y vencidos |
| Entradas auxiliares GLM/ABI Level 2 | 12 horas | Por hora de observación; solo si se habilita su adquisición |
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

El timer se programa cada cinco minutos. El ciclo principal se ejecuta como
unidad `oneshot`; systemd no inicia una segunda instancia mientras la unidad
siga activa. La limpieza se ejecuta en `ExecStartPost`, después de finalizar
el ciclo y liberar el bloqueo.

Instalar o actualizar el drop-in desde la raíz del repositorio:

```bash
sudo install -D -m 0644 systemd/goes-service-cycle.service.d/retention.conf /etc/systemd/system/goes-service-cycle.service.d/retention.conf
sudo install -D -m 0644 systemd/goes-service-cycle.timer /etc/systemd/system/goes-service-cycle.timer
sudo systemctl daemon-reload
```

Verificar las unidades efectivas:

```bash
systemctl cat goes-service-cycle.service
systemctl cat goes-service-cycle.timer
systemctl list-timers --all | grep goes-service
journalctl -u goes-service-cycle.service -n 100 --no-pager
```

El drop-in contiene la ruta DIRMA actual. Si cambia la ubicación del proyecto,
actualizar `ExecStartPost` antes de instalarlo.
