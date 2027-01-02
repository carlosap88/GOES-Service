from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from goes_service.adapters.providers.native import NativeDownloadProvider
from goes_service.core.time import utcnow

from .container import Container
from .services import execution_stream, required_level2_products, required_cira_products, _scan_stream

log = logging.getLogger(__name__)


class Orchestrator:
    def __init__(self, container: Container):
        self.c = container

    def run(
        self, *, dry_run: bool = False, skip_download: bool = False,
        at: datetime | None = None, domain: str | None = None,
    ):
        native_provider = isinstance(self.c.provider, NativeDownloadProvider)
        live_cycle = at is None and not skip_download and native_provider
        processing = self.c.processing_service
        executions = processing._executions(domain)
        if not dry_run:
            processing.recover()
        synchronize_dropbox = live_cycle and not dry_run and domain is None
        if not executions:
            if synchronize_dropbox:
                processing.reconcile_dropbox(executions)
            log.info("No hay solicitudes GOES activas. Descarga NOAA omitida.")
            if live_cycle and not dry_run:
                self.c.provider.clean_netcdf()
            return [], []
        options = {}
        if native_provider:
            options["channels"] = processing.required_download_channels(
                executions, self.c.provider.config.channels,
            )
        level2 = required_level2_products(executions)
        cira = required_cira_products(executions)
        discovery_options = dict(options)
        if cira:
            discovery_options["cira_products"] = cira
            if native_provider:
                options["cira_products"] = cira
        if level2 or cira:
            level2_only = all(execution_stream(item) is not None for item in executions)
            discovery_options.update(level2_products=level2, include_abi=not level2_only)
            if native_provider:
                options.update(level2_products=level2, level2_only=level2_only)
        if not skip_download:
            try:
                if live_cycle:
                    exit_code = self.c.provider.fetch(
                        dry_run=dry_run, latest_only=True, **options
                    )
                elif at is None:
                    exit_code = self.c.provider.fetch(dry_run=dry_run, **options)
                else:
                    exit_code = self.c.provider.fetch(dry_run=dry_run, at=at, **options)
                if exit_code == 130:
                    # KeyboardInterrupt no es Exception: una cancelación debe llegar
                    # hasta la CLI sin ejecutar descubrimiento, productos ni publicación.
                    log.warning("Ciclo GOES cancelado antes de descubrir o publicar imágenes.")
                    raise KeyboardInterrupt
            except Exception:
                log.exception("Falló la consulta NOAA; se evaluarán los escaneos locales completos.")
        scans = self.c.discovery_service.execute(persist=not dry_run, **discovery_options)
        if live_cycle:
            scans = [scan for scan in scans if scan.product not in cira or (scan.observed_at is not None and timedelta(0) <= utcnow() - scan.observed_at <= timedelta(hours=2))]
        if at is None and not dry_run and native_provider:
            latest = max(
                (scan.observed_at.replace(tzinfo=scan.observed_at.tzinfo or timezone.utc)
                 for scan in scans if scan.observed_at is not None),
                default=None,
            )
            if latest is None:
                log.error("GOES | no se descubrieron escaneos locales completos con hora de observación.")
            else:
                age = (utcnow() - latest).total_seconds() / 60
                level = logging.WARNING if age > self.c.processing_service.max_image_age_minutes else logging.INFO
                log.log(level, "GOES | última observación local completa=%s | edad=%.0f min",
                        latest.isoformat(), age)
        if at is not None:
            eligible = [
                scan for scan in scans
                if scan.observed_at is not None and abs(scan.observed_at - at) <= timedelta(minutes=10)
            ]
            # Elegir el más cercano de cada flujo; NO asociar ACTP con la hora L1b.
            groups = {}
            for scan in eligible:
                stream = _scan_stream(scan)
                groups.setdefault(stream, []).append(scan)
            scans = [
                min(group, key=lambda scan: (abs(scan.observed_at - at), scan.observed_at))
                for group in groups.values()
            ]
            for selected in scans:
                log.info("Observación solicitada: %s | %s seleccionada: %s",
                         at.isoformat(), selected.product, selected.observed_at.isoformat())
        if dry_run:
            results = self.c.processing_service.preview(scans, domain=domain, executions=executions)
        else:
            results = self.c.processing_service.execute(
                available_scan_ids=[scan.scan_id for scan in scans],
                domain=domain, publish=at is None, newest_first=at is None,
                limit=1 if live_cycle else 100,
                **({"executions": executions} if executions is not None else {}),
            )
        if synchronize_dropbox:
            processing.reconcile_dropbox(executions)
        log.info("Ciclo terminado: %s escaneos, %s resultados", len(scans), len(results))
        return scans, results
