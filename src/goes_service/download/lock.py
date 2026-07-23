from __future__ import annotations

import logging
import os
from pathlib import Path


class ProcessLock:
    def __init__(self, path: Path, logger: logging.Logger) -> None:
        self.path = path
        self.logger = logger
        self.file_descriptor: int | None = None

    @staticmethod
    def process_is_running(pid: int) -> bool:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            try:
                stored_pid = int(self.path.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                stored_pid = None
            if stored_pid is not None and self.process_is_running(stored_pid):
                self.logger.warning("Ya existe una ejecución activa con PID %d.", stored_pid)
                return False
            self.logger.warning("Se encontró un bloqueo huérfano: %s", self.path)
            self.path.unlink(missing_ok=True)
        try:
            self.file_descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(self.file_descriptor, str(os.getpid()).encode("utf-8"))
            self.logger.info("Bloqueo adquirido con PID %d.", os.getpid())
            return True
        except FileExistsError:
            self.logger.warning("Otra ejecución adquirió el bloqueo simultáneamente.")
            return False

    def release(self) -> None:
        if self.file_descriptor is None:
            return
        try:
            os.close(self.file_descriptor)
        finally:
            self.file_descriptor = None
            self.path.unlink(missing_ok=True)
