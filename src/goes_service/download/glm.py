"""Optional vendor CSPP Geo gridding for one complete minute of GLM LCFA."""
from datetime import timedelta
from pathlib import Path
import logging
import subprocess
from tempfile import TemporaryDirectory

from .auxiliary import FED_STREAM, level2_identity


def grid_latest_minute(config, satellite, start, end, logger: logging.Logger) -> bool:
    base = config.input_dir.resolve() / satellite.code
    root = base / FED_STREAM
    if root.resolve() != root:
        logger.error("GLM: ruta de grilla no válida")
        return False
    # An externally produced CSPP grid can be supplied without a local installation.
    if not config.glm_gridding_script:
        for path in root.glob("*/*/*/*.nc"):
            identity = level2_identity(path.name, FED_STREAM, satellite.code)
            if (identity and start <= identity[0] < identity[1] <= end
                    and identity[1] - identity[0] == timedelta(minutes=1)
                    and not path.is_symlink() and path.resolve().is_relative_to(root)
                    and path.is_file() and path.stat().st_size > 0):
                return True
        logger.warning("GLM FED: instale CSPP Geo Gridded GLM v1.1 y configure "
                       "provider.glm_gridding_script o aporte grillas CSPP locales")
        return False

    source = base / "GLM-L2-LCFA"
    if source.resolve() != source:
        return False
    candidates = {}
    for path in source.glob("*/*/*/*.nc"):
        identity = level2_identity(path.name, "GLM-L2-LCFA", satellite.code)
        if (not identity or path.is_symlink() or not path.resolve().is_relative_to(source)
                or not path.is_file() or not path.stat().st_size):
            continue
        observed, ended, created = identity
        minute = observed.replace(second=0, microsecond=0)
        if not start <= minute or minute + timedelta(minutes=1) > end:
            continue
        offset = (observed - minute).total_seconds()
        slot = round(offset / 20)
        # Each LCFA granule covers twenty seconds (end is usually 19.9 s).
        if slot not in (0, 1, 2) or abs(offset - slot * 20) > 0.3:
            continue
        if abs((ended - observed).total_seconds() - 20) > 0.4:
            continue
        group = candidates.setdefault(minute, {})
        if slot not in group or created > group[slot][0]:
            group[slot] = (created, path)

    for minute, group in sorted(candidates.items(), reverse=True):
        if set(group) != {0, 1, 2}:
            continue
        destination = root / minute.strftime("%Y/%j/%H")
        if destination.resolve() != destination:
            return False
        destination.mkdir(parents=True, exist_ok=True)
        for existing in destination.glob("*.nc"):
            identity = level2_identity(existing.name, FED_STREAM, satellite.code)
            if (identity and identity[:2] == (minute, minute + timedelta(minutes=1))
                    and not existing.is_symlink() and existing.stat().st_size > 0):
                return True
        try:
            # No shell interpolation; only local, operator-configured trusted script.
            with TemporaryDirectory(prefix=".glm-", dir=destination) as work:
                script = Path(config.glm_gridding_script)
                if not script.is_absolute() or not script.is_file():
                    raise ValueError("glm_gridding_script requiere la ruta al ejecutable CSPP")
                subprocess.run([str(script), *[str(group[i][1]) for i in range(3)]],
                               cwd=work, timeout=240, check=True)
                outputs = []
                for path in Path(work).rglob("*.nc"):
                    identity = level2_identity(path.name, FED_STREAM, satellite.code)
                    if (identity and identity[:2] == (minute, minute + timedelta(minutes=1))
                            and not path.is_symlink() and path.resolve().is_relative_to(Path(work))
                            and path.stat().st_size):
                        outputs.append((identity[2], path))
                if not outputs:
                    raise ValueError("CSPP no generó una grilla Full Disk de ese minuto")
                _, path = max(outputs)
                # Validate before exposing the file to normal discovery.
                from netCDF4 import Dataset
                with Dataset(path) as ds:
                    if "flash_extent_density" not in ds.variables or "goes_imager_projection" not in ds.variables:
                        raise ValueError("NetCDF CSPP sin FED o navegación")
                path.replace(destination / path.name)
                logger.info("GLM FED | minuto completo %s | CSPP Geo", minute.isoformat())
                return True
        except (OSError, ValueError, subprocess.SubprocessError):
            logger.exception("GLM FED: generación CSPP fallida")
            return False

    logger.warning("GLM FED: no hay un minuto LCFA completo; no se crea una grilla parcial")
    return False
