from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from goes_service.adapters.providers.native import NativeDownloadProvider
from goes_service.core.time import utcnow
from goes_service.domain.models import ProductResult, Scan

from .container import Container

log = logging.getLogger(__name__)


class Orchestrator:
    def __init__(self, container: Container):
        self.c = container

    def run(
        self, *, dry_run: bool = False, skip_download: bool = False,
        at: datetime | None = None, domain: str | None = None,
    ) -> tuple[list[Scan], list[ProductResult]]:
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
            if live_cycle and not dry_run and isinstance(self.c.provider, NativeDownloadProvider):
                self.c.provider.clean_netcdf()
            return [], []
        options = {}
        options: dict[str, tuple[int, ...]] = {}
        if isinstance(self.c.provider, NativeDownloadProvider):
            options["channels"] = processing.required_download_channels(
                executions, self.c.provider.config.channels,
            )
        if not skip_download:
            try:
                if isinstance(self.c.provider, NativeDownloadProvider):
                    if live_cycle:
                        self.c.provider.fetch(dry_run=dry_run, latest_only=True, **options)
                    elif at is None:
                        self.c.provider.fetch(dry_run=dry_run, **options)
                    else:
                        self.c.provider.fetch(dry_run=dry_run, at=at, **options)
                else:
                    self.c.provider.fetch(dry_run=dry_run)
            except Exception:
                log.exception("Falló la consulta NOAA; se evaluarán los escaneos locales completos.")
        scans = self.c.discovery_service.execute(persist=not dry_run, **options)
        if at is None and not dry_run and isinstance(self.c.provider, NativeDownloadProvider):
            observed_times: list[datetime] = []
            for scan in scans:
                observed_at = scan.observed_at
                if observed_at is None:
                    continue
                observed_times.append(
                    observed_at.replace(tzinfo=observed_at.tzinfo or timezone.utc)
                )
            latest = max(observed_times, default=None)
            if latest is None:
                log.error("GOES | no se descubrieron escaneos locales completos con hora de observación.")
            else:
                age = (utcnow() - latest).total_seconds() / 60
                level = logging.WARNING if age > self.c.processing_service.max_image_age_minutes else logging.INFO
                log.log(level, "GOES | última observación local completa=%s | edad=%.0f min",
                        latest.isoformat(), age)
        if at is not None:
            eligible: list[tuple[timedelta, Scan]] = []
            for scan in scans:
                observed_at = scan.observed_at
                if observed_at is None:
                    continue
                difference = abs(observed_at - at)
                if difference <= timedelta(minutes=10):
                    eligible.append((difference, scan))
            selected_entry = min(eligible, key=lambda item: item[0], default=None)
            selected = selected_entry[1] if selected_entry is not None else None
            scans = [selected] if selected is not None else []
            if selected is not None and selected.observed_at is not None:
                log.info(
                    "Observación solicitada: %s | seleccionada: %s",
                    at.isoformat(),
                    selected.observed_at.isoformat(),
                )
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
