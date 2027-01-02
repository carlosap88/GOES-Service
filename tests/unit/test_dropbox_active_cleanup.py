from pathlib import PurePosixPath
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from dropbox import files
from goes_service.adapters.publishers.dropbox import DropboxPublisher, GOES_DROPBOX_ROOT


def entry(kind, relative):
    return Mock(spec=kind, path_lower=f"{GOES_DROPBOX_ROOT.lower()}/{relative}")


def test_prunes_only_inactive_paths_and_preserves_active_images():
    client = Mock()
    publisher = DropboxPublisher(client)
    publisher.ensure_root = Mock()
    client.files_list_folder.return_value = SimpleNamespace(
        entries=[
            entry(files.FolderMetadata, "peru"),
            entry(files.FolderMetadata, "peru/animaciones"),
            entry(files.FolderMetadata, "inactivo"),
            entry(files.FileMetadata, "peru/g19_ch13_latest.png"),
            entry(files.FileMetadata, "inactivo/g19_ch13_latest.png"),
            entry(files.FileMetadata, "inactivo/notas.txt"),
            entry(files.FileMetadata, "inactivo/backup/g19_ch13_latest.png"),
            entry(files.FileMetadata, "inactivo/goes19_ch13_latest.webp"),
            entry(files.FileMetadata, "inactivo/inactivo_ch13_goes19_latest.png"),
            entry(files.FileMetadata, "peru/peru_ch13_goes19_latest.png"),
            entry(files.FileMetadata, "peru/g19_ch08_20261230T1800Z.png"),
            entry(files.FileMetadata, "peru/animaciones/g19_ch13_peru.mp4"),
        ],
        has_more=True, cursor="next",
    )
    client.files_list_folder_continue.return_value = SimpleNamespace(
        entries=[entry(files.FileMetadata, "peru/g19_ch08_latest.png")], has_more=False
    )
    publisher.prune_inactive({("PERU", "CH13"): False}, snapshot_valid=True)
    deleted = {
        str(PurePosixPath(call.args[0]).relative_to(GOES_DROPBOX_ROOT.lower()))
        for call in client.files_delete_v2.call_args_list
    }
    assert deleted == {
        "inactivo/g19_ch13_latest.png", "inactivo/goes19_ch13_latest.webp",
        "inactivo/inactivo_ch13_goes19_latest.png",
        "peru/animaciones/g19_ch13_peru.mp4", "peru/g19_ch08_latest.png",
    }


def test_failed_second_page_does_not_delete_anything():
    client = Mock()
    publisher = DropboxPublisher(client)
    publisher.ensure_root = Mock()
    client.files_list_folder.return_value = SimpleNamespace(
        entries=[entry(files.FolderMetadata, "inactivo")], has_more=True, cursor="next"
    )
    client.files_list_folder_continue.side_effect = OSError("inventario incompleto")
    with pytest.raises(OSError):
        publisher.prune_inactive({("PERU", "CH13"): True}, snapshot_valid=True)
    client.files_delete_v2.assert_not_called()


def test_webp_preserves_rgba_and_removes_png_after_verified_upload(tmp_path):
    from io import BytesIO

    from PIL import Image

    source = tmp_path / "G19_CH13_latest.png"
    image = Image.new("RGBA", (8, 8), (195, 70, 17, 0))
    image.putpixel((0, 0), (12, 21, 37, 129))
    image.save(source)
    client = Mock()
    publisher = DropboxPublisher(client, image_format="webp")
    publisher._ensure_directory = Mock()
    publisher._metadata = Mock(side_effect=lambda key: (
        Mock(spec=files.FileMetadata) if key.endswith(".png") else None
    ))

    def upload(stream, key, checksum):
        assert key.endswith("G19_CH13_latest.webp")
        assert Image.open(BytesIO(stream.read())).convert("RGBA").tobytes() == image.tobytes()
        client.files_delete_v2.assert_not_called()
        return SimpleNamespace(content_hash=checksum)

    publisher._upload = Mock(side_effect=upload)
    assert publisher.publish(source, PurePosixPath("PERU/G19/GOES_CH13"))
    client.files_delete_v2.assert_called_once_with(f"{GOES_DROPBOX_ROOT}/PERU/G19_CH13_latest.png")
    assert source.is_file()

    client.files_delete_v2.reset_mock()
    publisher._upload.side_effect = OSError("subida interrumpida")
    with pytest.raises(OSError):
        publisher.publish(source, PurePosixPath("PERU/G19/GOES_CH13"))
    client.files_delete_v2.assert_not_called()


def test_unvalidated_active_snapshot_does_not_contact_dropbox():
    client = Mock()
    publisher = DropboxPublisher(client)
    publisher.prune_inactive({})
    publisher.prune_inactive({("PERU", "CH13"): True}, snapshot_valid=False)
    assert not client.method_calls


def test_no_matching_active_remote_file_still_removes_inactive_product():
    client = Mock()
    publisher = DropboxPublisher(client)
    publisher.ensure_root = Mock()
    client.files_list_folder.return_value = SimpleNamespace(
        entries=[entry(files.FileMetadata, "inactivo/g19_ch13_latest.png")], has_more=False
    )
    publisher.prune_inactive({("PERU", "CH13"): True}, snapshot_valid=True)
    client.files_delete_v2.assert_called_once_with(
        f"{GOES_DROPBOX_ROOT.lower()}/inactivo/g19_ch13_latest.png"
    )


