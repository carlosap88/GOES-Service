from __future__ import annotations
from pathlib import Path
import os, tempfile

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
    import re

    match = re.fullmatch(r"(.*_)(\d{8}T\d{6}Z)\.png", source.name)
    if match:
        prefix = match[1]
        archives = (
            path for path in source.parent.iterdir()
            if path.is_file() and re.fullmatch(re.escape(prefix) + r"\d{8}T\d{6}Z\.png", path.name)
        )
        source = max(archives, key=lambda path: path.name, default=source)
    temporary = destination.with_suffix(".png.part")
    try:
        copyfile(source, temporary)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
