from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Mapping, Any
from goes_service.domain.models import Scan, ProductResult

class BaseProduct(ABC):
    name: str
    @abstractmethod
    def process(self, scan: Scan, config: Mapping[str, Any], *, dry_run=False) -> ProductResult: ...
