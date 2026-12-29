from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps

from goes_service.core.atomic import atomic_write_text
from goes_service.core.image_names import archive_observation


class Animator:
    def __init__(self, ffmpeg: str, history_minutes: int | None, max_frames: int, fps: int, max_dimension: int):
        if (
            (history_minutes is not None and history_minutes < 1)
            or max_frames < 2 or fps < 1 or max_dimension < 2
        ):
            raise ValueError("Configuración de animación inválida.")
        self.ffmpeg = ffmpeg
        self.history_minutes = history_minutes
        self.max_frames = max_frames
        self.fps = fps
        self.max_dimension = max_dimension

    def _frames(self, source: Path | tuple[Path, ...], series: str | None = None, *, max_frames: int | None = None) -> list[Path]:
        observed: dict[datetime, tuple[tuple[bool, str], Path]] = {}
        directories = (source,) if isinstance(source, Path) else source
        paths = (path for folder in directories for path in folder.glob("*.png"))
        for path in paths:
            archive = archive_observation(path)
            if archive is None or not path.is_file():
                continue
            prefix, minute, modern = archive
            if series is not None and prefix != series:
                continue
            rank = (modern, path.name)
            if minute not in observed or rank > observed[minute][0]:
                observed[minute] = (rank, path)

        if not observed:
            return []
        ordered = sorted(observed)
        if self.history_minutes is not None:
            cutoff = ordered[-1] - timedelta(minutes=self.history_minutes)
            ordered = [timestamp for timestamp in ordered if timestamp >= cutoff]
        return [observed[timestamp][1] for timestamp in ordered[-(max_frames if max_frames is not None else self.max_frames):]]

    def render(
        self, source: Path | tuple[Path, ...], destination: Path, *, series: str | None = None, max_frames: int | None = None,
    ) -> Path | None:
        frames = self._frames(source, series, max_frames=max_frames)
        if not frames:
            return None

        output = destination / "animation.mp4"
        signature_file = destination / "frames.json"
        signature = json.dumps({
            "frames": [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in frames],
            "fps": self.fps,
            "max_dimension": self.max_dimension,
        })
        if output.is_file() and output.stat().st_size and signature_file.is_file():
            if signature_file.read_text(encoding="utf-8") == signature:
                return output

        with Image.open(frames[-1]) as latest:
            ratio = min(1.0, self.max_dimension / max(latest.size))
            size: tuple[int, int] = (
                max(2, int(latest.width * ratio) // 2 * 2),
                max(2, int(latest.height * ratio) // 2 * 2),
            )

        destination.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="frames-", dir=destination) as temporary:
            folder = Path(temporary)
            playback = frames if len(frames) > 1 else frames * self.fps
            for index, path in enumerate(playback):
                with Image.open(path) as image:
                    frame = ImageOps.pad(image.convert("RGB"), size, Image.Resampling.LANCZOS)
                    frame.save(folder / f"frame-{index:04}.png")

            video = folder / "animation.mp4"
            try:
                subprocess.run(
                    [
                        self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
                        "-framerate", str(self.fps), "-i", str(folder / "frame-%04d.png"),
                        "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "24",
                        "-pix_fmt", "yuv420p", "-threads", "1", "-movflags", "+faststart", str(video),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
            except FileNotFoundError as exc:
                raise OSError(f"No se encontró el ejecutable FFmpeg: {self.ffmpeg}") from exc
            except subprocess.CalledProcessError as exc:
                details = (exc.stderr or "").strip()
                raise OSError(f"FFmpeg terminó con código {exc.returncode}: {details}") from exc
            except subprocess.TimeoutExpired as exc:
                raise OSError("FFmpeg excedió el límite de 180 segundos.") from exc
            if not video.stat().st_size:
                raise OSError("FFmpeg produjo un MP4 vacío.")
            video.replace(output)
        atomic_write_text(signature_file, signature)
        return output
