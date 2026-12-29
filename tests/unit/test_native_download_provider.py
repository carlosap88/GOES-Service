from unittest.mock import Mock, patch

from goes_service.adapters.providers.native import NativeDownloadProvider
from goes_service.download.config import default_download_config


def test_dry_run_does_not_start_downloader(tmp_path):
    config = default_download_config(tmp_path)
    provider = NativeDownloadProvider(config)

    with patch(
        "goes_service.adapters.providers.native.Downloader"
    ) as downloader:
        assert provider.fetch(dry_run=True) == 0
        downloader.assert_not_called()


def test_fetch_executes_native_downloader(tmp_path):
    config = default_download_config(tmp_path)
    logger = Mock()
    provider = NativeDownloadProvider(config, logger=logger)

    with patch(
        "goes_service.adapters.providers.native.Downloader"
    ) as downloader:
        downloader.return_value.run.return_value = 0
        assert provider.fetch() == 0
        downloader.assert_called_once_with(
            config=config,
            logger=logger,
        )
        downloader.return_value.run.assert_called_once_with()


def test_historical_discovery_chooses_nearest_complete_scan_across_hours(tmp_path):
    from dataclasses import replace
    from datetime import datetime, timezone
    from goes_service.download.scanner import ScanFinder

    config = replace(default_download_config(tmp_path), channels=(1, 2))
    s3 = Mock()
    s3.build_prefix.side_effect = lambda hour: hour.strftime("%H")
    s3.list_nc_files.side_effect = lambda bucket, hour: [
        {"Key": f"OR_ABI-L1b-RadF-M6C{channel:02d}_G19_s{scan}_e{scan}_c{scan}.nc"}
        for scan, channels in (
            [("20263392355000", (1, 2))] if hour == "23" else [
                ("20263400000000", (1,)),
                ("20263400002000", (1, 2)),
                ("20263400009000", (1, 2)),
            ]
        )
        for channel in channels
    ]
    finder = ScanFinder(config, s3, Mock())
    target = datetime(2026, 12, 6, 0, 1, tzinfo=timezone.utc)
    _, scans = finder.select_available_satellite(target, historical=True)
    assert [scan.scan_id for scan in scans] == ["20263400002000"]
    assert [call.args[1] for call in s3.list_nc_files.call_args_list] == ["23", "00"]


def test_live_download_limits_fetch_to_the_newest_complete_scan(tmp_path):
    config = default_download_config(tmp_path)
    provider = NativeDownloadProvider(config)

    with patch("goes_service.adapters.providers.native.Downloader") as downloader:
        downloader.return_value.run.return_value = 0
        assert provider.fetch(latest_only=True) == 0
        effective = downloader.call_args.kwargs["config"]
        assert effective.max_scans_per_run == 1
        assert effective.channels == config.channels
        assert provider.config == config


def test_done_marker_does_not_hide_missing_netcdf(tmp_path):
    from types import SimpleNamespace

    from goes_service.download.downloader import Downloader

    config = default_download_config(tmp_path)
    scan = SimpleNamespace(satellite=SimpleNamespace(code="G19"), scan_id="20263401100210")
    ready = tmp_path / "scan.ready"
    ready.touch()
    done = config.state_dir / "DONE" / f"G19_{scan.scan_id}.state"
    done.parent.mkdir(parents=True, exist_ok=True)
    done.touch()
    storage = Mock()
    storage.get_ready_path.return_value = ready
    storage.scan_is_complete_locally.return_value = False
    downloader = SimpleNamespace(config=config, storage=storage)
    assert not Downloader._is_scan_ready(downloader, scan)
    storage.scan_is_complete_locally.return_value = True
    assert Downloader._is_scan_ready(downloader, scan)


def test_live_orchestrator_reloads_configuration_after_one_scan(tmp_path):
    from types import SimpleNamespace

    from goes_service.application.orchestrator import Orchestrator

    provider = NativeDownloadProvider(default_download_config(tmp_path))
    with patch.object(provider, "fetch") as fetch:
        processing = Mock()
        processing.execute.return_value = []
        processing._executions.return_value = [{"run_name": "goes_ch13@vraem"}]
        processing.required_download_channels.return_value = (13,)
        container = SimpleNamespace(
            provider=provider, processing_service=processing,
            discovery_service=SimpleNamespace(execute=Mock(return_value=[])),
        )
        Orchestrator(container).run()
        fetch.assert_called_once_with(dry_run=False, latest_only=True, channels=(13,))
        container.discovery_service.execute.assert_called_once_with(persist=True, channels=(13,))
        processing.execute.assert_called_once_with(
            available_scan_ids=[], domain=None, publish=True, newest_first=True, limit=1,
            executions=processing._executions.return_value,
        )


def test_no_active_products_skips_noaa_and_keeps_retention(tmp_path):
    from types import SimpleNamespace

    from goes_service.application.orchestrator import Orchestrator

    provider = NativeDownloadProvider(default_download_config(tmp_path))
    processing = Mock()
    processing._executions.return_value = []
    discovery = Mock()
    container = SimpleNamespace(provider=provider, processing_service=processing, discovery_service=discovery)
    with patch.object(provider, "fetch") as fetch, patch.object(provider, "clean_netcdf") as clean:
        assert Orchestrator(container).run() == ([], [])
        fetch.assert_not_called()
        clean.assert_called_once_with()
        discovery.execute.assert_not_called()


