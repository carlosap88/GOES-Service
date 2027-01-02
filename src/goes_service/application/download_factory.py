from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from goes_service.adapters.providers.native import NativeDownloadProvider
from goes_service.core.config import Settings
from goes_service.download.config import DownloadConfig
from goes_service.download.models import Satellite


class NativeDownloadConfigurationError(ValueError):
    """Configuración inválida del proveedor NOAA nativo."""


SettingsInput = Settings | Mapping[str, Any]


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise NativeDownloadConfigurationError(
            f"{name} debe ser un objeto YAML."
        )
    return value


def _text(
    mapping: Mapping[str, Any],
    key: str,
    section: str,
) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise NativeDownloadConfigurationError(
            f"{section}.{key} debe ser un texto no vacío."
        )
    return value.strip()


def _optional_path(
    value: Any,
    default: Path,
    project_root: Path,
) -> Path:
    if value is None or str(value).strip() == "":
        return default

    path = Path(str(value)).expanduser()
    if path.is_absolute():
        return path

    return (project_root / path).resolve()


def _resolve_runtime_context(
    settings: SettingsInput,
) -> tuple[
    Mapping[str, Any],
    Mapping[str, Any],
    Path,
    Path,
    Path,
    Path,
    Path,
]:
    """Normaliza Settings de producción o diccionario usado por pruebas."""

    if isinstance(settings, Settings):
        provider = _mapping(settings.section("provider"), "provider")
        paths = _mapping(settings.section("paths"), "paths")
        project_root = settings.project_root

        return (
            provider,
            paths,
            project_root,
            settings.path("input"),
            settings.path("ready"),
            settings.path("state"),
            settings.path("logs"),
        )

    root = _mapping(settings, "settings")
    provider = _mapping(root.get("provider"), "provider")
    paths = _mapping(root.get("paths"), "paths")

    project_root = Path.cwd()
    input_dir = Path(_text(paths, "input", "paths")).expanduser()
    ready_dir = Path(_text(paths, "ready", "paths")).expanduser()
    state_dir = Path(
        paths.get("state", ready_dir.parent)
    ).expanduser()
    log_dir = Path(
        paths.get("logs", "logs")
    ).expanduser()

    return (
        provider,
        paths,
        project_root,
        input_dir,
        ready_dir,
        state_dir,
        log_dir,
    )


def build_native_download_provider(
    settings: SettingsInput,
) -> NativeDownloadProvider:
    """Construye el proveedor NOAA nativo desde Settings o un diccionario."""

    (
        provider,
        paths,
        project_root,
        input_dir,
        ready_dir,
        state_dir,
        log_dir,
    ) = _resolve_runtime_context(settings)

    if str(provider.get("type", "")).strip().lower() != "native_noaa":
        raise NativeDownloadConfigurationError(
            "provider.type debe ser 'native_noaa'."
        )

    raw_channels = provider.get(
        "channels",
        provider.get("required_channels"),
    )
    if not isinstance(raw_channels, (list, tuple)) or not raw_channels:
        raise NativeDownloadConfigurationError(
            "provider.channels o provider.required_channels "
            "debe ser una lista no vacía."
        )

    try:
        channels = tuple(int(value) for value in raw_channels)
    except (TypeError, ValueError) as error:
        raise NativeDownloadConfigurationError(
            "Los canales del proveedor solo admiten números enteros."
        ) from error

    raw_satellites = provider.get("satellites")
    if not isinstance(raw_satellites, list) or not raw_satellites:
        raise NativeDownloadConfigurationError(
            "provider.satellites debe contener al menos un satélite."
        )

    satellites_list: list[Satellite] = []

    for index, raw_satellite in enumerate(raw_satellites):
        section = f"provider.satellites[{index}]"
        satellite = _mapping(raw_satellite, section)

        name = satellite.get("name", satellite.get("satellite"))
        code = satellite.get("code")
        bucket = satellite.get("bucket")

        if not isinstance(name, str) or not name.strip():
            raise NativeDownloadConfigurationError(
                f"{section}.name debe ser un texto no vacío."
            )

        if not isinstance(code, str) or not code.strip():
            raise NativeDownloadConfigurationError(
                f"{section}.code debe ser un texto no vacío."
            )

        if not isinstance(bucket, str) or not bucket.strip():
            raise NativeDownloadConfigurationError(
                f"{section}.bucket debe ser un texto no vacío."
            )

        satellites_list.append(
            Satellite(
                name=name.strip(),
                code=code.strip(),
                bucket=bucket.strip(),
            )
        )

    if isinstance(settings, Settings):
        storage_value = provider.get("storage_dir")
        retention = _mapping(settings.section("retention"), "retention")
    else:
        storage_value = paths.get(
            "storage",
            provider.get("storage_dir"),
        )
        root = _mapping(settings, "settings")
        retention = _mapping(root.get("retention", {}), "retention")

    storage_dir = _optional_path(
        storage_value,
        input_dir.parent,
        project_root,
    )

    lock_file = _optional_path(
        provider.get("lock_file"),
        state_dir / "goes-downloader.lock",
        project_root,
    )

    retention_enabled = retention.get("enabled", True)
    netcdf_enabled = retention.get("netcdf_enabled", True)
    if not isinstance(retention_enabled, bool):
        raise NativeDownloadConfigurationError("retention.enabled debe ser true o false.")
    if not isinstance(netcdf_enabled, bool):
        raise NativeDownloadConfigurationError("retention.netcdf_enabled debe ser true o false.")
    netcdf_enabled = retention_enabled and netcdf_enabled

    config = DownloadConfig(
        product=str(provider.get("product", "ABI-L1b-RadF")).strip(),
        channels=channels,
        satellites=tuple(satellites_list),
        storage_dir=storage_dir,
        input_dir=input_dir,
        log_dir=log_dir,
        state_dir=state_dir,
        ready_dir=ready_dir,
        lock_file=lock_file,
        hours_back=int(provider.get("hours_back", 3)),
        max_scans_per_run=int(
            provider.get("max_scans_per_run", 18)
        ),
        require_complete_scan=bool(
            provider.get(
                "require_complete_scan",
                provider.get("strict_complete", True),
            )
        ),
        future_tolerance_minutes=int(
            provider.get("future_tolerance_minutes", 5)
        ),
        connect_timeout=int(
            provider.get(
                "connect_timeout",
                provider.get("timeout_seconds", 20),
            )
        ),
        read_timeout=int(provider.get("read_timeout", 180)),
        max_retries=int(
            provider.get(
                "max_retries",
                provider.get("retries", 5),
            )
        ),
        glm_gridding_script=(Path(str(provider["glm_gridding_script"])).expanduser().resolve()
                             if provider.get("glm_gridding_script") else None),
        netcdf_retention_enabled=netcdf_enabled,
        netcdf_max_age_hours=retention.get("netcdf_max_age_hours", 12),
        netcdf_retention_scans=int(
            retention.get("netcdf_scans", 8)
        ),
    )

    config.validate()
    config.ensure_directories()

    level2_enabled = provider.get("level2_enabled", False)
    if not isinstance(level2_enabled, bool):
        raise NativeDownloadConfigurationError("provider.level2_enabled debe ser true o false.")

    return NativeDownloadProvider(config, level2_enabled=level2_enabled)
