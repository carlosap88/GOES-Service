from __future__ import annotations

import io
import shutil
import subprocess
from pathlib import PurePosixPath
from types import SimpleNamespace

import pytest
from PIL import Image
from dropbox import exceptions, files

from goes_service.adapters.publishers import dropbox
from goes_service.publication.animation import Animator
from goes_service.publication.media import publish_media


class FakeDropbox:
    def __init__(self):
        self.data = {}
        self.directories = []
        self.writes = []

    def files_get_metadata(self, path):
        if path in self.directories:
            return files.FolderMetadata(name=PurePosixPath(path).name, id="id:test")
        if path not in self.data:
            raise exceptions.ApiError(
                "request", files.GetMetadataError.path(files.LookupError.not_found), None, None,
            )
        return SimpleNamespace(content_hash=dropbox._content_hash(io.BytesIO(self.data[path])))

    def files_create_folder_v2(self, path, *, autorename):
        assert not autorename
        self.directories.append(path)

    def files_upload(self, data, path, *, mode, autorename, mute, content_hash):
        assert mode.is_overwrite() and not autorename and mute
        self.writes.append(path)
        self.data[path] = data
        return self.files_get_metadata(path)


def test_dropbox_only_replaces_fixed_paths(tmp_path):
    api = FakeDropbox()
    publisher = dropbox.DropboxPublisher(api, "/GOES-Service")
    series = PurePosixPath("PERU/GOES19/GOES_TRUECOLOR")
    image = tmp_path / "latest.png"
    image.write_bytes(b"old")
    assert publisher.publish(image, series)
    assert not publisher.publish(image, series)
    image.write_bytes(b"new")
    assert publisher.publish(image, series)

    video = tmp_path / "animation.mp4"
    video.write_bytes(b"video")
    assert publisher.publish(video, series)
    assert api.data == {
        "/Dirma_Products/GOES Service/PERU/G19_TRUECOLOR_latest.png": b"new",
        "/Dirma_Products/GOES Service/PERU/ANIMACIONES/G19_TRUECOLOR_PERU.mp4": b"video",
    }
    assert len(api.writes) == 3
    assert api.directories[:2] == ["/Dirma_Products", "/Dirma_Products/GOES Service"]
    assert all(path.startswith("/Dirma_Products/GOES Service/") for path in api.writes)
    historical = tmp_path / "20261203T220000Z.png"
    historical.write_bytes(b"historic")
    with pytest.raises(ValueError, match="solo admite"):
        publisher.publish(historical, series)


def test_dropbox_session_uses_overwrite_and_verifies_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(dropbox, "_CHUNK", 4)

    class SessionDropbox(FakeDropbox):
        def files_upload_session_start(self, data):
            self.pending = bytearray(data)
            return SimpleNamespace(session_id="session")

        def files_upload_session_append_v2(self, data, cursor):
            assert cursor.offset == len(self.pending)
            self.pending.extend(data)

        def files_upload_session_finish(self, data, cursor, commit):
            assert cursor.offset == len(self.pending)
            assert commit.mode.is_overwrite()
            self.pending.extend(data)
            self.data[commit.path] = bytes(self.pending)
            return self.files_get_metadata(commit.path)

    api = SessionDropbox()
    publisher = dropbox.DropboxPublisher(api, "/GOES-Service")
    image = tmp_path / "latest.png"
    image.write_bytes(b"larger-than-two-chunks")
    assert publisher.publish(image, PurePosixPath("PERU/GOES19/C01"))
    assert list(api.data.values()) == [image.read_bytes()]


def test_images_publish_even_if_ffmpeg_fails(tmp_path):
    source = tmp_path / "published"
    api = FakeDropbox()
    publisher = dropbox.DropboxPublisher(api, "/GOES-Service")
    for domain in ("PERU", "LIMA"):
        path = source / domain / "GOES19" / "GOES_TRUECOLOR"
        path.mkdir(parents=True)
        (path / "latest.png").write_bytes(b"new")

    class FailingAnimator:
        def render(self, source, destination, *, series):
            assert len(api.data) == 2
            raise OSError("FFmpeg problem")

    report = publish_media(source, tmp_path / "cache", publisher, FailingAnimator())
    assert report["images"] == 2 and report["errors"] == 2


