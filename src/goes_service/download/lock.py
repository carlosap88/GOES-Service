from __future__ import annotations

import logging
import os
from pathlib import Path

from goes_service.core.errors import LockError
from goes_service.core.locking import ProcessLock as ServiceLock


class ProcessLock:
    def __init__(self, path: Path, logger: logging.Logger) -> None:
        self.path = path
        self.logger = logger
        self._lock = ServiceLock(path)

    def acquire(self) -> bool:
        try:
            self._lock.__enter__()
        except LockError as exc:
            self.logger.warning("%s", exc)
            return False
        self.logger.info("Bloqueo adquirido con PID %d.", os.getpid())
        return True

    def release(self) -> None:
        self._lock.__exit__(None, None, None)
