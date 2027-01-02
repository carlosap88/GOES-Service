"""Acquire actual observation times from CIRA SLIDER indexes, never infer them from L1b."""

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from goes_service.domain.models import Scan
from goes_service.products.cira_catalog import CIRA_STREAMS

_INDEX = "https://slider.cira.colostate.edu/data/json/goes-19/full_disk"
log = logging.getLogger(__name__)


def parse_stamp(value):
    if not isinstance(value, (str, int)) or not re.fullmatch(r"[0-9]{14}", str(value)):
        return None
    try:
        return datetime.strptime(str(value), "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    except ValueError:
        return None


def index_times(payload):
    """Accept nested hour arrays/objects; ignore non-timestamps and deduplicate."""

    def visit(value):
        if isinstance(value, dict):
            for key, item in value.items():
                yield from visit(key)
                yield from visit(item)
        elif isinstance(value, list):
            for item in value:
                yield from visit(item)
        else:
            stamp = parse_stamp(value)
            if stamp is not None:
                yield stamp

    if not isinstance(payload, (dict, list)):
        raise ValueError("Indice CIRA no estructurado")
    return sorted(set(visit(payload)))


def _root(input_dir, stream):
    if stream not in CIRA_STREAMS:
        raise ValueError(f"Flujo CIRA no soportado: {stream}")
    root = input_dir.resolve() / "G19" / stream
    if root.resolve() != root:
        raise ValueError(f"Ruta CIRA no valida: {root}")
    return root


def _fetch_index(url):
    with urlopen(url, timeout=15) as response:
        raw = response.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("Indice CIRA demasiado grande")
    return json.loads(raw)


def sync_cira(config, reference, logger, *, historical=False, products=()):
    start = reference - (timedelta(minutes=10) if historical else timedelta(hours=2))
    end = reference + timedelta(minutes=10) if historical else reference
    failed = False
    if not any(s.code == "G19" for s in config.satellites):
        return 1
    for stream in products:
        root = _root(config.input_dir, stream)
        slug = CIRA_STREAMS[stream].slug
        stamps = set()
        day = start.date()
        while day <= end.date():
            try:
                payload = _fetch_index(f"{_INDEX}/{slug}/{day:%Y%m%d}_by_hour.json")
                stamps.update(
                    t for t in index_times(payload) if t.date() == day and start <= t <= end
                )
            except Exception:
                logger.warning("CIRA | %s | indice %s no disponible", slug, day, exc_info=True)
            day += timedelta(days=1)
        if not stamps:
            failed = True
            logger.warning("CIRA | %s | sin observaciones en ventana solicitada", slug)
            continue
        root.mkdir(parents=True, exist_ok=True)
        for stamp in stamps:
            target = root / f"{stamp:%Y%m%d%H%M%S}.json"
            if target.is_file():
                continue
            with NamedTemporaryFile(dir=root, suffix=".part", mode="w", delete=False) as file:
                temp = Path(file.name)
                json.dump({"slug": slug, "timestamp": stamp.strftime("%Y%m%d%H%M%S")}, file)
            try:
                temp.replace(target)
            finally:
                temp.unlink(missing_ok=True)
        logger.info("CIRA | %s | %s observaciones", slug, len(stamps))
    return int(failed)


def discover_cira(input_dir, products):
    scans = []
    for stream in products:
        root = _root(input_dir, stream)
        for marker in sorted(root.glob("*.json")):
            stamp = parse_stamp(marker.stem)
            if stamp is None or marker.is_symlink() or not marker.is_file():
                continue
            try:
                if marker.stat().st_size > 1024:
                    continue
                if json.loads(marker.read_text()) != {
                    "slug": CIRA_STREAMS[stream].slug,
                    "timestamp": marker.stem,
                }:
                    continue
            except (OSError, ValueError):
                continue
            scans.append(
                Scan(
                    scan_id=f"G19_{stream}_{marker.stem}",
                    path=marker,
                    satellite="G19",
                    product=stream,
                    observed_at=stamp,
                    metadata={"files": [str(marker)], "product": stream},
                )
            )
    return scans


def clean_cira(config, reference):
    cutoff = reference - timedelta(hours=min(config.netcdf_max_age_hours or 24, 24))
    count = 0
    for stream in CIRA_STREAMS:
        for marker in _root(config.input_dir, stream).glob("*.json"):
            stamp = parse_stamp(marker.stem)
            if stamp is not None and stamp < cutoff and not marker.is_symlink():
                try:
                    marker.unlink()
                    count += 1
                except OSError:
                    log.exception("No se pudo limpiar %s", marker)
    return count
