from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from goes_service.monitoring.retention import remove_images_older_than


def _touch(path: Path, modified_at: datetime) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"image")
    timestamp = modified_at.timestamp()
    os.utime(path, (timestamp, timestamp))
    return path


def test_retains_recent_images_and_removes_old_images_across_all_bands(tmp_path):
    now = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    output = tmp_path / "output"
    recent = _touch(
        output / "G19" / "Peru" / "B01" / "recent.png",
        now - timedelta(hours=11, minutes=59),
    )
    old = _touch(
        output / "G19" / "Peru" / "B16" / "old.webp",
        now - timedelta(hours=12, minutes=1),
    )
    non_image = _touch(
        output / "G19" / "Peru" / "B16" / "metadata.json",
        now - timedelta(days=5),
    )

    removed = remove_images_older_than(output, hours=12, now=now)

    assert removed == [old]
    assert recent.exists()
    assert non_image.exists()
    assert not old.exists()


def test_image_retention_dry_run_does_not_delete(tmp_path):
    now = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    old = _touch(tmp_path / "output" / "old.png", now - timedelta(days=1))

    removed = remove_images_older_than(
        tmp_path / "output", hours=12, dry_run=True, now=now
    )

    assert removed == [old]
    assert old.exists()


def test_image_retention_is_case_insensitive_and_ignores_symlinks(tmp_path):
    now = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    root = tmp_path / "output"
    old = _touch(root / "G19" / "B01" / "old.PNG", now - timedelta(days=1))
    target = _touch(tmp_path / "outside" / "keep.png", now - timedelta(days=2))
    link = root / "G19" / "B01" / "linked.png"
    link.symlink_to(target)

    removed = remove_images_older_than(root, hours=12, now=now)

    assert removed == [old]
    assert target.exists()
    assert link.is_symlink()



def test_latest_alias_is_preserved_even_when_older_than_retention(tmp_path):
    now = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    root = tmp_path / "output"
    latest = _touch(
        root / "G19" / "Peru" / "G19_TRUECOLOR_latest.png",
        now - timedelta(days=30),
    )
    old_product = _touch(
        root / "G19" / "Peru" / "old_product.png",
        now - timedelta(days=1),
    )

    removed = remove_images_older_than(root, hours=12, now=now)

    assert removed == [old_product]
    assert latest.exists()
    assert not old_product.exists()
