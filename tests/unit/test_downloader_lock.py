from __future__ import annotations

import logging

from goes_service.download.downloader import Downloader


class BusyLock:
    def acquire(self) -> bool:
        return False


def test_downloader_returns_temporary_failure_when_lock_is_busy():
    downloader = Downloader.__new__(Downloader)
    downloader.lock = BusyLock()
    downloader.logger = logging.getLogger("test.downloader")

    assert downloader.run() == 75
