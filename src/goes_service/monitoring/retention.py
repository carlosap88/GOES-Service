from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

IMAGE_EXTENSIONS = frozenset({
    ".png", ".webp", ".jpg", ".jpeg", ".tif", ".tiff", ".gif",
})


def remove_older_than(
    root: Path,
    age: timedelta,
    *,
    dry_run: bool = False,
    now: datetime | None = None,
) -> list[Path]:
    """Elimina archivos regulares antiguos sin seguir enlaces simbólicos."""
    reference = now or datetime.now(timezone.utc)
    cutoff = reference.timestamp() - age.total_seconds()
    removed: list[Path] = []

    if not root.exists():
        return removed

    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            if path.stat().st_mtime >= cutoff:
                continue
            if dry_run:
                removed.append(path)
            else:
                path.unlink(missing_ok=True)
                removed.append(path)
        except OSError:
            continue

    return removed


def remove_images_older_than(
    root: Path,
    hours: int = 12,
    *,
    dry_run: bool = False,
    now: datetime | None = None,
) -> list[Path]:
    """Retiene imágenes recientes por mtime en todo el árbol de salida."""
    if hours < 1:
        raise ValueError("retention.output_hours debe ser >= 1")

    reference = now or datetime.now(timezone.utc)
    cutoff = reference.timestamp() - timedelta(hours=hours).total_seconds()
    removed: list[Path] = []

    if not root.exists():
        return removed

    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        # Los alias latest son referencias operativas persistentes.
        if path.stem.lower().endswith("_latest"):
            continue
        try:
            if path.stat().st_mtime >= cutoff:
                continue
            removed.append(path)
            if not dry_run:
                path.unlink(missing_ok=True)
        except OSError:
            continue

    if removed and not dry_run:
        directories = sorted(
            (item for item in root.rglob("*") if item.is_dir() and not item.is_symlink()),
            key=lambda item: len(item.parts),
            reverse=True,
        )
        for directory in directories:
            try:
                directory.rmdir()
            except OSError:
                pass

    return removed
