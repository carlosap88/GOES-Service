from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from goes_service.adapters.providers.native import NativeDownloadProvider
from goes_service.application.orchestrator import Orchestrator
from goes_service.download.config import default_download_config


def test_cancelled_download_skips_level2_and_retention(tmp_path):
    provider = NativeDownloadProvider(default_download_config(tmp_path), level2_enabled=True)
    with (
        patch("goes_service.adapters.providers.native.Downloader") as downloader,
        patch("goes_service.adapters.providers.native.sync_level2") as level2,
        patch.object(provider, "clean_netcdf") as clean,
    ):
        downloader.return_value.run.return_value = 130
        assert provider.fetch() == 130
        level2.assert_not_called()
        clean.assert_not_called()


def test_cancellation_never_discovers_processes_or_publishes(tmp_path):
    provider = NativeDownloadProvider(default_download_config(tmp_path))
    processing = Mock()
    processing._executions.return_value = [{"run_name": "goes_ch13@peru"}]
    processing.required_download_channels.return_value = (13,)
    discovery = Mock()
    container = SimpleNamespace(
        provider=provider, processing_service=processing, discovery_service=discovery
    )
    with patch.object(provider, "fetch", return_value=130), pytest.raises(KeyboardInterrupt):
        Orchestrator(container).run()
    discovery.execute.assert_not_called()
    processing.execute.assert_not_called()
    processing.reconcile_dropbox.assert_not_called()
    processing.restore_publication.assert_not_called()


def test_cli_returns_130_on_interruption(settings, monkeypatch):
    from goes_service.cli import main

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(Orchestrator, "run", interrupted)
    assert main(["--config", str(settings.source), "run"]) == 130
