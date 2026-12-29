from __future__ import annotations

from pathlib import Path

import pytest

from goes_service.core.config.settings import Settings
from goes_service.core.config.validator import _validate_publishers
from goes_service.core.errors import ConfigurationError


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("enabled", "true"),
        ("prune_inactive", 1),
        ("webp_lossless", "false"),
        ("image_format", "jpeg"),
        ("webp_quality", 0),
        ("webp_quality", 101),
        ("webp_quality", "85"),
        ("webp_quality", True),
    ],
)
def test_rejects_invalid_dropbox_publication_settings(key, value):
    settings = Settings(
        raw={"publishers": {"dropbox": {key: value}}},
        source=Path("/tmp/settings.yaml"),
    )

    with pytest.raises(ConfigurationError, match="publishers.dropbox"):
        _validate_publishers(settings)


def test_accepts_lossy_webp_quality_85_and_lossless_rollback():
    settings = Settings(
        raw={
            "publishers": {
                "dropbox": {
                    "enabled": True,
                    "image_format": "webp",
                    "webp_lossless": False,
                    "webp_quality": 85,
                }
            }
        },
        source=Path("/tmp/settings.yaml"),
    )

    _validate_publishers(settings)

    settings = Settings(
        raw={
            "publishers": {
                "dropbox": {
                    "enabled": True,
                    "image_format": "webp",
                    "webp_lossless": True,
                    "webp_quality": 85,
                }
            }
        },
        source=Path("/tmp/settings.yaml"),
    )

    _validate_publishers(settings)


def test_accepts_default_png_publication_settings():
    settings = Settings(
        raw={"publishers": {"dropbox": {"enabled": False}}},
        source=Path("/tmp/settings.yaml"),
    )

    _validate_publishers(settings)
