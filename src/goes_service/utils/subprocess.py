from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence, Mapping
import subprocess, os

@dataclass(frozen=True)
class CommandResult:
    returncode: int; stdout: str; stderr: str

def run_command(command: Sequence[str], *, timeout: int, cwd: Path|None=None, env: Mapping[str,str]|None=None, dry_run=False) -> CommandResult:
    if dry_run: return CommandResult(0, "DRY-RUN: "+" ".join(command), "")
    merged=os.environ.copy(); merged.update(env or {})
    p=subprocess.run(list(command),cwd=cwd,env=merged,text=True,capture_output=True,timeout=timeout,check=False)
    return CommandResult(p.returncode,p.stdout,p.stderr)
