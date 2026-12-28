# Retención de almacenamiento GOES

## Política

- Imágenes de salida: conservar las últimas 12 horas según `mtime`, recorriendo recursivamente todas las bandas y subdirectorios.
- NetCDF ABI: eliminar observaciones con más de 12 horas únicamente cuando exista el marcador `state/DONE/<scan_id>.state` (también se acepta el formato con prefijo de satélite).
- Auxiliares `.nc.aux.xml`: eliminar junto con el NetCDF correspondiente. Los sidecars huérfanos solo se eliminan si su escaneo está marcado DONE y venció la retención.
- Escaneos READY, PROCESSING, ERROR o sin marcador DONE: se preservan.
- Los enlaces simbólicos no se siguen ni se eliminan.
- El archivo `runtime/goes-service.lock` puede permanecer vacío y existir entre ejecuciones: `filelock` mantiene el bloqueo a nivel del sistema operativo. No se debe borrar manualmente.
- `retention.enabled: false` deshabilita toda la limpieza.

## Ejecución manual

Simular sin borrar archivos:

```bash
source .venv/bin/activate
python -m goes_service --config config/settings.site.yaml clean --dry-run
```

Esperar hasta una hora a que termine un ciclo que mantenga el bloqueo:

```bash
python -m goes_service --config config/settings.site.yaml clean --dry-run --wait-for-lock --lock-timeout 3600
```

La ejecución real usa el mismo comando sin `--dry-run`.

## Automatización DIRMA

El temporizador existente `goes-service-cycle.timer` ya inicia el ciclo cada 10 minutos. La limpieza se ejecuta como `ExecStartPost` después de que `run` termina correctamente y libera el bloqueo. Así no se programa un segundo temporizador que compita con el ciclo principal.

Instalar el drop-in desde la raíz del repositorio:

```bash
sudo install -D -m 0644 systemd/goes-service-cycle.service.d/retention.conf /etc/systemd/system/goes-service-cycle.service.d/retention.conf
sudo systemctl daemon-reload
```

Verificar:

```bash
systemctl cat goes-service-cycle.service
systemctl status goes-service-cycle.timer --no-pager
journalctl -u goes-service-cycle.service -n 100 --no-pager
```

La unidad usa la ruta de instalación DIRMA y `config/settings.site.yaml`. Si cambia la ruta local del proyecto, actualizar el `ExecStartPost` del drop-in antes de instalarlo.
