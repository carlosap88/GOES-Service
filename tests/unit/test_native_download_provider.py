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
