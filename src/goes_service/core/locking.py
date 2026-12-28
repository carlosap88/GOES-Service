from __future__ import annotations

from pathlib import Path

from filelock import FileLock, Timeout

from .errors import LockError


class ProcessLock:
    """Bloqueo entre procesos con soporte de espera y recuperación automática.

    FileLock libera el bloqueo del sistema operativo incluso si el proceso
    termina abruptamente. El archivo .lock puede permanecer vacío en disco;
    eso es normal y no significa que el bloqueo siga tomado.
    """

    def __init__(self, path: Path, *, timeout: float = 0) -> None:
        if timeout < 0:
            raise ValueError("timeout no puede ser negativo")
        self.path = path
        self.timeout = timeout
        self._lock = FileLock(str(path), timeout=timeout)

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._lock.acquire(timeout=self.timeout)
        except Timeout as exc:
            detail = (
                f"tras esperar {self.timeout:g} segundos"
                if self.timeout
                else "porque otro proceso mantiene el bloqueo"
            )
            raise LockError(f"Servicio ocupado {detail}: {self.path}") from exc
        return self

    def __exit__(self, *_):
        self._lock.release()
