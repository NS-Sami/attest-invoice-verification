"""Object storage behind a two-backend interface.

Local disk for development and single-box deploys; S3-compatible for anything
else. Callers never construct paths — :func:`document_key` owns the layout, so
the org prefix is always present and a bug in a route cannot produce a key that
reads another tenant's bytes.
"""

from __future__ import annotations

import hashlib
import shutil
import uuid
from abc import ABC, abstractmethod
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

from app.config import settings
from app.core.errors import NotFoundError, ServiceUnavailableError
from app.core.logging import get_logger

log = get_logger(__name__)

CHUNK = 1024 * 1024


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def document_key(org_id: uuid.UUID | str, document_id: uuid.UUID | str, filename: str) -> str:
    """``documents/{org}/{doc}/original{ext}``.

    The extension is taken from the filename but the stem is discarded — user
    input never reaches the filesystem path.
    """
    ext = Path(filename).suffix.lower()[:10]
    return f"documents/{org_id}/{document_id}/original{ext}"


def page_key(org_id: uuid.UUID | str, document_id: uuid.UUID | str, page: int) -> str:
    return f"documents/{org_id}/{document_id}/pages/{page}.png"


class StorageBackend(ABC):
    @abstractmethod
    def write(self, key: str, data: bytes) -> str: ...

    @abstractmethod
    def read(self, key: str) -> bytes: ...

    @abstractmethod
    def stream(self, key: str) -> Iterator[bytes]: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    @abstractmethod
    def healthy(self) -> bool: ...


class LocalStorage(StorageBackend):
    def __init__(self, root: str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        # Resolve and confirm containment: a key carrying "../" must not escape
        # the storage root even if one arrives from a bad call site.
        candidate = (self.root / key).resolve()
        root = self.root.resolve()
        if not str(candidate).startswith(str(root)):
            raise NotFoundError("That file does not exist.")
        return candidate

    def write(self, key: str, data: bytes) -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write-then-rename so a crash mid-write cannot leave a truncated file
        # that later reads as a valid-but-wrong document.
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)
        return key

    def read(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise NotFoundError("That file does not exist.")
        return path.read_bytes()

    def stream(self, key: str) -> Iterator[bytes]:
        path = self._path(key)
        if not path.is_file():
            raise NotFoundError("That file does not exist.")
        with path.open("rb") as fh:
            while chunk := fh.read(CHUNK):
                yield chunk

    def exists(self, key: str) -> bool:
        try:
            return self._path(key).is_file()
        except NotFoundError:
            return False

    def delete(self, key: str) -> None:
        try:
            path = self._path(key)
        except NotFoundError:
            return
        if path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path, ignore_errors=True)

    def healthy(self) -> bool:
        try:
            probe = self.root / ".healthcheck"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return True
        except OSError:
            return False


class S3Storage(StorageBackend):
    def __init__(self) -> None:
        try:
            import boto3
        except ImportError as exc:  # pragma: no cover
            raise ServiceUnavailableError(
                "S3 storage is configured but boto3 is not installed."
            ) from exc

        self.bucket = settings.S3_BUCKET
        if not self.bucket:
            raise ServiceUnavailableError("S3 storage is configured but S3_BUCKET is empty.")

        self.client = boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT_URL or None,
            aws_access_key_id=settings.S3_ACCESS_KEY or None,
            aws_secret_access_key=settings.S3_SECRET_KEY or None,
            region_name=settings.S3_REGION,
        )

    def write(self, key: str, data: bytes) -> str:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data)
        return key

    def read(self, key: str) -> bytes:
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=key)
        except self.client.exceptions.NoSuchKey as exc:
            raise NotFoundError("That file does not exist.") from exc
        return obj["Body"].read()

    def stream(self, key: str) -> Iterator[bytes]:
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=key)
        except self.client.exceptions.NoSuchKey as exc:
            raise NotFoundError("That file does not exist.") from exc
        yield from obj["Body"].iter_chunks(CHUNK)

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def healthy(self) -> bool:
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return True
        except Exception:
            log.warning("s3_healthcheck_failed", bucket=self.bucket)
            return False


def materialize(key: str, *, suffix: str = "") -> str:
    """Get a real filesystem path for a stored object.

    PyMuPDF wants a path, not a stream. On the local backend this is the file
    itself — no copy; on S3 it is a temporary download the caller must
    :func:`cleanup`.
    """
    backend = get_storage()
    if isinstance(backend, LocalStorage):
        path = backend._path(key)
        if not path.is_file():
            raise NotFoundError("That file does not exist.")
        return str(path)

    import tempfile

    extension = Path(suffix).suffix.lower()[:10] or ".bin"
    handle = tempfile.NamedTemporaryFile(suffix=extension, delete=False)
    try:
        for chunk in backend.stream(key):
            handle.write(chunk)
    finally:
        handle.close()
    return handle.name


def cleanup(local_path: str) -> None:
    """Remove a temporary file created by :func:`materialize`.

    A no-op for the local backend — deleting there would destroy the original.
    """
    if isinstance(get_storage(), LocalStorage):
        return
    try:
        Path(local_path).unlink(missing_ok=True)
    except OSError:  # pragma: no cover
        log.warning("temp_cleanup_failed", path=local_path)


@lru_cache(maxsize=1)
def get_storage() -> StorageBackend:
    if settings.STORAGE_BACKEND == "s3":
        return S3Storage()
    return LocalStorage(settings.STORAGE_LOCAL_PATH)


def reset_storage() -> None:
    """Test hook — the backend is cached, and tests point it at a tmp dir."""
    get_storage.cache_clear()
