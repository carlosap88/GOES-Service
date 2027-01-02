from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import Iterable

from goes_service.core.atomic import newest_archive, update_latest_image
from goes_service.core.image_names import image_prefix
from goes_service.products.common.output_paths import (
    flat_latest_filename, is_latest_image, latest_filename, product_directory, publication_relative_path,
)


@dataclass(frozen=True)
class LatestPublication:
    image: Path
    series: PurePosixPath
    archive: Path
    history: tuple[Path, ...]

    def is_current(self) -> bool:
        try:
            archive, image = self.archive.stat(), self.image.stat()
        except FileNotFoundError:
            return False
        return archive.st_size > 0 and (archive.st_size, archive.st_mtime_ns) == (
            image.st_size, image.st_mtime_ns,
        )


class FilesystemPublisher:
    name = "filesystem"

    def __init__(
        self, destination: Path, source_root: Path | None = None, *,
        source_layout: str = "standard", legacy_source_root: Path | None = None,
        flat_latest: bool = False,
    ):
        self.destination = destination.resolve()
        self.source_root = source_root.resolve() if source_root else None
        self.source_layout = source_layout
        self.flat_latest = flat_latest
        self.legacy_source_root = legacy_source_root.resolve() if legacy_source_root else None

    def _relative(self, source: Path) -> Path:
        if self.source_root is None:
            return Path(source.name)
        source = source.resolve()
        if self.legacy_source_root and source.is_relative_to(self.legacy_source_root):
            relative = source.relative_to(self.legacy_source_root)
        else:
            relative = source.relative_to(self.source_root)
        # Un mismo disco puede contener archivos de ambos layouts, incluso si
        # la configuración local se conserva de una versión anterior.
        if len(relative.parts) >= 4:
            first, second = relative.parts[:2]
            pattern = r"(?:G|GOES[-_]?)\d{2}"
            satellite_first = re.fullmatch(pattern, first, re.IGNORECASE) is not None
            satellite_second = re.fullmatch(pattern, second, re.IGNORECASE) is not None
            if satellite_first and satellite_second:
                raise ValueError(f"Ruta de publicación con dominio y satélite ambiguos: {relative}")
            if satellite_first:
                return publication_relative_path(relative)
            if satellite_second:
                return relative
        if self.source_layout == "dirma":
            return publication_relative_path(relative)
        return relative

    def destination_for(self, source: Path) -> Path:
        relative = self._relative(source)
        if self.flat_latest:
            domain, satellite, product, _ = relative.parts
            return self.destination / flat_latest_filename(domain, satellite, product)
        if len(relative.parts) == 4 and is_latest_image(relative):
            _, satellite, product, _ = relative.parts
            relative = relative.with_name(latest_filename(satellite, product))
        return self.destination / relative

    def latest_publications(self, paths: Iterable[Path]) -> list[LatestPublication]:
        result = {}
        for archive in paths:
            if archive.suffix.lower() != ".png" or is_latest_image(archive) or not archive.is_file():
                continue
            domain, satellite, product, _ = self._relative(archive).parts
            image = self.destination / flat_latest_filename(domain, satellite, product)
            directories = [archive.parent]
            if self.source_root is not None:
                current_directory = product_directory(
                    self.source_root, domain, satellite, product, self.source_layout,
                )
                directories.append(current_directory)
                family, separator, layer = product.partition("__")
                if self.source_layout == "dirma" and family == "GOES_RGB_DIA_NOCHE_DIRMA" and separator:
                    directories.append(current_directory.with_name(f"{current_directory.name}__{layer}"))
            if self.legacy_source_root:
                directories.append(self.legacy_source_root / domain / satellite / product)
            history = tuple(dict.fromkeys(directories))
            result[image] = LatestPublication(
                image, PurePosixPath(domain, satellite, product), newest_archive(archive, history), history,
            )
        return list(result.values())

    @staticmethod
    def _copy(source: Path, target: Path) -> None:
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

    def needs_repair(self, paths: Iterable[Path]) -> bool:
        if self.flat_latest:
            return any(
                not item.is_current() for item in self.latest_publications(paths)
            )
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
        if self.flat_latest:
            publications = self.latest_publications(paths)
            for item in publications:
                if not dry_run and not item.is_current():
                    self._copy(item.archive, item.image)
            return [item.image for item in publications]

        sources = [path for path in paths if path.suffix.lower() == ".png"]
        aliases = {}
        for path in sources:
            if not is_latest_image(path):
                continue
            relative = self._relative(path)
            if len(relative.parts) == 4:
                _, satellite, product, _ = relative.parts
                aliases[path.parent, image_prefix(satellite, product)] = path
            else:
                aliases[path.parent, None] = path
        archives = [path for path in sources if not is_latest_image(path)]
        published = []
        for source in archives:
            target = self.destination_for(source)
            if not dry_run and source.resolve() != target.resolve():
                self._copy(source, target)
            published.append(target)
            relative = self._relative(source)
            if len(relative.parts) == 4:
                _, satellite, product, _ = relative.parts
                series = image_prefix(satellite, product)
            else:
                series = None
            alias = aliases.get((source.parent, series))
            if alias is not None:
                latest = self.destination_for(alias)
                if not dry_run:
                    update_latest_image(target, latest)
                published.append(latest)
        return published
