"""Storage service: keep file BYTES behind an interface that S3 can implement later.

WHY AN INTERFACE AT ALL, FOR SOMETHING AS SIMPLE AS A FOLDER
-----------------------------------------------------------
Because the *evidence module must never learn where the bytes live*. Today it is
`backend/storage/evidence/...`. Tomorrow it is an S3 bucket in `ap-south-1`. If the
evidence service called `open(settings.storage_dir / key)` directly, that change would
mean editing the service, the router, the tests and the deployment. With this
interface, it means writing `S3Storage` and changing one factory function.

The three methods are deliberately the smallest set that both a filesystem and S3 can
implement:

    save(...)        -> bytes in, opaque key + size + checksum out
    iter_chunks(...) -> key in, byte chunks out (streaming, never the whole file)
    delete(...)      -> key in, gone
    exists(...)      -> key in, True/False

Note that `iter_chunks` returns a generator rather than a path. A path is a
filesystem concept; S3 has no paths. Streaming works for both, and it means a 10 MB
download never sits in memory.

KANNADA: ಫೈಲ್ ಎಲ್ಲಿ ಇರುತ್ತದೆ ಎಂಬುದು evidence module ಗೆ ಗೊತ್ತಿರಬಾರದು. ಇಂದು disk,
ನಾಳೆ S3. ಆದ್ದರಿಂದ save / iter_chunks / delete / exists ಎಂಬ ನಾಲ್ಕು ಕ್ರಿಯೆಗಳಷ್ಟೇ.
ಹೀಗೆ ಮಾಡಿದರೆ S3 ಗೆ మారಲು ಒಂದೇ ಫೈಲ್ ಬದಲಾಯಿಸಿದರೆ ಸಾಕು.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Protocol, runtime_checkable
from uuid import uuid4

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# 64 KiB: large enough that a 10 MB file is ~160 writes instead of thousands, small
# enough that memory use stays flat regardless of file size.
CHUNK_SIZE = 64 * 1024


# ---------------------------------------------------------------------------
# Errors - storage's own vocabulary, not HTTP's
# ---------------------------------------------------------------------------
class StorageError(Exception):
    """Base class for every storage failure.

    Why not raise the HTTP errors from `core/errors` directly? Because a storage
    backend should be reusable by a CLI or a background worker that has no HTTP
    response to build. The evidence service is the one place that translates storage
    failures into status codes.
    """


class StorageTooLargeError(StorageError):
    """The stream exceeded the allowed size and the partial file was removed."""


class StorageFailureError(StorageError):
    """The backend could not complete the operation (disk full, permission, I/O)."""


@dataclass(frozen=True)
class StoredObject:
    """What the storage layer hands back after a successful write."""

    key: str
    size: int
    checksum: str


# ---------------------------------------------------------------------------
# The interface
# ---------------------------------------------------------------------------
@runtime_checkable
class StorageBackend(Protocol):
    """The contract every storage backend must satisfy.

    `content_type` is optional on purpose: it is metadata S3 wants (so a console or a
    pre-signed URL serves the right type) and the filesystem does not need. A caller
    that knows the validated MIME type passes it; a caller that does not, still works.
    """

    def save(
        self,
        stream: BinaryIO,
        *,
        project_id: int,
        extension: str,
        max_bytes: int,
        content_type: str | None = None,
    ) -> StoredObject: ...

    def iter_chunks(self, key: str) -> Iterator[bytes]: ...

    def exists(self, key: str) -> bool: ...

    def delete(self, key: str) -> bool: ...


# ---------------------------------------------------------------------------
# Local filesystem implementation
# ---------------------------------------------------------------------------
class LocalFileStorage:
    """Files under `STORAGE_DIR/evidence/<project_id>/<random><ext>`.

    The layout is worth reading twice:

    * `project_id` in the path is for humans doing forensic work and for cheap
      per-project disk accounting - not for security. Every access is authorised in
      the database before any path is touched.
    * the filename on disk is a UUID. The user's filename is never part of a path, so
      no filename can influence where bytes land. Path traversal is impossible by
      construction, and `_resolve` still refuses it as a second line of defence.
    """

    def __init__(self, root: Path) -> None:
        self.root = (root / "evidence").resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    # -- path safety --------------------------------------------------------
    def _resolve(self, key: str) -> Path:
        """Turn a relative key into an absolute path that is provably inside root."""
        pure = PurePosixPath(key)
        if pure.is_absolute() or ".." in pure.parts:
            # Unreachable through our own writer; kept because a future caller may pass
            # a key that came from somewhere less trustworthy.
            raise StorageFailureError("invalid storage key")

        candidate = (self.root / key).resolve()
        if not candidate.is_relative_to(self.root):
            raise StorageFailureError("storage key escapes the storage root")
        return candidate

    # -- write --------------------------------------------------------------
    def save(
        self,
        stream: BinaryIO,
        *,
        project_id: int,
        extension: str,
        max_bytes: int,
        content_type: str | None = None,
    ) -> StoredObject:
        """Stream `stream` to disk while hashing it and enforcing the size limit.

        Three properties that matter more than they look:

        * the checksum is computed **while** writing, so the file is read once;
        * the size limit is enforced **during** the copy, so a 5 GB upload cannot fill
          the disk before being rejected;
        * a failure of any kind removes the partial file, so a rejected upload leaves
          nothing behind. Half a file that no database row points at is a leak that
          only shows up months later as "why is this disk full?".

        `content_type` is accepted for interface parity with S3 and ignored: a file on
        disk has no content type, and the database already stores the validated MIME.
        """
        del content_type  # unused by the filesystem backend
        key = f"{project_id}/{uuid4().hex}{extension}"
        target = self._resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)

        digest = hashlib.sha256()
        size = 0

        try:
            # "xb" = create exclusively. A key collision is a bug, not something to
            # silently overwrite somebody else's evidence over.
            with target.open("xb") as destination:
                while chunk := stream.read(CHUNK_SIZE):
                    size += len(chunk)
                    if size > max_bytes:
                        raise StorageTooLargeError(
                            f"upload exceeds {max_bytes} bytes"
                        )
                    digest.update(chunk)
                    destination.write(chunk)
        except BaseException:
            target.unlink(missing_ok=True)
            raise

        if size == 0:
            target.unlink(missing_ok=True)
            raise StorageFailureError("refusing to store an empty file")

        # fsync makes the write durable before the database row claims the file exists.
        # Without it a crash can leave a committed row pointing at a truncated file.
        self._fsync(target)

        return StoredObject(key=key, size=size, checksum=digest.hexdigest())

    @staticmethod
    def _fsync(path: Path) -> None:
        try:
            descriptor = os.open(path, os.O_RDONLY)
        except OSError:  # pragma: no cover - platform specific
            return
        try:
            os.fsync(descriptor)
        except OSError:  # pragma: no cover - not supported on every filesystem
            pass
        finally:
            os.close(descriptor)

    # -- read ---------------------------------------------------------------
    def iter_chunks(self, key: str) -> Iterator[bytes]:
        """Yield the stored bytes in chunks, always closing the handle.

        `with` inside a generator is what guarantees the descriptor is released even
        if the client disconnects mid-download (the generator is then closed by
        Starlette, which raises GeneratorExit inside this block).
        """
        path = self._resolve(key)
        try:
            with path.open("rb") as handle:
                while chunk := handle.read(CHUNK_SIZE):
                    yield chunk
        except FileNotFoundError as exc:
            raise StorageFailureError("stored object is missing") from exc
        except OSError as exc:
            raise StorageFailureError(f"could not read stored object: {exc.errno}") from exc

    def exists(self, key: str) -> bool:
        try:
            return self._resolve(key).is_file()
        except StorageFailureError:
            return False

    # -- delete -------------------------------------------------------------
    def delete(self, key: str) -> bool:
        """Remove the object. Missing is not an error - the goal state is "gone"."""
        path = self._resolve(key)
        try:
            path.unlink()
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise StorageFailureError(f"could not delete stored object: {exc.errno}") from exc

        self._prune(path.parent)
        return True

    def _prune(self, directory: Path) -> None:
        """Remove a per-project folder once its last file is gone.

        Cosmetic, but it keeps the storage tree an honest mirror of the database: a
        folder exists only while it has evidence in it. `rmdir` refuses a non-empty
        directory, which is exactly the race-safe behaviour we want - a concurrent
        upload simply keeps the folder, and the failure is ignored on purpose.
        """
        if directory == self.root:
            return
        try:
            directory.rmdir()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Factory - the only place that knows which backend is in use
# ---------------------------------------------------------------------------
class StorageConfigurationError(StorageError):
    """The configured backend cannot be built (missing bucket, missing driver)."""


def get_storage() -> StorageBackend:
    """Return the configured backend.

    Not cached on purpose: the object holds no connection pool (unlike a database
    engine), constructing it costs a `mkdir` at most, and reading the setting on every
    call is what lets tests point storage at a temporary directory.

    The S3 import is inside the branch so boto3 is an *optional* dependency: a
    deployment that never sets STORAGE_BACKEND=s3 does not need it installed.
    """
    if settings.storage_backend.strip().lower() == "s3":
        from app.services.s3_storage import build_s3_storage

        return build_s3_storage()
    return LocalFileStorage(settings.absolute_storage_dir)


def describe_storage() -> dict[str, str]:
    """One-line description of the active backend, for the startup log.

    Deliberately contains no credential, no endpoint query string and no bucket
    policy - only what an operator needs to confirm which backend is live.
    """
    if settings.uses_s3:
        return {
            "backend": "s3",
            "bucket": settings.s3_bucket,
            "prefix": settings.s3_prefix.strip("/"),
            "region": settings.s3_region,
        }
    return {"backend": "local", "root": str(settings.absolute_storage_dir)}
