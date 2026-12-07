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
        container = SimpleNamespace(
            provider=provider, processing_service=processing,
            discovery_service=SimpleNamespace(execute=Mock(return_value=[])),
        )
        Orchestrator(container).run()
        fetch.assert_called_once_with(dry_run=False, latest_only=True)
        processing.execute.assert_called_once_with(
            available_scan_ids=[], domain=None, publish=True, newest_first=True, limit=1,
        )
