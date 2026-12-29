from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Iterable

from goes_service.adapters.publishers.filesystem import LatestPublication
from goes_service.core.config import Settings
from goes_service.core.image_names import image_prefix
from goes_service.products.common.output_paths import is_latest_image, latest_images_by_series

from .animation import Animator

if TYPE_CHECKING:
    from goes_service.adapters.publishers.dropbox import DropboxPublisher

log = logging.getLogger(__name__)


def publish_media(
    source: Path, cache: Path, publisher: DropboxPublisher | None, animator: Animator,
    *, images: Iterable[Path] | None = None, animation_frames=None,
) -> dict[str, int]:
    candidates = latest_images_by_series(source) if images is None else images
    series = sorted({path for path in candidates if is_latest_image(path) and path.is_file()})
    items = [
        (image, PurePosixPath(*image.parent.relative_to(source).parts), image.parent)
        for image in series
    ]
    return _publish_series(items, cache, publisher, animator, animation_frames)


def _publish_series(items, cache: Path, publisher: DropboxPublisher | None, animator: Animator, animation_frames=None) -> dict[str, int]:
    report = {"series": len(items), "images": 0, "animations": 0, "unchanged": 0, "errors": 0}
    if not items and publisher is not None:
        try:
            publisher.ensure_root()
        except Exception:
            log.exception("No se pudo comprobar o crear la carpeta de publicación GOES en Dropbox.")
            report["errors"] += 1
        return report

    if publisher is not None:
        for image, relative, _ in items:
            try:
                changed = publisher.publish(image, relative)
            except Exception:
                report["errors"] += 1
                log.exception("Falló la publicación de la imagen %s.", relative)
            else:
                report["images" if changed else "unchanged"] += 1

    for _, relative, history in items:
        try:
            domain, satellite, product = relative.parts
            frame_options = {}
            if animation_frames is not None:
                family = re.sub(r"^GOES_BANDS_C\d{2}(?=__|$)", "GOES_BANDS", product)
                count = animation_frames.get((domain, family), 10)
                if count == 0:
                    continue
                frame_options["max_frames"] = count
            video = animator.render(
                history, cache.joinpath(*relative.parts), series=image_prefix(satellite, product), **frame_options,
            )
        except Exception:
            report["errors"] += 1
            log.exception("Falló la generación del MP4 de %s.", relative)
            continue
        if video is None:
            log.info("Animación pendiente de PNG históricos para %s.", relative)
            continue
        log.info("MP4 local de %s: %s", relative, video)
        if publisher is None:
            continue
        try:
            changed = publisher.publish(video, relative)
        except Exception:
            report["errors"] += 1
            log.exception("Falló la subida a Dropbox. El MP4 se conserva en %s.", video)
        else:
            report["animations" if changed else "unchanged"] += 1

    return report


@dataclass
class MediaPublication:
    source: Path
    cache: Path
    publisher: DropboxPublisher | None
    animator: Animator
    animation_frames: dict[tuple[str, str], int] | None = field(default=None)
    prune_inactive: bool = False

    def ensure_structure(self) -> None:
        if self.publisher is None:
            return
        domains = {domain for domain, _ in self.animation_frames or {}}
        try:
            self.publisher.ensure_structure(domains)
        except Exception:
            log.exception("No se pudo preparar la estructura de carpetas GOES en Dropbox.")
        else:
            log.info("Dropbox GOES | carpetas verificadas en %s", self.publisher.root)

    def publish(self, images: Iterable[Path] | None = None) -> dict[str, int]:
        report = publish_media(self.source, self.cache, self.publisher, self.animator, images=images, animation_frames=self.animation_frames)
        return self._log_report(report)

    def publish_flat(self, publications: Iterable[LatestPublication]) -> dict[str, int]:
        items = []
        errors = 0
        for item in publications:
            if item.is_current():
                items.append((item.image, item.series, item.history))
            else:
                errors += 1
                log.warning("Dropbox GOES | copia vigente pendiente para %s | archivo=%s",
                            item.series, item.archive)
        report = _publish_series(items, self.cache, self.publisher, self.animator, self.animation_frames)
        report["errors"] += errors
        return self._log_report(report)

    @staticmethod
    def _log_report(report: dict[str, int]) -> dict[str, int]:
        log.info(
            "Dropbox GOES | series=%d | PNG=%d | MP4=%d | sin cambios=%d | errores=%d",
            report["series"], report["images"], report["animations"],
            report["unchanged"], report["errors"],
        )
        return report


    def reconcile(self, active: set[tuple[str, str]], attempted: set[Path]) -> dict[str, int]:
        """Retry active series directly from the published local mirror."""
        pending = []
        for image in latest_images_by_series(self.source):
            if image in attempted:
                continue
            domain = image.parent.parent.parent.name.upper()
            product = image.parent.name.upper()
            family, separator, layer = product.partition("__")
            requested = (
                f"GOES_BANDS{separator}{layer}" if re.fullmatch(r"GOES_BANDS_C\d{2}", family)
                else product
            )
            if (domain, requested) in active:
                pending.append(image)
        if pending:
            return self.publish(pending)
        elif not attempted:
            log.warning("Dropbox GOES | no hay PNG vigentes de solicitudes activas en %s", self.source)
        return {"series": 0, "images": 0, "animations": 0, "unchanged": 0, "errors": 0}


def build_media_publisher(settings: Settings) -> MediaPublication:
    config = settings.section("publishers")
    dropbox = config.get("dropbox", {})
    filesystem = config.get("filesystem", {})
    if filesystem.get("enabled") is not True:
        raise ValueError("Active el publicador local para usar su histórico de PNG.")
    options = settings.section("animation")
    source = settings.resolve_path(filesystem.get("destination", "./data/published"))
    destination = source / "Animacion"
    publisher = None
    if dropbox.get("enabled") is True:
        try:
            from goes_service.adapters.publishers.dropbox import GOES_DROPBOX_ROOT, DropboxPublisher

            publisher = DropboxPublisher.from_credentials(
                settings.resolve_path(dropbox.get("credentials_file", "secrets/dropbox.credentials.json")),
                dropbox.get("folder", GOES_DROPBOX_ROOT),
                image_format=str(dropbox.get("image_format", "webp")),
                webp_lossless=dropbox.get("webp_lossless", False),
                webp_quality=dropbox.get("webp_quality", 85),
            )
        except (ImportError, OSError, ValueError, KeyError):
            log.exception("Dropbox no pudo iniciarse. Se generarán los MP4 locales.")
    animator = Animator(
        ffmpeg=str(options.get("ffmpeg", "ffmpeg")),
        history_minutes=None,
        max_frames=10,
        fps=int(options.get("fps", 4)),
        max_dimension=int(options.get("max_dimension", 1600)),
    )
    return MediaPublication(
        source, destination, publisher, animator,
        prune_inactive=settings.section("google_sheets").get("enabled") is True
        and dropbox.get("prune_inactive", True) is True,
    )


