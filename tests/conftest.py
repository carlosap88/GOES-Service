import pytest
import yaml

from goes_service.core.config import load_settings


@pytest.fixture
def settings(tmp_path):
    data = {
        "service": {
            "database": str(tmp_path / "runtime/db.sqlite3"),
            "lock_file": str(tmp_path / "runtime/lock"),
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
            "manifest": {
                "enabled": True,
                "plugin": "manifest",
                "output_subdir": "manifest",
            }
        },
        "retention": {},
    }

    path = tmp_path / "config/settings.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, sort_keys=False),
        encoding="utf-8",
    )

    return load_settings(path)


def create_scan(settings, scan_id="20262022110203"):
    ready = settings.path("ready")
    ready.mkdir(parents=True, exist_ok=True)

    marker = ready / f"G19_{scan_id}.ready"
    marker.write_text(
        (
            "satellite=G19\n"
            f"scan_id={scan_id}\n"
            "product=ABI-L1b-RadF\n"
            "scan_utc=2026-07-21T21:10:20+00:00\n"
        ),
        encoding="utf-8",
    )

    for channel in (1, 2, 3):
        folder = (
            settings.path("input")
            / "G19"
            / "ABI-L1b-RadF"
            / f"B{channel:02d}"
        )
        folder.mkdir(parents=True, exist_ok=True)

        filename = (
            f"OR_ABI-L1b-RadF-M6C{channel:02d}"
            f"_G19_s{scan_id}_e.nc"
        )
        (folder / filename).write_bytes(f"c{channel}".encode())

    return marker
