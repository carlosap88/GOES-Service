from __future__ import annotations
from pathlib import Path
from typing import Protocol, Iterable, Mapping, Any
from .models import Scan, ProductResult

class ScanProvider(Protocol):
    def fetch(self, *, dry_run: bool = False) -> None: ...

class ScanDiscovery(Protocol):
    def discover(self) -> Iterable[Scan]: ...

class ProductPlugin(Protocol):
    name: str
    def process(self, scan: Scan, config: Mapping[str, Any], *, dry_run: bool = False) -> ProductResult: ...

class Publisher(Protocol):
    name: str
    def publish(self, paths: Iterable[Path], *, dry_run: bool = False) -> list[Path]: ...
