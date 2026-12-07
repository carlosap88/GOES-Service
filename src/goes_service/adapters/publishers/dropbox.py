from __future__ import annotations

import hashlib
import json
import logging
import os
from getpass import getpass
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from dropbox import Dropbox, DropboxOAuth2FlowNoRedirect, exceptions, files

from goes_service.core.image_names import image_prefix
from goes_service.products.common.output_paths import flat_latest_filename, latest_filename, legacy_latest_filenames

log = logging.getLogger(__name__)

_SCOPES = ["files.content.write", "files.metadata.read"]
_CHUNK = 4 * 1024 * 1024
GOES_DROPBOX_ROOT = "/Dirma_Products/GOES Service"


def _content_hash(stream: BinaryIO) -> str:
    result = hashlib.sha256()
    for block in iter(lambda: stream.read(_CHUNK), b""):
        result.update(hashlib.sha256(block).digest())
    stream.seek(0)
    return result.hexdigest()


def authorize(app_key: str, credentials_file: Path, *, inventory: bool = False) -> None:
    if credentials_file.exists():
        raise FileExistsError(f"Ya existe una autorización en {credentials_file}.")
    flow = DropboxOAuth2FlowNoRedirect(
        app_key, token_access_type="offline", use_pkce=True, scope=["files.metadata.read"] if inventory else _SCOPES, timeout=30,
    )
    print(f"Abra este enlace e inicie sesión en Dropbox:\n{flow.start()}")
    code = getpass("Código de autorización de Dropbox: ").strip()
    result = flow.finish(code)
    if not result.refresh_token:
        raise ValueError("Dropbox no devolvió el token de renovación.")
    credentials_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(credentials_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"app_key": app_key, "refresh_token": result.refresh_token}, handle)


def _authenticated_client(credentials_file: Path) -> Dropbox:
    credentials = json.loads(credentials_file.read_text(encoding="utf-8"))
    return Dropbox(
        app_key=credentials["app_key"],
        oauth2_refresh_token=credentials["refresh_token"],
        timeout=30,
        max_retries_on_error=2,
        max_retries_on_rate_limit=0,
    )


def list_folders(credentials_file: Path, path: str, *, recursive: bool = False) -> list[str]:
    """List folder paths relative to the authorized Dropbox root."""
    if not path.startswith("/"):
        raise ValueError("Use una ruta Dropbox que empiece con /.")
    with _authenticated_client(credentials_file) as client:
        page = client.files_list_folder(path.rstrip("/"), recursive=recursive)
        result = []
        while True:
            result.extend(
                entry.path_display for entry in page.entries if isinstance(entry, files.FolderMetadata)
            )
            if not page.has_more:
                return sorted(result, key=str.casefold)
            page = client.files_list_folder_continue(page.cursor)


class DropboxPublisher:
    def __init__(self, client: Dropbox, root: str = GOES_DROPBOX_ROOT):
        self.client = client
        configured = PurePosixPath(root)
        allowed = PurePosixPath(GOES_DROPBOX_ROOT)
        legacy_roots = {PurePosixPath("/GOES-Service"), PurePosixPath("/Dirma_Products/GOES")}
        if configured != allowed and configured not in legacy_roots:
            raise ValueError(f"La publicación solo admite la carpeta Dropbox {GOES_DROPBOX_ROOT}.")
        # Accept legacy configuration values while publishing to the current root.
        self.root = allowed
        self._directories: set[str] = set()

    @classmethod
    def from_credentials(cls, credentials_file: Path, root: str):
        return cls(_authenticated_client(credentials_file), root)

    def _ensure_directory(self, directory: PurePosixPath) -> None:
        for parent in (*reversed(directory.parents), directory):
            key = parent.as_posix()
            if parent == PurePosixPath("/") or key in self._directories:
                continue
            existing = self._metadata(key)
            if isinstance(existing, files.FolderMetadata):
                self._directories.add(key)
                continue
            if existing is not None:
                raise ValueError(f"La ruta de carpeta Dropbox está ocupada por un archivo: {key}")
            try:
                self.client.files_create_folder_v2(key, autorename=False)
            except exceptions.ApiError as exc:
                error = exc.error
                if not error.is_path():
                    raise
                write_error = error.get_path()
                if not write_error.is_conflict() or not write_error.get_conflict().is_folder():
                    raise
            self._directories.add(key)

    def ensure_root(self) -> None:
        self._ensure_directory(self.root)

    def ensure_structure(self, domains: set[str]) -> None:
        self.ensure_root()
        for domain in sorted(domains):
            if not domain or PurePosixPath(domain).parts != (domain,) or domain == "..":
                raise ValueError(f"Dominio inválido para Dropbox: {domain!r}")
            self._ensure_directory(self.root / domain / "ANIMACIONES")

    def _upload(self, stream: BinaryIO, key: str, checksum: str):
        options = dict(mode=files.WriteMode.overwrite, autorename=False, mute=True)
        first = stream.read(_CHUNK)
        block = stream.read(_CHUNK)
        if not block:
            return self.client.files_upload(first, key, content_hash=checksum, **options)

        session = self.client.files_upload_session_start(first)
        offset = len(first)
        commit = files.CommitInfo(key, **options)
        while block:
            cursor = files.UploadSessionCursor(session.session_id, offset)
            following = stream.read(_CHUNK)
            if not following:
                return self.client.files_upload_session_finish(block, cursor, commit)
            self.client.files_upload_session_append_v2(block, cursor)
            offset += len(block)
            block = following

    def _metadata(self, key: str):
        try:
            return self.client.files_get_metadata(key)
        except exceptions.ApiError as exc:
            if not exc.error.is_path() or not exc.error.get_path().is_not_found():
                raise
            return None

    def publish(self, source: Path, series: PurePosixPath) -> bool:
        if series.is_absolute() or len(series.parts) != 3 or ".." in series.parts:
            raise ValueError("La serie debe identificar dominio, satélite y producto.")
        domain, satellite, product = series.parts
        named_image = latest_filename(satellite, product)
        local_name = flat_latest_filename(domain, satellite, product)
        if source.name not in {*legacy_latest_filenames(satellite, product), named_image, local_name, "animation.mp4"}:
            raise ValueError("Dropbox solo admite la imagen vigente de la serie y animation.mp4.")
        is_image = source.name != "animation.mp4"
        base_product = product.partition("__")[0]
        prefix = image_prefix(satellite, base_product)
        if is_image:
            remote = self.root / domain / f"{prefix}_latest.png"
        else:
            remote = self.root / domain / "ANIMACIONES" / f"{prefix}_{domain}.mp4"
        key = remote.as_posix()

        with source.open("rb") as stream:
            if os.fstat(stream.fileno()).st_size == 0:
                raise ValueError(f"Archivo de publicación vacío: {source.name}")
            checksum = _content_hash(stream)
            metadata = self._metadata(key)
            changed = getattr(metadata, "content_hash", None) != checksum
            if changed:
                self._ensure_directory(remote.parent)
                uploaded = self._upload(stream, key, checksum)
                if uploaded.content_hash != checksum:
                    raise OSError(f"Dropbox devolvió una suma de comprobación distinta para {key}.")
        log.info("Dropbox GOES | %s | %s", "subido" if changed else "verificado sin cambios", key)
        return changed
