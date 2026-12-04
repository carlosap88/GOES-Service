from __future__ import annotations

import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Iterable

from goes_service.core.atomic import update_latest_image
from goes_service.products.common.output_paths import (
    is_latest_image, latest_filename, publication_relative_path,
)


class FilesystemPublisher:
    name = "filesystem"

    def __init__(
        self, destination: Path, source_root: Path | None = None, *,
        source_layout: str = "standard", legacy_source_root: Path | None = None,
    ):
        self.destination = destination.resolve()
        self.source_root = source_root.resolve() if source_root else None
        self.source_layout = source_layout
        self.legacy_source_root = legacy_source_root.resolve() if legacy_source_root else None

    def destination_for(self, source: Path) -> Path:
        if self.source_root is None:
            return self.destination / source.name
        source = source.resolve()
        if self.legacy_source_root and source.is_relative_to(self.legacy_source_root):
            relative = source.relative_to(self.legacy_source_root)
        else:
            relative = source.relative_to(self.source_root)
            if self.source_layout == "dirma":
                relative = publication_relative_path(relative)
        if len(relative.parts) == 4 and is_latest_image(relative):
            _, satellite, product, _ = relative.parts
            relative = relative.with_name(latest_filename(satellite, product))
        return self.destination / relative

    def needs_repair(self, paths: Iterable[Path]) -> bool:
        images = [path for path in paths if path.suffix.lower() == ".png"]
        if not images or not all(path.is_file() and path.stat().st_size > 0 for path in images):
            return False

        for source in images:
            target = self.destination_for(source)
            if not target.is_file() or target.stat().st_size == 0:
                return True
            if not is_latest_image(source) and source.stat().st_size != target.stat().st_size:
                return True
        return False

    def publish(self, paths: Iterable[Path], *, dry_run=False) -> list[Path]:
        sources = [path for path in paths if path.suffix.lower() == ".png"]
        aliases = {path.parent: path for path in sources if is_latest_image(path)}
        archives = [path for path in sources if not is_latest_image(path)]
        published = []
        for source in archives:
            target = self.destination_for(source)
            if not dry_run and source.resolve() != target.resolve():
                target.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=target.parent, prefix=".publish-", delete=False) as handle:
                    temporary = Path(handle.name)
                try:
                    shutil.copy2(source, temporary)
                    if not temporary.stat().st_size or temporary.stat().st_size != source.stat().st_size:
                        raise OSError(f"Publicación incompleta: {source}")
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)
            published.append(target)
            if source.parent in aliases:
                latest = self.destination_for(aliases[source.parent])
                if not dry_run:
                    update_latest_image(target, latest)
                published.append(latest)
        return published
