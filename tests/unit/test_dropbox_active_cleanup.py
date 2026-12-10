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
            entry(files.FileMetadata, "peru/animaciones/g19_ch13_peru.mp4"),
        ],
        has_more=True, cursor="next",
    )
    client.files_list_folder_continue.return_value = SimpleNamespace(
        entries=[entry(files.FileMetadata, "peru/g19_ch08_latest.png")], has_more=False
    )
    publisher.prune_inactive({("PERU", "CH13"): False})
    deleted = {
        str(PurePosixPath(call.args[0]).relative_to(GOES_DROPBOX_ROOT.lower()))
        for call in client.files_delete_v2.call_args_list
    }
    assert deleted == {"inactivo", "peru/animaciones", "peru/g19_ch08_latest.png"}


def test_failed_second_page_does_not_delete_anything():
    client = Mock()
    publisher = DropboxPublisher(client)
    publisher.ensure_root = Mock()
    client.files_list_folder.return_value = SimpleNamespace(
        entries=[entry(files.FolderMetadata, "inactivo")], has_more=True, cursor="next"
    )
    client.files_list_folder_continue.side_effect = OSError("inventario incompleto")
    with pytest.raises(OSError):
        publisher.prune_inactive({})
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
