from __future__ import annotations
from pathlib import Path
import os
from .errors import LockError

class ProcessLock:
    def __init__(self, path: Path): self.path = path; self.fd: int | None = None
    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(self.fd, str(os.getpid()).encode())
        except FileExistsError as exc:
            raise LockError(f"Servicio ya está ejecutándose: {self.path}") from exc
        return self
    def __exit__(self, *_):
        if self.fd is not None: os.close(self.fd)
        self.path.unlink(missing_ok=True)
