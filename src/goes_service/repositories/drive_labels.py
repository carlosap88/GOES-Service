from __future__ import annotations

import hashlib
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlparse

_API = "https://www.googleapis.com/drive/v3/files"
_ID = re.compile(r"[a-zA-Z0-9_-]+")
_FOLDER = "application/vnd.google-apps.folder"
_LIMIT = 256 * 1024


def _file_id(value: str) -> str | None:
    url = urlparse(value)
    if not url.scheme and not url.netloc:
        return None
    if url.scheme != "https" or url.netloc != "drive.google.com":
        raise ValueError("El adjunto debe ser un enlace de Google Drive o una ruta de AppSheet.")
    match = re.fullmatch(r"/file/d/([\w-]+)(?:/.*)?", url.path, flags=re.ASCII)
    file_id = match[1] if match else parse_qs(url.query).get("id", [""])[0]
    if not _ID.fullmatch(file_id):
        raise ValueError("El enlace de Google Drive no contiene un ID válido.")
    return file_id


def _quote(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


class DriveLabels:
    def __init__(self, session, spreadsheet_id: str, cache: Path, folder_id: str | None = None):
        self.session = session
        self.spreadsheet_id = spreadsheet_id
        self.cache = cache
        self.folder_id = folder_id

    def _get(self, endpoint: str, **params):
        response = self.session.get(endpoint, params=params, timeout=30)
        response.raise_for_status()
        return response.json()

    def _parent(self) -> str:
        if not self.folder_id:
            metadata = self._get(f"{_API}/{self.spreadsheet_id}", fields="parents", supportsAllDrives=True)
            self.folder_id = next(iter(metadata.get("parents", [])), None)
        if not self.folder_id or not _ID.fullmatch(self.folder_id):
            raise ValueError("No se pudo resolver la carpeta de AppSheet. Configure labels_folder_id.")
        return self.folder_id

    def _metadata(self, reference: str) -> dict:
        fields = "id,name,mimeType,size,md5Checksum,trashed"
        file_id = _file_id(reference)
        if file_id:
            return self._get(f"{_API}/{file_id}", fields=fields, supportsAllDrives=True)

        parts = reference.split("/")
        if any(part in {"", ".", ".."} or "\\" in part for part in parts) or len(parts) > 12:
            raise ValueError("La ruta del archivo de AppSheet no es válida.")
        if not parts[-1].lower().endswith(".ini"):
            raise ValueError("La solicitud requiere un archivo .ini.")
        parent = self._parent()
        for index, part in enumerate(parts):
            query = f"{_quote(parent)} in parents and name = {_quote(part)} and trashed = false"
            is_folder = index < len(parts) - 1
            if is_folder:
                query += f" and mimeType = '{_FOLDER}'"
            found = self._get(
                _API, q=query, fields=f"nextPageToken,files({fields})", pageSize=100,
                supportsAllDrives=True, includeItemsFromAllDrives=True,
            )
            matches = found.get("files", [])
            if len(matches) != 1 or found.get("nextPageToken"):
                raise ValueError(f"No se encontró un único archivo o carpeta con nombre {part!r}.")
            metadata = matches[0]
            parent = metadata["id"]
        return metadata

    def download(self, reference: str) -> Path:
        item = self._metadata(reference)
        file_id = item["id"]
        if (
            not _ID.fullmatch(file_id) or item.get("trashed") or item.get("mimeType") == _FOLDER
            or not item.get("name", "").lower().endswith(".ini")
        ):
            raise ValueError("El adjunto no es un archivo .ini accesible.")
        size = int(item.get("size") or 0)
        if size > _LIMIT:
            raise ValueError("El archivo de puntos excede 256 KiB.")
        self.cache.mkdir(parents=True, exist_ok=True)
        destination = self.cache / f"{file_id}.ini"
        checksum = item.get("md5Checksum")
        if checksum and destination.is_file() and destination.stat().st_size <= _LIMIT:
            if hashlib.md5(destination.read_bytes(), usedforsecurity=False).hexdigest() == checksum:
                return destination

        with NamedTemporaryFile(dir=self.cache, prefix=".labels-", delete=False) as handle:
            temporary = Path(handle.name)
        try:
            with self.session.get(
                f"{_API}/{file_id}", params={"alt": "media", "supportsAllDrives": True},
                stream=True, timeout=30,
            ) as response, temporary.open("wb") as output:
                response.raise_for_status()
                total = 0
                for block in response.iter_content(32 * 1024):
                    total += len(block)
                    if total > _LIMIT:
                        raise ValueError("El archivo de puntos excede 256 KiB.")
                    output.write(block)
            if not total or (size and total != size):
                raise ValueError("La descarga del archivo de puntos quedó incompleta.")
            if checksum and hashlib.md5(temporary.read_bytes(), usedforsecurity=False).hexdigest() != checksum:
                raise ValueError("El contenido del archivo de puntos no coincide con Google Drive.")
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
        return destination
