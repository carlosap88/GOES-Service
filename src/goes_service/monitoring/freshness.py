from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from goes_service.core.time import utcnow
from goes_service.products.common.output_paths import is_latest_image

log = logging.getLogger(__name__)


def _present(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _published(publisher, path: Path) -> bool:
    try:
        return _present(publisher.destination_for(path))
    except ValueError:
        return False


def image_freshness(products, runs, publisher, max_age_minutes: int, *, limits=None) -> dict:
    now = utcnow()
    rows = []
    for product in dict.fromkeys(products):
        limit = (limits or {}).get(product, max_age_minutes)
        success = runs.latest_success(product)
        row = {"product": product, "state": "missing", "observed_at": None, "age_minutes": None}
        if success:
            observed_at = datetime.fromisoformat(success["observed_at"])
            if observed_at.tzinfo is None:
                observed_at = observed_at.replace(tzinfo=timezone.utc)
            age = (now - observed_at).total_seconds() / 60
            files = [
                Path(path) for path in json.loads(success["outputs_json"] or "[]")
                if Path(path).suffix.lower() == ".png"
            ]
            if publisher and publisher.flat_latest:
                files = [path for path in files if not is_latest_image(path)]
            row.update(observed_at=observed_at.isoformat(), age_minutes=round(age, 1))
            if not files or not all(_present(path) for path in files):
                row["state"] = "missing"
            elif publisher and (
                publisher.needs_repair(files) if publisher.flat_latest
                else not all(_published(publisher, path) for path in files)
            ):
                row["state"] = "unpublished"
            else:
                row["state"] = "stale" if age > limit or age < 0 else "ok"
        if limit != max_age_minutes:
            row["max_age_minutes"] = limit
        rows.append(row)
    return {
        "ok": all(row["state"] == "ok" for row in rows),
        "max_age_minutes": max_age_minutes,
        "products": rows,
    }


def log_freshness(report: dict) -> None:
    for row in report["products"]:
        if row["state"] != "ok":
            log.warning(
                "GOES_IMAGE_HEALTH | producto=%s | estado=%s | edad_min=%s | observado=%s",
                row["product"], row["state"], row["age_minutes"], row["observed_at"],
            )
