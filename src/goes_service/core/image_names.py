from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

_ARCHIVE = re.compile(r"(.+)_(\d{8}T(?:\d{6}|\d{4})Z)\.png")
_SATELLITE = re.compile(r"^(?:G|GOES[-_]?)(\d{2})$")


def image_prefix(satellite: str, product: str) -> str:
    satellite = _SATELLITE.sub(r"G\1", satellite.upper())
    return f"{satellite}_{product.upper().removeprefix('GOES_')}"


def archived_filename(
    satellite: str, product: str, observed_at: datetime | None, scan_id: str
) -> str:
    if observed_at is None:
        stamp = re.sub(r"[^A-Z0-9._-]+", "_", scan_id.upper()).strip("._-") or "SCAN"
    else:
        utc = observed_at.replace(tzinfo=observed_at.tzinfo or timezone.utc).astimezone(timezone.utc)
        stamp = utc.strftime("%Y%m%dT%H%MZ")
    return f"{image_prefix(satellite, product)}_{stamp}.png"


def archive_observation(path: Path) -> tuple[str, datetime, bool] | None:
    """Read the series and UTC minute from current or legacy archives."""
    match = _ARCHIVE.fullmatch(path.name)
    if match is None:
        return None
    prefix, stamp = match.groups()
    # The previous convention included seconds in the timestamp and GOES in the prefix.
    modern = len(stamp) == 14
    try:
        fmt = "%Y%m%dT%H%MZ" if modern else "%Y%m%dT%H%M%SZ"
        minute = datetime.strptime(stamp, fmt).replace(tzinfo=timezone.utc, second=0)
    except ValueError:
        return None
    satellite, separator, product = prefix.partition("_")
    series = image_prefix(satellite, product) if separator else prefix
    return series, minute, modern
