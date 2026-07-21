from __future__ import annotations
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

def configure_logging(log_dir: Path, level: str = "INFO") -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if root.handlers:
        return
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    console = logging.StreamHandler(); console.setFormatter(fmt)
    file_handler = RotatingFileHandler(log_dir / "goes-service.log", maxBytes=10_000_000, backupCount=10)
    file_handler.setFormatter(fmt)
    root.addHandler(console); root.addHandler(file_handler)
