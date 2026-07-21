from __future__ import annotations
from pathlib import Path
from typing import Sequence
from goes_service.core.errors import ProviderError
from goes_service.utils.subprocess import run_command

class LegacySubprocessProvider:
    def __init__(self, command: Sequence[str], timeout: int, cwd: Path): self.command=list(command); self.timeout=timeout; self.cwd=cwd
    def fetch(self, *, dry_run=False):
        result=run_command(self.command,timeout=self.timeout,cwd=self.cwd,dry_run=dry_run)
        if result.returncode != 0: raise ProviderError(result.stderr or result.stdout or f"Código {result.returncode}")
