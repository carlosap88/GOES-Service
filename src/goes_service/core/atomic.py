from __future__ import annotations
from pathlib import Path
import os, tempfile

from .image_names import archive_observation

def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content); handle.flush(); os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp): os.unlink(temp)


def update_latest_image(source: Path, destination: Path) -> None:
    """Copy the newest archived observation to the latest alias without rolling it back."""
    from shutil import copyfile
    current = archive_observation(source)
    if current:
        series, minute, modern = current
        newest = (minute, modern, source.name)
        for path in source.parent.glob("*.png"):
            candidate = archive_observation(path)
            if candidate is None or candidate[0] != series or not path.is_file():
                continue
            rank = (*candidate[1:], path.name)
            if rank > newest:
                newest, source = rank, path
    temporary = destination.with_suffix(".png.part")
    try:
        copyfile(source, temporary)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
