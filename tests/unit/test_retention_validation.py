from __future__ import annotations

from pathlib import Path

import pytest

from goes_service.core.config.settings import Settings
from goes_service.core.config.validator import _validate_retention
from goes_service.core.errors import ConfigurationError


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("enabled", "true"),
        ("netcdf_enabled", 1),
        ("output_hours", 0),
        ("netcdf_max_age_hours", -1),
        ("netcdf_scans", 0),
        ("netcdf_scans", "8"),
        ("temp_hours", 1.5),
        ("logs_days", "15"),
    ],
)
def test_rejects_invalid_retention_values(key, value):
    settings = Settings(
        raw={"retention": {key: value}},
        source=Path("/tmp/settings.yaml"),
    )

    with pytest.raises(ConfigurationError, match="retention"):
        _validate_retention(settings)


def test_accepts_operational_retention_values():
    settings = Settings(
        raw={
            "retention": {
                "enabled": True,
                "output_hours": 12,
                "netcdf_enabled": True,
                "netcdf_max_age_hours": 12,
                "netcdf_scans": 8,
                "temp_hours": 6,
                "logs_days": 15,
            }
        },
        source=Path("/tmp/settings.yaml"),
    )

    _validate_retention(settings)
