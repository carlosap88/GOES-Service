from pathlib import Path

import pytest
import yaml

from goes_service.core.config import load_settings
from goes_service.core.errors import ConfigurationError


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    path.write_text(
        yaml.safe_dump(
            data,
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
    )


def _write_settings(
    tmp_path: Path,
    domains: dict[str, dict],
) -> Path:
    """
    Crea una configuración mínima válida usando dominios externos.

    Estructura generada:

    config/
    ├── settings.yaml
    └── domains/
        ├── peru.yaml
        └── ...
    """

    config_dir = tmp_path / "config"
    domains_dir = config_dir / "domains"

    settings_data = {
        "service": {
            "database": str(
                tmp_path / "runtime/goes-service.sqlite3"
            ),
            "lock_file": str(
                tmp_path / "runtime/goes-service.lock"
            ),
        },
        "paths": {
            key: str(tmp_path / key)
            for key in (
                "input",
                "ready",
                "output",
                "cache",
                "temp",
                "state",
                "logs",
                "assets",
            )
        },
        "provider": {
            "type": "noop",
            "input_product": "ABI-L1b-RadF",
            "scan_glob": "**/*.nc",
            "ready_glob": "*.ready",
            "required_channels": [1, 2, 3],
            "strict_complete": True,
        },
        "workflow": {
            "continue_on_product_error": True,
            "max_attempts": 3,
        },
        "products": {
            "truecolor": {
                "enabled": True,
                "plugin": "truecolor",
                "timeout_seconds": 1800,
                "output_subdir": "truecolor",
            }
        },
        "domain_sources": {
            "directory": "./domains",
            "pattern": "*.yaml",
        },
        "retention": {},
    }

    settings_path = config_dir / "settings.yaml"

    _write_yaml(
        settings_path,
        settings_data,
    )

    for domain_name, domain_data in domains.items():
        domain_file = domains_dir / f"{domain_name}.yaml"

        _write_yaml(
            domain_file,
            {
                "name": domain_name,
                **domain_data,
            },
        )

    return settings_path


def test_load_domain_configuration(
    tmp_path: Path,
) -> None:
    settings_path = _write_settings(
        tmp_path,
        {
            "peru": {
                "enabled": True,
                "label": "Perú",
                "extent": {
                    "west": -85,
                    "south": -20,
                    "east": -65,
                    "north": 2,
                },
                "resolution_km": 1.0,
                "products": {
                    "truecolor": {
                        "enabled": True,
                    }
                },
            }
        },
    )

    settings = load_settings(settings_path)

    assert "peru" in settings.domains

    domain = settings.domain("peru")

    assert domain.name == "peru"
    assert domain.label == "Perú"
    assert domain.enabled is True
    assert domain.resolution_km == 1.0

    assert domain.extent.as_tuple() == (
        -85.0,
        -65.0,
        -20.0,
        2.0,
    )

    assert [
        product.name
        for product in domain.enabled_products
    ] == ["truecolor"]


def test_disabled_domain_is_not_returned(
    tmp_path: Path,
) -> None:
    settings_path = _write_settings(
        tmp_path,
        {
            "peru": {
                "enabled": True,
                "extent": {
                    "west": -85,
                    "south": -20,
                    "east": -65,
                    "north": 2,
                },
                "resolution_km": 1.0,
                "products": {
                    "truecolor": True,
                },
            },
            "lima": {
                "enabled": False,
                "extent": {
                    "west": -78,
                    "south": -14,
                    "east": -75,
                    "north": -10,
                },
                "resolution_km": 0.5,
                "products": {
                    "truecolor": True,
                },
            },
        },
    )

    settings = load_settings(settings_path)

    assert set(settings.domains) == {
        "peru",
        "lima",
    }

    enabled_names = {
        domain.name
        for domain in settings.enabled_domains
    }

    assert enabled_names == {"peru"}
    assert settings.domain("lima").enabled is False


def test_invalid_extent_raises_error(
    tmp_path: Path,
) -> None:
    settings_path = _write_settings(
        tmp_path,
        {
            "peru": {
                "enabled": True,
                "extent": {
                    "west": -65,
                    "south": -20,
                    "east": -85,
                    "north": 2,
                },
                "resolution_km": 1.0,
                "products": {
                    "truecolor": True,
                },
            }
        },
    )

    with pytest.raises(
        ConfigurationError,
        match="west debe ser menor que east",
    ):
        load_settings(settings_path)