def test_animation_builds_h264_mp4_from_recent_frames(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg/ffprobe are not installed")
    source = tmp_path / "history"
    source.mkdir()
    for stamp, size in [("190000", (200, 100)), ("210000", (100, 200)), ("211000", (201, 103))]:
        Image.new("RGB", size, "blue").save(source / f"G19_{stamp}_20261203T{stamp}Z.png")
    Image.new("RGB", (200, 100), "red").save(source / "latest.png")
    animator = Animator(ffmpeg, 60, 12, 4, 128)
    output = animator.render(source, tmp_path / "cache")
    assert output is not None and output.is_file()
    probe = subprocess.check_output([
        ffprobe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,nb_frames", "-of", "default=nw=1", str(output),
    ], text=True)
    assert "codec_name=h264" in probe and "nb_frames=2" in probe
    mtime = output.stat().st_mtime_ns
    assert animator.render(source, output.parent).stat().st_mtime_ns == mtime


def test_inventory_lists_folder_pages_without_writes(tmp_path, monkeypatch):
    class ListingDropbox:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def files_list_folder(self, path, *, recursive):
            assert path == "" and recursive
            folder = files.FolderMetadata(name="GOES", id="id:goes", path_display="/GOES")
            return SimpleNamespace(entries=[SimpleNamespace(), folder], has_more=True, cursor="second")

        def files_list_folder_continue(self, cursor):
            assert cursor == "second"
            folder = files.FolderMetadata(name="Costa", id="id:costa", path_display="/Costa")
            return SimpleNamespace(entries=[folder], has_more=False)

    monkeypatch.setattr(dropbox, "_authenticated_client", lambda credentials: ListingDropbox())
    assert dropbox.list_folders(tmp_path / "credentials.json", "/", recursive=True) == ["/Costa", "/GOES"]


def test_inventory_authorization_requests_only_metadata(tmp_path, monkeypatch):
    class Flow:
        def __init__(self, key, **kwargs):
            assert key == "test-app"
            assert kwargs["scope"] == ["files.metadata.read"]

        def start(self):
            return "https://www.dropbox.com/"

        def finish(self, code):
            assert code == "test-code"
            return SimpleNamespace(refresh_token="test-token")

    monkeypatch.setattr(dropbox, "DropboxOAuth2FlowNoRedirect", Flow)
    monkeypatch.setattr(dropbox, "getpass", lambda prompt: "test-code")
    credentials = tmp_path / "inventory.credentials.json"
    dropbox.authorize("test-app", credentials, inventory=True)
    assert credentials.is_file()


def test_publication_creates_goes_root_even_without_images(tmp_path):
    api = FakeDropbox()
    publisher = dropbox.DropboxPublisher(api)
    animator = SimpleNamespace()
    report = publish_media(tmp_path / "empty", tmp_path / "cache", publisher, animator)

    assert report["series"] == 0 and report["errors"] == 0
    assert api.directories == ["/Dirma_Products", "/Dirma_Products/GOES Service"]
    assert not api.writes


def test_publication_cannot_target_sibling_services():
    api = FakeDropbox()
    with pytest.raises(ValueError, match="solo admite"):
        dropbox.DropboxPublisher(api, "/Dirma_Products/GFS Service")
    assert not api.directories and not api.writes


def test_existing_goes_folder_accepted_without_modifying_siblings(tmp_path):
    class ExistingFoldersDropbox(FakeDropbox):
        def files_create_folder_v2(self, path, *, autorename):
            assert path in {"/Dirma_Products", "/Dirma_Products/GOES Service"}
            raise exceptions.ApiError(
                "request",
                files.CreateFolderError.path(files.WriteError.conflict(files.WriteConflictError.folder)),
                None, None,
            )

    api = ExistingFoldersDropbox()
    original = {"/Dirma_Products/GFS Service/data.nc": b"unchanged"}
    api.data = dict(original)
    report = publish_media(tmp_path / "empty", tmp_path / "cache", dropbox.DropboxPublisher(api), None)
    assert not report["errors"]
    assert api.data == original


def test_operational_animation_selects_latest_ten_without_time_window(tmp_path):
    for index in range(12):
        (tmp_path / f"GOES_202612{index + 1:02d}T150000Z.png").touch()
    (tmp_path / "latest.png").touch()
    animator = Animator("ffmpeg", None, 10, 4, 1280)
    assert [p.name for p in animator._frames(tmp_path)] == [
        f"GOES_202612{index:02d}T150000Z.png" for index in range(3, 13)
    ]


def test_reconcile_uploads_only_active_series_missing_from_cycle(tmp_path):
    from goes_service.publication.media import MediaPublication

    local = tmp_path / "published"
    api = FakeDropbox()
    publisher = dropbox.DropboxPublisher(api)
    found = {}

    for domain in ("PERU", "LIMA", "SUDAMERICA"):
        image = local / domain / "GOES19" / "GOES_CH01" / "latest.png"
        image.parent.mkdir(parents=True)
        image.write_bytes(domain.encode())
        found[domain] = image

    service = MediaPublication(local, tmp_path / "cache", publisher, Animator("ffmpeg", None, 10, 4, 1280))
    service.reconcile({("PERU", "GOES_CH01"), ("LIMA", "GOES_CH01")}, {found["LIMA"]})
    assert api.writes == ["/Dirma_Products/GOES Service/PERU/G19_CH01_latest.png"]


def test_legacy_dropbox_configuration_publishes_to_the_new_root(tmp_path):
    api = FakeDropbox()
    legacy_root = "/Dirma_Products/GOES"
    old = f"{legacy_root}/PERU/GOES19/GOES_TRUECOLOR/latest.png"
    api.data[old] = b"previous"
    source = tmp_path / "G19_TRUECOLOR_latest.png"
    source.write_bytes(b"current")
    publisher = dropbox.DropboxPublisher(api, legacy_root)
    assert publisher.publish(source, PurePosixPath("PERU/GOES19/GOES_TRUECOLOR"))
    assert api.data == {
        old: b"previous",
        "/Dirma_Products/GOES Service/PERU/G19_TRUECOLOR_latest.png": b"current",
    }


def test_only_one_local_latest_per_series_during_migration(tmp_path):
    from goes_service.products.common.output_paths import latest_images_by_series

    directory = tmp_path / "PERU" / "GOES19" / "GOES_TRUECOLOR"
    directory.mkdir(parents=True)
    (directory / "latest.png").touch()
    (directory / "GOES19_TRUECOLOR_latest.png").touch()
    new = directory / "G19_TRUECOLOR_latest.png"
    new.touch()
    assert latest_images_by_series(tmp_path) == [new]


def test_mixed_archive_names_keep_latest_and_avoid_duplicate_animation_frames(tmp_path):
    from goes_service.core.atomic import update_latest_image

    prior = tmp_path / "GOES19_GOES_TRUECOLOR_20261204T000021Z.png"
    legacy = tmp_path / "GOES19_GOES_TRUECOLOR_20261204T001021Z.png"
    modern = tmp_path / "G19_TRUECOLOR_20261204T0010Z.png"
    latest = tmp_path / "G19_TRUECOLOR_latest.png"
    for path in (prior, legacy, modern):
        path.write_bytes(path.name.encode())
    update_latest_image(prior, latest)
    assert latest.read_bytes() == modern.read_bytes()
    assert Animator("ffmpeg", None, 10, 4, 1280)._frames(tmp_path) == [prior, modern]


def test_dropbox_keeps_its_series_name_when_local_image_contains_domain(tmp_path):
    api = FakeDropbox()
    publisher = dropbox.DropboxPublisher(api)
    image = tmp_path / "G19_TRUECOLOR_PERU_latest.png"
    image.write_bytes(b"current")
    assert publisher.publish(image, PurePosixPath("PERU/GOES19/GOES_TRUECOLOR"))
    assert api.writes == ["/Dirma_Products/GOES Service/PERU/G19_TRUECOLOR_latest.png"]


def test_animation_starts_with_one_frame_and_excludes_other_requests(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg unavailable")
    source = tmp_path / "archive"
    source.mkdir()
    frame = source / "G19_CH13__SOL-1_20261204T0010Z.png"
    Image.new("RGB", (32, 32), "blue").save(frame)
    Image.new("RGB", (32, 32), "red").save(
        source / "G19_CH13__SOL-2_20261204T0020Z.png"
    )
    animator = Animator(ffmpeg, None, 10, 4, 1280)
    assert animator._frames(source, "G19_CH13__SOL-1") == [frame]
    video = animator.render(source, tmp_path / "cache", series="G19_CH13__SOL-1")
    assert video is not None and video.stat().st_size > 0


def test_dirma_flat_publication_renders_and_uploads_the_requested_animation(tmp_path):
    from goes_service.adapters.publishers.filesystem import FilesystemPublisher
    from goes_service.publication.media import MediaPublication

    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not (ffmpeg and ffprobe):
        pytest.skip("FFmpeg and ffprobe required")

    root = tmp_path / "output"
    archive_dir = root / "G19" / "ANTARTIDA" / "B13"
    archive_dir.mkdir(parents=True)
    first = archive_dir / "G19_CH13__71D35FF1_20261204T0430Z.png"
    other = archive_dir / "G19_CH13__OTRA_20261204T0440Z.png"
    Image.new("RGB", (32, 32), "blue").save(first)
    Image.new("RGB", (32, 32), "red").save(other)
    local = FilesystemPublisher(
        tmp_path / "published", root, source_layout="dirma", flat_latest=True,
    )
    api = FakeDropbox()
    media = MediaPublication(
        local.destination, tmp_path / "cache", dropbox.DropboxPublisher(api),
        Animator(ffmpeg, None, 10, 4, 1280),
    )
    paths = [first]
    local.publish(paths)
    report = media.publish_flat(local.latest_publications(paths))
    base = "/Dirma_Products/GOES Service"
    video_key = f"{base}/ANTARTIDA/ANIMACIONES/G19_CH13_ANTARTIDA.mp4"
    assert report["images"] == report["animations"] == 1
    assert report["errors"] == 0
    assert set(api.data) == {f"{base}/ANTARTIDA/G19_CH13_latest.png", video_key}
    initial_video = api.data[video_key]

    second = archive_dir / "G19_CH13__71D35FF1_20261204T0450Z.png"
    Image.new("RGB", (32, 32), "green").save(second)
    local.publish([second])
    publications = local.latest_publications([second])
    assert media.publish_flat(publications)["animations"] == 1
    assert api.data[video_key] != initial_video
    assert api.writes.count(video_key) == 2
    assert media.publish_flat(publications)["unchanged"] == 2

    downloaded = tmp_path / "downloaded.mp4"
    downloaded.write_bytes(api.data[video_key])
    probe = subprocess.check_output([
        ffprobe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,nb_frames", "-of", "default=nw=1",
        str(downloaded),
    ], text=True)
    assert "codec_name=h264" in probe and "nb_frames=2" in probe


@pytest.mark.parametrize("dropbox_enabled", [False, True])
def test_local_animation_with_dropbox_disabled_or_unavailable(tmp_path, dropbox_enabled):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg unavailable")

    class OfflineDropbox(FakeDropbox):
        def files_create_folder_v2(self, path, *, autorename):
            raise OSError("Dropbox unavailable")

    source = tmp_path / "published"
    relative = PurePosixPath("ANTARTIDA/GOES19/GOES_CH13")
    folder = source.joinpath(*relative.parts)
    folder.mkdir(parents=True)
    image = Image.new("RGB", (32, 32), "blue")
    image.save(folder / "G19_CH13_20261204T0430Z.png")
    image.save(folder / "G19_CH13_latest.png")
    cache = tmp_path / "cache"
    report = publish_media(
        source, cache, dropbox.DropboxPublisher(OfflineDropbox()) if dropbox_enabled else None,
        Animator(ffmpeg, None, 10, 4, 1280),
    )
    assert report["errors"] == (2 if dropbox_enabled else 0) and report["animations"] == 0
    assert (cache.joinpath(*relative.parts) / "animation.mp4").stat().st_size > 0


def test_per_request_animation_settings_keep_latest_png(tmp_path):
    from goes_service.repositories.google_sheets_repository import GoogleSheetsRepository

    domain = {"DOMINIO_ID": "PERU", "PROYECCION": "ABI"}
    build = GoogleSheetsRepository._build_request
    assert build(request={}, domain=domain, product={})["animation_frames"] == 10
    assert build(request={"GENERAR_ANIMACION": "FALSE"}, domain=domain, product={})["animation_frames"] == 0
    assert build(request={"GENERAR_ANIMACION": "TRUE", "CANTIDAD_IMAGENES": 3}, domain=domain, product={})["animation_frames"] == 3
    source = tmp_path / "published"
    folder = source / "PERU" / "GOES19" / "GOES_CH13"
    folder.mkdir(parents=True)
    (folder / "G19_CH13_latest.png").write_bytes(b"recent")
    api = FakeDropbox()

    class RecordingAnimator:
        def render(self, source, destination, *, series, max_frames):
            assert series == "G19_CH13" and max_frames == 3
            return None

    publisher = dropbox.DropboxPublisher(api)
    report = publish_media(
        source, tmp_path / "cache", publisher, None,
        animation_frames={("PERU", "GOES_CH13"): 0},
    )
    assert report["images"] == 1 and report["errors"] == 0
    report = publish_media(
        source, tmp_path / "cache", publisher, RecordingAnimator(),
        animation_frames={("PERU", "GOES_CH13"): 3},
    )
    assert report["unchanged"] == 1 and report["errors"] == 0


def test_dropbox_prepares_domain_and_animation_folders_without_files():
    api = FakeDropbox()
    publisher = dropbox.DropboxPublisher(api, "/Dirma_Products/GOES")
    publisher.ensure_structure({"VRAEM", "ANTARTIDA"})
    publisher.ensure_structure({"VRAEM", "ANTARTIDA"})
    assert api.directories == [
        "/Dirma_Products",
        "/Dirma_Products/GOES Service",
        "/Dirma_Products/GOES Service/ANTARTIDA",
        "/Dirma_Products/GOES Service/ANTARTIDA/ANIMACIONES",
        "/Dirma_Products/GOES Service/VRAEM",
        "/Dirma_Products/GOES Service/VRAEM/ANIMACIONES",
    ]
    assert api.writes == []


def test_dropbox_skips_stale_mirror_and_keeps_newest_observation_on_backfill(tmp_path):
    from goes_service.adapters.publishers.filesystem import FilesystemPublisher
    from goes_service.publication.media import MediaPublication

    output = tmp_path / "output"
    series = output / "PERU" / "GOES19" / "GOES_OVERSHOOTING_TOPS_RGB"
    series.mkdir(parents=True)
    older = series / "G19_OVERSHOOTING_TOPS_RGB_20261205T1820Z.png"
    newer = series / "G19_OVERSHOOTING_TOPS_RGB_20261206T1100Z.png"
    older.write_bytes(b"older")
    local = FilesystemPublisher(tmp_path / "published", output, flat_latest=True)
    local.publish([older])
    newer.write_bytes(b"newer observation")
    corrupt = series / "G19_OVERSHOOTING_TOPS_RGB_20261206T1110Z.png"
    corrupt.touch()

    api = FakeDropbox()
    media = MediaPublication(
        local.destination, tmp_path / "cache", dropbox.DropboxPublisher(api), None,
        animation_frames={("PERU", "GOES_OVERSHOOTING_TOPS_RGB"): 0},
    )
    publications = local.latest_publications([older])
    assert publications[0].archive == newer
    assert media.publish_flat(publications)["errors"] == 1
    assert not api.writes

    local.publish([older])
    assert media.publish_flat(publications)["images"] == 1
    assert list(api.data.values()) == [newer.read_bytes()]
    assert media.publish_flat(publications)["unchanged"] == 1



def test_dropbox_structure_does_not_write_existing_folders(monkeypatch):
    api = FakeDropbox()
    first_cycle = dropbox.DropboxPublisher(api)
    first_cycle.ensure_structure({"PERU", "VRAEM"})

    def unexpected_write(*args, **kwargs):
        pytest.fail("Una carpeta existente no debe volver a crearse")

    monkeypatch.setattr(api, "files_create_folder_v2", unexpected_write)
    dropbox.DropboxPublisher(api).ensure_structure({"PERU", "VRAEM"})