def test_valid_empty_snapshot_removes_last_product_but_preserves_folders():
    client = Mock()
    publisher = DropboxPublisher(client)
    publisher.ensure_root = Mock()
    client.files_list_folder.return_value = SimpleNamespace(
        entries=[
            entry(files.FolderMetadata, "peru"),
            entry(files.FolderMetadata, "peru/animaciones"),
            entry(files.FileMetadata, "peru/g19_ch13_latest.webp"),
            entry(files.FileMetadata, "peru/animaciones/g19_ch13_peru.mp4"),
            entry(files.FileMetadata, "peru/README.txt"),
        ],
        has_more=False,
    )
    publisher.prune_inactive({}, snapshot_valid=True)
    assert {call.args[0] for call in client.files_delete_v2.call_args_list} == {
        f"{GOES_DROPBOX_ROOT.lower()}/peru/g19_ch13_latest.webp",
        f"{GOES_DROPBOX_ROOT.lower()}/peru/animaciones/g19_ch13_peru.mp4",
    }


def test_listing_outside_goes_root_aborts_before_any_deletion():
    client = Mock()
    publisher = DropboxPublisher(client)
    publisher.ensure_root = Mock()
    client.files_list_folder.return_value = SimpleNamespace(
        entries=[
            entry(files.FileMetadata, "peru/g19_ch13_latest.webp"),
            Mock(spec=files.FileMetadata,
                 path_lower="/dirma_products/gfs_model/peru/g19_ch13_latest.webp"),
        ],
        has_more=False,
    )
    with pytest.raises(ValueError, match="fuera"):
        publisher.prune_inactive({}, snapshot_valid=True)
    client.files_delete_v2.assert_not_called()


@pytest.mark.parametrize(
    "flags, expected",
    [
        ({}, False),
        ({"prune_inactive": True}, False),
        ({"allow_delete_inactive": True}, False),
        ({"prune_inactive": True, "allow_delete_inactive": True}, True),
    ],
)
def test_deletion_requires_both_explicit_flags(settings, monkeypatch, flags, expected):
    from goes_service.publication.media import build_media_publisher

    settings.raw["google_sheets"] = {"enabled": True}
    settings.raw["publishers"] = {
        "filesystem": {"enabled": True},
        "dropbox": {"enabled": True, **flags},
    }
    publisher = Mock()
    monkeypatch.setattr(DropboxPublisher, "from_credentials", Mock(return_value=publisher))
    media = build_media_publisher(settings)
    assert media.publisher is publisher
    assert media.prune_inactive is expected

@pytest.mark.parametrize(
    "snapshot_valid, enabled, dry_run, skip_download, expect_prune",
    [
        (True, True, False, False, True),
        (False, True, False, False, False),
        (True, False, False, False, False),
        (True, True, True, False, False),
        (True, True, False, True, False),
    ],
)
def test_live_cycle_reconciles_zero_active_products_only_if_authorized(
    tmp_path, snapshot_valid, enabled, dry_run, skip_download, expect_prune,
):
    from goes_service.adapters.providers.native import NativeDownloadProvider
    from goes_service.application.orchestrator import Orchestrator
    from goes_service.application.services import ProcessingService
    from goes_service.download.config import default_download_config
    from goes_service.services import RequestService

    publisher = Mock()
    media = SimpleNamespace(prune_inactive=enabled, publisher=publisher)
    repository = SimpleNamespace(get_active_requests=lambda: [], snapshot_valid=snapshot_valid)
    processing = ProcessingService(
        Mock(), Mock(), Mock(), {}, Mock(), RequestService(repository),
        media_factory=lambda: media,
    )
    processing.scan_repo.recover_interrupted.return_value = []
    provider = NativeDownloadProvider(default_download_config(tmp_path))
    provider.fetch = Mock()
    provider.clean_netcdf = Mock()
    container = SimpleNamespace(processing_service=processing, provider=provider)
    assert Orchestrator(container).run(dry_run=dry_run, skip_download=skip_download) == ([], [])
    provider.fetch.assert_not_called()
    if expect_prune:
        publisher.prune_inactive.assert_called_once_with({}, snapshot_valid=True)
    else:
        publisher.prune_inactive.assert_not_called()


def test_partial_domain_inventory_cannot_remove_other_domains():
    from goes_service.application.services import ProcessingService
    from goes_service.services import RequestService

    publisher = Mock()
    media = SimpleNamespace(prune_inactive=True, publisher=publisher)
    requests = [
        {"request_id": domain, "domain": {"id": domain}, "source": "GOES",
         "product": {"id": "GOES_CH13"}, "animation_frames": 10}
        for domain in ("PERU", "LIMA")
    ]
    repository = SimpleNamespace(get_active_requests=lambda: requests, snapshot_valid=True)
    processing = ProcessingService(
        Mock(), Mock(), Mock(), {"single_channel": {"enabled": True}}, Mock(),
        RequestService(repository), media_factory=lambda: media,
    )
    processing.reconcile_dropbox(processing._executions("PERU"))
    publisher.prune_inactive.assert_not_called()
    processing.reconcile_dropbox(processing._executions())
    publisher.prune_inactive.assert_called_once_with(
        {("PERU", "CH13"): True, ("LIMA", "CH13"): True}, snapshot_valid=True,
    )
