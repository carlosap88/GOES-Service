from datetime import datetime, timezone
from pathlib import Path

import pytest

from goes_service.core.provider import Provider
from goes_service.core.scan import Scan


class FakeProvider(Provider):
    """Proveedor mínimo utilizado únicamente para pruebas."""

    def __init__(self) -> None:
        self.validated = False
        self.closed = False

    @property
    def name(self) -> str:
        return "fake"

    def discover(
        self,
        *,
        start_time: datetime,
        end_time: datetime,
        channels: tuple[int, ...],
    ) -> tuple[Scan, ...]:
        return (
            Scan(
                satellite="GOES-19",
                product="ABI-L1b-RadF",
                scan_time=start_time,
                channels=tuple(channels),
            ),
        )

    def download(
        self,
        scan: Scan,
        *,
        destination: Path,
    ) -> Scan:
        files = {
            channel: destination / f"C{channel:02d}.nc"
            for channel in scan.channels
        }

        return scan.with_files(files)

    def validate(self) -> None:
        self.validated = True

    def close(self) -> None:
        self.closed = True


def test_provider_cannot_be_instantiated_directly() -> None:
    with pytest.raises(TypeError):
        Provider()


def test_provider_exposes_name() -> None:
    provider = FakeProvider()

    assert provider.name == "fake"


def test_provider_discovers_scans() -> None:
    provider = FakeProvider()

    start_time = datetime(
        2026,
        7,
        23,
        15,
        30,
        tzinfo=timezone.utc,
    )

    scans = provider.discover(
        start_time=start_time,
        end_time=start_time,
        channels=(1, 2, 3),
    )

    assert len(scans) == 1
    assert scans[0].satellite == "GOES-19"
    assert scans[0].channels == (1, 2, 3)
    assert not scans[0].is_complete


def test_provider_download_returns_complete_scan(
    tmp_path: Path,
) -> None:
    provider = FakeProvider()

    scan = Scan(
        satellite="GOES-19",
        product="ABI-L1b-RadF",
        scan_time=datetime.now(timezone.utc),
        channels=(1, 2, 3),
    )

    downloaded = provider.download(
        scan,
        destination=tmp_path,
    )

    assert downloaded.is_complete
    assert downloaded.available_channels == (1, 2, 3)
    assert downloaded.file_for_channel(1) == tmp_path / "C01.nc"


def test_provider_context_manager_validates_and_closes() -> None:
    provider = FakeProvider()

    assert not provider.validated
    assert not provider.closed

    with provider as active_provider:
        assert active_provider is provider
        assert provider.validated
        assert not provider.closed

    assert provider.closed

