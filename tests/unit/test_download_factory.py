from goes_service.application.download_factory import (
    build_native_download_provider,
)


def test_build_native_download_provider(tmp_path):
    settings = {
        "paths": {
            "storage": str(tmp_path),
            "input": str(tmp_path / "Input" / "GOES"),
            "ready": str(tmp_path / "State" / "GOES" / "ready"),
            "state": str(tmp_path / "State" / "GOES"),
            "logs": str(tmp_path / "Logs"),
        },
        "provider": {
            "type": "native_noaa",
            "product": "ABI-L1b-RadF",
            "channels": [1, 2, 3],
            "satellites": [
                {
                    "name": "GOES-19",
                    "code": "G19",
                    "bucket": "noaa-goes19",
                }
            ],
        },
        "retention": {
            "netcdf_scans": 6,
        },
    }

    provider = build_native_download_provider(settings)

    assert provider.config.product == "ABI-L1b-RadF"
    assert provider.config.channels == (1, 2, 3)
    assert provider.config.satellites[0].code == "G19"
    assert provider.config.netcdf_retention_scans == 6


def test_global_retention_switch_disables_netcdf_cleanup(tmp_path):
    settings = {
        "paths": {
            "storage": str(tmp_path),
            "input": str(tmp_path / "Input" / "GOES"),
            "ready": str(tmp_path / "State" / "GOES" / "ready"),
            "state": str(tmp_path / "State" / "GOES"),
            "logs": str(tmp_path / "Logs"),
        },
        "provider": {
            "type": "native_noaa",
            "product": "ABI-L1b-RadF",
            "channels": [1],
            "satellites": [
                {
                    "name": "GOES-19",
                    "code": "G19",
                    "bucket": "noaa-goes19",
                }
            ],
        },
        "retention": {
            "enabled": False,
            "netcdf_enabled": True,
        },
    }

    provider = build_native_download_provider(settings)

    assert provider.config.netcdf_retention_enabled is False
