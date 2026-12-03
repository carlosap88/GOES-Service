from __future__ import annotations

import logging

from .container import Container

log = logging.getLogger(__name__)


class Orchestrator:
    def __init__(self, container: Container):
        self.c = container

    def run(self, *, dry_run: bool = False, skip_download: bool = False):
        if not dry_run:
            self.c.processing_service.recover()
        if not skip_download:
            try:
                self.c.provider.fetch(dry_run=dry_run)
            except Exception:
                log.exception("Falló la consulta NOAA; se evaluarán los escaneos locales completos.")
        scans = self.c.discovery_service.execute(persist=not dry_run)
        if dry_run:
            results = self.c.processing_service.preview(scans)
        else:
            results = self.c.processing_service.execute(
                available_scan_ids=[scan.scan_id for scan in scans]
            )
        log.info("Ciclo terminado: %s escaneos, %s resultados", len(scans), len(results))
        return scans, results
