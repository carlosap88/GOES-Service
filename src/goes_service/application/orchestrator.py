from __future__ import annotations

import logging
from datetime import datetime, timedelta

from .container import Container

log = logging.getLogger(__name__)


class Orchestrator:
    def __init__(self, container: Container):
        self.c = container

    def run(
        self, *, dry_run: bool = False, skip_download: bool = False,
        at: datetime | None = None, domain: str | None = None,
    ):
        if not dry_run:
            self.c.processing_service.recover()
        if not skip_download:
            try:
                if at is None:
                    self.c.provider.fetch(dry_run=dry_run)
                else:
                    self.c.provider.fetch(dry_run=dry_run, at=at)
            except Exception:
                log.exception("Falló la consulta NOAA; se evaluarán los escaneos locales completos.")
        scans = self.c.discovery_service.execute(persist=not dry_run)
        if at is not None:
            eligible = [
                scan for scan in scans
                if scan.observed_at is not None and abs(scan.observed_at - at) <= timedelta(minutes=10)
            ]
            selected = min(eligible, key=lambda scan: (abs(scan.observed_at - at), scan.observed_at), default=None)
            scans = [selected] if selected is not None else []
            if selected is not None:
                log.info("Observación solicitada: %s | seleccionada: %s", at.isoformat(), selected.observed_at.isoformat())
        if dry_run:
            results = self.c.processing_service.preview(scans, domain=domain)
        else:
            results = self.c.processing_service.execute(
                available_scan_ids=[scan.scan_id for scan in scans],
                domain=domain, publish=at is None, newest_first=at is None,
            )
        log.info("Ciclo terminado: %s escaneos, %s resultados", len(scans), len(results))
        return scans, results
