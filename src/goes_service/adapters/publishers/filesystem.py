from __future__ import annotations
from pathlib import Path
from typing import Iterable
import shutil

class FilesystemPublisher:
    name="filesystem"
    def __init__(self,destination: Path): self.destination=destination
    def publish(self,paths: Iterable[Path],*,dry_run=False):
        out=[]
        for src in paths:
            dst=self.destination/src.name
            if not dry_run:
                self.destination.mkdir(parents=True,exist_ok=True)
                tmp=dst.with_suffix(dst.suffix+'.part'); shutil.copy2(src,tmp); tmp.replace(dst)
            out.append(dst)
        return out
