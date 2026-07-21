from __future__ import annotations
from pathlib import Path
from .manifest import ManifestProduct
from .legacy_subprocess import LegacySubprocessProduct

class ProductRegistry:
    def __init__(self,project_root: Path,output_root: Path):
        self.factories={
          'manifest': lambda: ManifestProduct(output_root),
          'legacy_subprocess': lambda: LegacySubprocessProduct(project_root,output_root),
        }
    def create(self,name: str):
        if name not in self.factories: raise KeyError(f"Plugin desconocido: {name}")
        return self.factories[name]()
    def names(self): return sorted(self.factories)
