from __future__ import annotations

from pathlib import Path

from filelock import FileLock, Timeout

from .errors import LockError


class ProcessLock:
    def __init__(self, path: Path):
        self.path = path
        self._lock = FileLock(path, timeout=0)

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._lock.acquire()
        except Timeout as exc:
            raise LockError(f"Servicio ya está ejecutándose: {self.path}") from exc
        return self

    def __exit__(self, *_):
        self._lock.release()