def test_metadata_only_scan_has_no_objects_to_download(tmp_path):
    from dataclasses import replace
    from datetime import datetime, timezone

    from goes_service.download.scanner import ScanFinder

    config = replace(default_download_config(tmp_path), channels=(), metadata_only=True)
    config.validate()
    finder = ScanFinder(config, Mock(), Mock())
    scan_id = "20263410000000"
    satellite = config.satellites[0]
    objects = [{"Key": f"OR_ABI-L1b-RadF-M6C13_{satellite.code}_s{scan_id}_e{scan_id}_c{scan_id}.nc"}]
    grouped = finder.group_files_by_scan(objects, satellite)
    scan, = finder.find_valid_scans(grouped, satellite, datetime(2026, 12, 7, tzinfo=timezone.utc))
    assert scan.scan_id == scan_id
    assert scan.files == {}


def test_active_channel_plan_unifies_products_across_domains(tmp_path):
    from goes_service.application.services import ProcessingService
    from goes_service.products.registry import ProductRegistry

    service = ProcessingService(
        Mock(), Mock(), ProductRegistry(tmp_path, tmp_path),
        {"single_channel": {}, "simple_water_vapor": {}}, Mock(), Mock(),
    )
    requests = [
        {"plugin_name": name, "product_name": name, "overrides": overrides}
        for name, overrides in (
            ("single_channel", {"channel": 13}),
            ("single_channel", {"channel": 13}),
            ("simple_water_vapor", {}),
            ("rgb_day_night", {}),
            ("geocolor_cira", {}),
        )
    ]
    configured = tuple(range(1, 17))
    assert service.required_download_channels(requests, configured) == (1, 2, 3, 7, 8, 10, 13)
    assert service.required_download_channels(requests[-1:], configured) == ()


def test_level2_retention_works_without_network_acquisition(tmp_path):
    from dataclasses import replace
    from datetime import datetime, timezone

    from goes_service.download.auxiliary import clean_level2

    config = replace(default_download_config(tmp_path), netcdf_max_age_hours=12)
    root = config.input_dir / "G19" / "GLM-L2-LCFA"
    old = root / "2026/340/11/OR_GLM-L2-LCFA_G19_s20263401100000_e20263401100000_c20263401100000.nc"
    recent = root / "2026/340/13/OR_GLM-L2-LCFA_G19_s20263401300000_e20263401300000_c20263401300000.nc"
    unrelated = old.with_name(old.name.replace("OR_GLM-L2-LCFA", "custom"))
    for path in (old, recent, unrelated):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    now = datetime(2026, 12, 7, tzinfo=timezone.utc)
    assert clean_level2(config, now, Mock()) == 1
    assert not old.exists()
    assert recent.exists() and unrelated.exists()


def test_lock_contention_skips_level2_sync_and_retention(tmp_path):
    provider = NativeDownloadProvider(
        default_download_config(tmp_path),
        level2_enabled=True,
    )
    with (
        patch("goes_service.adapters.providers.native.Downloader") as downloader,
        patch("goes_service.adapters.providers.native.sync_level2") as sync_level2,
        patch.object(provider, "clean_netcdf") as clean,
    ):
        downloader.return_value.run.return_value = 75
        assert provider.fetch() == 75
        sync_level2.assert_not_called()
        clean.assert_not_called()


def test_historical_query_does_not_sync_or_clean_level2(tmp_path):
    from datetime import datetime, timezone

    provider = NativeDownloadProvider(
        default_download_config(tmp_path),
        level2_enabled=True,
    )
    requested_at = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
    with (
        patch("goes_service.adapters.providers.native.Downloader") as downloader,
        patch("goes_service.adapters.providers.native.sync_level2") as sync_level2,
        patch.object(provider, "clean_netcdf") as clean,
    ):
        downloader.return_value.run.return_value = 0
        assert provider.fetch(at=requested_at) == 0
        downloader.return_value.run.assert_called_once_with(at=requested_at)
        sync_level2.assert_not_called()
        clean.assert_not_called()


def test_retention_skips_when_downloader_lock_is_busy(tmp_path):
    from goes_service.core.errors import LockError

    provider = NativeDownloadProvider(default_download_config(tmp_path))
    with (
        patch("goes_service.adapters.providers.native.ProcessLock", side_effect=LockError("busy")),
        patch("goes_service.adapters.providers.native.NetcdfRetentionCleaner") as cleaner,
        patch("goes_service.adapters.providers.native.clean_level2") as clean_level2,
    ):
        provider.clean_netcdf()
        cleaner.assert_not_called()
        clean_level2.assert_not_called()


def test_level2_sync_skips_when_noaa_lock_is_busy(tmp_path):
    from goes_service.core.errors import LockError

    provider = NativeDownloadProvider(
        default_download_config(tmp_path),
        level2_enabled=True,
    )
    with (
        patch("goes_service.adapters.providers.native.Downloader") as downloader,
        patch("goes_service.adapters.providers.native.ProcessLock", side_effect=LockError("busy")),
        patch("goes_service.adapters.providers.native.sync_level2") as sync_level2,
        patch.object(provider, "clean_netcdf") as clean,
    ):
        downloader.return_value.run.return_value = 0
        assert provider.fetch() == 75
        sync_level2.assert_not_called()
        clean.assert_not_called()
