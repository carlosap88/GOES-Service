from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from getpass import getpass
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from dropbox import Dropbox, DropboxOAuth2FlowNoRedirect, exceptions, files

from goes_service.core.image_names import image_prefix
from goes_service.products.cira_catalog import CIRA_PRODUCTS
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
    def __init__(
        self, client: Dropbox, root: str = GOES_DROPBOX_ROOT, *, image_format: str = "png",
        webp_lossless: bool = True,
    ):
        self.webp_lossless = webp_lossless
        self.image_format = image_format.strip().lower()
        if self.image_format not in {"png", "webp"}:
            raise ValueError("publishers.dropbox.image_format debe ser png o webp.")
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
    def from_credentials(
        cls, credentials_file: Path, root: str, *, image_format: str = "png", webp_lossless: bool = True,
    ):
        return cls(_authenticated_client(credentials_file), root,
                   image_format=image_format, webp_lossless=webp_lossless)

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

    def prune_inactive(
        self, active: dict[tuple[str, str], bool], *, snapshot_valid: bool = False,
    ) -> None:
        """Retira archivos GOES gestionados que no figuran en el inventario válido."""
        if snapshot_valid is not True:
            log.warning("Dropbox GOES | limpieza bloqueada: inventario no validado")
            return
        active = {
            (domain.casefold(), product.casefold()): video
            for (domain, product), video in active.items()
        }
        if any(
            not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", domain)
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", product)
            or not isinstance(video, bool)
            for (domain, product), video in active.items()
        ):
            raise ValueError("Inventario activo inválido para limpieza Dropbox")
        self.ensure_root()
        page = self.client.files_list_folder(self.root.as_posix(), recursive=True)
        root = PurePosixPath(self.root.as_posix().lower())
        removed_files = set()
        while True:
            for entry in page.entries:
                path = PurePosixPath(entry.path_lower)
                if path == root or not path.is_relative_to(root) or ".." in path.parts:
                    raise ValueError(f"Ruta fuera de la carpeta GOES: {path}")
                if not isinstance(entry, files.FileMetadata):
                    continue
                parts = path.relative_to(root).parts
                domain = parts[0]
                if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", domain):
                    continue
                image = re.fullmatch(
                    r"(?:g|goes)\d{2}_([a-z0-9][a-z0-9_-]*)_latest\.(?:png|webp)",
                    parts[-1],
                )
                if image is None:
                    # Nombre plano antiguo: PERU_CH13_GOES19_latest.png.
                    image = re.fullmatch(
                        rf"{re.escape(domain)}_([a-z0-9][a-z0-9_-]*)_(?:g|goes)\d{{2}}"
                        r"_latest\.(?:png|webp)", parts[-1],
                    )
                video = re.fullmatch(
                    rf"(?:g|goes)\d{{2}}_([a-z0-9][a-z0-9_-]*)_{re.escape(domain)}\.mp4",
                    parts[-1],
                )
                if len(parts) == 2 and image:
                    if (domain, image[1].removeprefix("goes_")) not in active:
                        removed_files.add(path)
                elif len(parts) == 3 and parts[1] == "animaciones" and video:
                    if not active.get((domain, video[1].removeprefix("goes_")), False):
                        removed_files.add(path)
            if not page.has_more:
                break
            page = self.client.files_list_folder_continue(page.cursor)

        # Solo después de leer todas las páginas. No se borran carpetas,
        # históricos, archivos ajenos ni rutas fuera de la raíz GOES.
        # Un inventario válido puede estar vacío o no coincidir con ningún
        # archivo remoto (p. ej. el último producto fue desactivado).
        for path in sorted(removed_files):
            self.client.files_delete_v2(path.as_posix())
            log.info("Dropbox GOES | retirado | %s", path)
        log.info("Dropbox GOES | limpieza | archivos retirados=%d", len(removed_files))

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

    @staticmethod
    def _encode_webp(source: BinaryIO, *, lossless: bool = True) -> BytesIO:
        from PIL import Image

        encoded = BytesIO()
        with Image.open(source) as png:
            options = {"icc_profile": png.info["icc_profile"]} if "icc_profile" in png.info else {}
            compression = ({"exact": True, "method": 6, "quality": 90} if lossless
                           else {"method": 4, "quality": 100, "alpha_quality": 100})
            png.convert("RGBA").save(encoded, format="WEBP", lossless=lossless,
                                     **compression, **options)
        encoded.seek(0)
        return encoded

    def _publish_stream(self, stream: BinaryIO, key: str) -> bool:
        checksum = _content_hash(stream)
        metadata = self._metadata(key)
        if getattr(metadata, "content_hash", None) == checksum:
            return False
        self._ensure_directory(PurePosixPath(key).parent)
        uploaded = self._upload(stream, key, checksum)
        if uploaded.content_hash != checksum:
            raise OSError(f"Dropbox devolvió una suma de comprobación distinta para {key}.")
        return True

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
            remote = self.root / domain / f"{prefix}_latest.{self.image_format}"
        else:
            remote = self.root / domain / "ANIMACIONES" / f"{prefix}_{domain}.mp4"
        key = remote.as_posix()

        with source.open("rb") as stream:
            if os.fstat(stream.fileno()).st_size == 0:
                raise ValueError(f"Archivo de publicación vacío: {source.name}")
            if is_image and self.image_format == "webp":
                png_bytes = os.fstat(stream.fileno()).st_size
                # ACTP es categórico: preservar la paleta científica sin cambiar
                # la configuración de compresión de los demás productos.
                lossless = self.webp_lossless or base_product.upper() in {
                    "GOES_CLOUD_TOP_PHASE", "GOES_CLOUD_TOP_HEIGHT", "GOES_TPW",
                    "GOES_CLOUD_LWP", "GOES_GLM_FED", "GOES_FOG_LOW_STRATUS", "GOES_DMW",
                    *(d.output_id for d in CIRA_PRODUCTS.values()),
                }
                with self._encode_webp(stream, lossless=lossless) as webp:
                    webp_bytes = webp.getbuffer().nbytes
                    changed = self._publish_stream(webp, key)
                if changed:
                    log.info("Dropbox GOES | WebP %s | PNG=%d B | WebP=%d B | ahorro=%.1f%% | %s",
                             "sin pérdida" if lossless else "con pérdida",
                             png_bytes, webp_bytes, 100 * (1 - webp_bytes / png_bytes), key)
            else:
                changed = self._publish_stream(stream, key)
        log.info("Dropbox GOES | %s | %s", "subido" if changed else "verificado sin cambios", key)
        if is_image and self.image_format == "webp":
            previous = remote.with_suffix(".png").as_posix()
            if isinstance(self._metadata(previous), files.FileMetadata):
                self.client.files_delete_v2(previous)
                log.info("Dropbox GOES | formato anterior retirado | %s", previous)
        return changed
