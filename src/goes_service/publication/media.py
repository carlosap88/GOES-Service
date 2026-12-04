from __future__ import annotations

import logging
from pathlib import Path, PurePosixPath

from goes_service.adapters.publishers.dropbox import GOES_DROPBOX_ROOT, DropboxPublisher
from goes_service.core.config import Settings

from .animation import Animator

log = logging.getLogger(__name__)


def publish_media(
    source: Path, cache: Path, publisher: DropboxPublisher, animator: Animator
) -> dict[str, int]:
    series = sorted(path for path in source.glob("*/*/*/latest.png") if path.is_file())
    report = {"series": len(series), "images": 0, "animations": 0, "unchanged": 0, "errors": 0}
    try:
        publisher.ensure_root()
    except Exception:
        log.exception("No se pudo comprobar o crear la carpeta de publicación GOES en Dropbox.")
        report["errors"] += 1
        return report

    published_images = []
    for image in series:
        relative = PurePosixPath(*image.parent.relative_to(source).parts)
        try:
            changed = publisher.publish(image, relative)
        except Exception:
            report["errors"] += 1
            log.exception("Falló la publicación de la imagen %s.", relative)
            continue
        report["images" if changed else "unchanged"] += 1
        published_images.append((image.parent, relative))

    for folder, relative in published_images:
        try:
            video = animator.render(folder, cache.joinpath(*relative.parts))
            if video:
                changed = publisher.publish(video, relative)
                report["animations" if changed else "unchanged"] += 1
        except Exception:
            report["errors"] += 1
            log.exception("Falló la animación de %s.", relative)

    return report


def run_media(settings: Settings) -> dict[str, int]:
    config = settings.section("publishers")
    dropbox = config.get("dropbox", {})
    filesystem = config.get("filesystem", {})
    if not dropbox.get("enabled"):
        raise ValueError("Active publishers.dropbox.enabled en la configuración.")
    if not filesystem.get("enabled"):
        raise ValueError("Active el publicador local para usar su histórico de PNG.")
    options = settings.section("animation")
    source = settings.resolve_path(filesystem.get("destination", "./data/published"))
    cache = settings.path("cache") / "dropbox-media"
    publisher = DropboxPublisher.from_credentials(
        settings.resolve_path(dropbox.get("credentials_file", "secrets/dropbox.credentials.json")),
        dropbox.get("folder", GOES_DROPBOX_ROOT),
    )
    animator = Animator(
        ffmpeg=str(options.get("ffmpeg", "ffmpeg")),
        history_minutes=int(options.get("history_minutes", 120)),
        max_frames=int(options.get("max_frames", 12)),
        fps=int(options.get("fps", 4)),
        max_dimension=int(options.get("max_dimension", 1280)),
    )
    return publish_media(source, cache, publisher, animator)
