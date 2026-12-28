"""S3-compatible storage backend (AWS S3, MinIO, LocalStack).

WHY THIS FILE EXISTS
--------------------
Phase 6 put every file operation behind `StorageBackend` for exactly this day. The
evidence service still calls `save / iter_chunks / exists / delete` and does not know
which implementation answers. This module is the second implementation; switching is
one environment variable (`STORAGE_BACKEND=s3`).

WHAT IS DELIBERATELY *NOT* HERE
-------------------------------
* **No credentials.** boto3's own chain resolves `AWS_ACCESS_KEY_ID` /
  `AWS_SECRET_ACCESS_KEY`, `~/.aws/credentials`, or the ECS/EKS/EC2 instance role.
  Putting an access key in `Settings` would put it in the repository, in any dump of
  the settings object and in the error message that prints a bad config.
* **No migration.** Pointing the app at a bucket does not copy rows' bytes out of
  `./storage`, and pointing it back does not copy them in. A row whose bytes are in
  the other backend simply reports "missing" (`storage_missing`, 404 on download).
  Moving data is an explicit copy job an operator runs, never a side effect of a
  config change.
* **No public buckets, no ACLs.** Objects are uploaded without an `ACL` argument, so
  the bucket's own policy decides access. The application streams every download
  through an authorised endpoint; nothing hands out a public URL.

THE KEY LAYOUT
--------------
    <S3_PREFIX>/<project_id>/<uuid4-hex><extension>       e.g. evidence/12/9f3c....pdf
    (S3_PREFIX defaults to "evidence", so this matches the filesystem layout)

The same reasoning as the filesystem applies: the user's filename is never part of a
key, so no filename can steer where bytes land. `_checked_key` re-validates every key
that arrives for read/delete as a second line of defence.

The size limit is enforced *before* the upload starts: the stream is buffered into a
spooled temp file (memory up to 8 MiB, disk beyond) while it is hashed. S3's multipart
upload cannot be aborted mid-object in a way that guarantees nothing is stored, so
"check first, then send" is the only ordering that honours the same guarantee the
filesystem backend gives.

KANNADA: ಇದು S3 ಬದ್ದಲಿನ ಸಂಗ್ರಹ. ಫೈಲ್ ಎಲ್ಲಿ ಹೋಗುತ್ತದೆ ಎಂಬುದು evidence ಸೇವೆಗೆ ಗೊತ್ತಿಲ್ಲ.
ಕ್ರೆಡೆನ್ಶಿಯಲ್ ಈ ಫೈಲ್ ನಲ್ಲಿ ಇಲ್ಲ - boto3 ತನ್ನದೇ ಸುರಕ್ಷಿತ ದಾರಿಯಿಂದ (env ಅಥವಾ IAM role)
ಹುಡುಕಿಕೊಳ್ಳುತ್ತದೆ. ಬದಲಾವಣೆ ಮಾಡಿದರೆ ಹಳೆಯ ಫೈಲ್‌ಗಳು ತಾನಾಗಿಯೇ ಸ್ಥಳಾಂತರವಾಗುವುದಿಲ್ಲ.
"""

from __future__ import annotations

import hashlib
import mimetypes
import re
import tempfile
from collections.abc import Iterator
from typing import Any, BinaryIO
from uuid import uuid4

from app.core.config import settings
from app.core.logging import get_logger
from app.services.storage import (
    CHUNK_SIZE,
    StorageConfigurationError,
    StorageError,
    StorageFailureError,
    StorageTooLargeError,
    StoredObject,
)

logger = get_logger(__name__)

# Files up to 8 MiB are buffered in memory, larger ones spill to a temp file. Small
# uploads (the common case) therefore never touch the disk.
SPOOL_MAX_MEMORY = 8 * 1024 * 1024

# Extensions the filesystem backend could ever produce: a dot and 1-10 alphanumerics.
_EXTENSION_PATTERN = re.compile(r"^\.[A-Za-z0-9]{1,10}$")

# S3 error codes that mean "there is no such object" rather than "the call failed".
_MISSING_CODES = frozenset({"404", "NoSuchKey", "NotFound", "NoSuchBucket"})


class StorageNotInstalledError(StorageError):
    """boto3 is not installed but STORAGE_BACKEND=s3 was selected."""


class S3Storage:
    """`StorageBackend` implementation backed by an S3-compatible bucket."""

    def __init__(
        self,
        *,
        bucket: str,
        prefix: str,
        client: Any,
        kms_key_id: str | None = None,
    ) -> None:
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self._client = client
        self._kms_key_id = kms_key_id

    # -- key safety ---------------------------------------------------------
    def _checked_key(self, key: str) -> str:
        """Refuse any key that is not exactly `<prefix>/<numeric project>/<name>`.

        Five shapes are rejected here and asserted by the tests: absolute keys,
        any `..` segment, backslash separators (Windows-style traversal), keys that
        point at another prefix, and keys normalised by a path library (trailing
        slash, `//`, `./`). S3 itself is flat - `..` is just three characters in a key
        name and would not escape anything - but a key that reaches the object store
        must still be one only this module could have written, because the same key
        may be handed to a different tool later.
        """
        if not isinstance(key, str) or not key or "\x00" in key or "\\" in key:
            raise StorageFailureError("invalid storage key")
        if key.startswith("/") or ".." in key.split("/") or "." in key.split("/"):
            raise StorageFailureError("invalid storage key")
        # A path library is used only as an independent opinion on normalisation.
        normalised = "/".join(part for part in key.split("/") if part not in ("", "."))
        if normalised != key:
            raise StorageFailureError("invalid storage key")
        if self.prefix and not key.startswith(self.prefix + "/"):
            raise StorageFailureError("storage key escapes the configured prefix")
        return key

    def key_for(self, *, project_id: int, extension: str) -> str:
        """Build the key of a new object: `<prefix>/<project_id>/<uuid><ext>`."""
        if not isinstance(project_id, int) or project_id < 1:
            raise StorageFailureError("invalid project id for a storage key")
        if not _EXTENSION_PATTERN.match(extension or ""):
            raise StorageFailureError("invalid file extension for a storage key")
        stem = f"{uuid4().hex}{extension}"
        return f"{self.prefix}/{project_id}/{stem}" if self.prefix else f"{project_id}/{stem}"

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
        """Hash, size-check and upload one object. Nothing is stored if a check fails."""
        key = self.key_for(project_id=project_id, extension=extension)

        digest = hashlib.sha256()
        size = 0
        # Leaving the `with` closes the spool and deletes the temp file if one was made.
        with tempfile.SpooledTemporaryFile(max_size=SPOOL_MAX_MEMORY, mode="w+b") as spool:
            while chunk := stream.read(CHUNK_SIZE):
                size += len(chunk)
                if size > max_bytes:
                    raise StorageTooLargeError(f"upload exceeds {max_bytes} bytes")
                digest.update(chunk)
                spool.write(chunk)

            if size == 0:
                raise StorageFailureError("refusing to store an empty file")

            checksum = digest.hexdigest()
            spool.seek(0)

            extra: dict[str, Any] = {
                "ContentType": content_type or _guess_content_type(extension),
                "Metadata": {
                    # boto3 only accepts ASCII strings here; every value is one.
                    "sha256": checksum,
                    "size-bytes": str(size),
                    "project-id": str(project_id),
                },
            }
            if self._kms_key_id:
                extra["ServerSideEncryption"] = "aws:kms"
                extra["SSEKMSKeyId"] = self._kms_key_id

            try:
                self._client.upload_fileobj(spool, self.bucket, key, ExtraArgs=extra)
            except Exception as exc:
                # botocore raises ClientError / BotoCoreError / EndpointConnectionError -
                # all of them mean the same thing here: the object was not stored.
                logger.error(
                    "s3_upload_failed bucket=%s key=%s error=%s",
                    self.bucket,
                    key,
                    exc.__class__.__name__,
                )
                raise StorageFailureError("could not upload the object to S3") from exc

        return StoredObject(key=key, size=size, checksum=checksum)

    # -- read ---------------------------------------------------------------
    def iter_chunks(self, key: str) -> Iterator[bytes]:
        """Stream an object's bytes from S3 without loading it into memory."""
        checked = self._checked_key(key)
        try:
            response = self._client.get_object(Bucket=self.bucket, Key=checked)
        except Exception as exc:
            if _is_missing(exc):
                raise StorageFailureError("stored object is missing") from exc
            logger.error(
                "s3_read_failed bucket=%s key=%s error=%s",
                self.bucket,
                checked,
                exc.__class__.__name__,
            )
            raise StorageFailureError("could not read the stored object") from exc

        body = response["Body"]
        try:
            yield from body.iter_chunks(chunk_size=CHUNK_SIZE)
        finally:
            body.close()

    def exists(self, key: str) -> bool:
        try:
            checked = self._checked_key(key)
        except StorageFailureError:
            return False
        try:
            self._client.head_object(Bucket=self.bucket, Key=checked)
        except Exception as exc:
            if _is_missing(exc):
                return False
            raise StorageFailureError("could not check the stored object") from exc
        return True

    # -- delete -------------------------------------------------------------
    def delete(self, key: str) -> bool:
        """Remove the object. Missing is not an error - the goal state is "gone"."""
        checked = self._checked_key(key)
        if not self.exists(checked):
            return False
        try:
            self._client.delete_object(Bucket=self.bucket, Key=checked)
        except Exception as exc:
            logger.error(
                "s3_delete_failed bucket=%s key=%s error=%s",
                self.bucket,
                checked,
                exc.__class__.__name__,
            )
            raise StorageFailureError("could not delete the stored object") from exc
        return True

    # -- health -------------------------------------------------------------
    def check(self) -> None:
        """Head the bucket. Raises StorageError when it is not reachable."""
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except Exception as exc:
            raise StorageFailureError("the configured bucket is not reachable") from exc


def _is_missing(exc: Exception) -> bool:
    """True when a botocore error means "not there" rather than "call failed"."""
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    code = str(response.get("Error", {}).get("Code", ""))
    status = str(response.get("ResponseMetadata", {}).get("HTTPStatusCode", ""))
    return code in _MISSING_CODES or status == "404"


def _guess_content_type(extension: str) -> str:
    """Best-effort MIME type when the caller did not pass the validated one."""
    guessed, _ = mimetypes.guess_type(f"file{extension}")
    return guessed or "application/octet-stream"


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------
def build_s3_storage(*, client: Any | None = None) -> S3Storage:
    """Build the S3 backend from settings (or from an injected client in tests).

    Fails loudly when the backend is selected but unusable - boto3 missing, bucket
    empty, addressing style unknown. A silent fallback to the filesystem would put
    evidence somewhere the operator does not expect.
    """
    bucket = settings.s3_bucket.strip()
    if not bucket:
        raise StorageConfigurationError("S3_BUCKET must be set when STORAGE_BACKEND=s3")

    if client is None:
        client = _build_client()

    return S3Storage(
        bucket=bucket,
        prefix=settings.s3_prefix,
        client=client,
        kms_key_id=(settings.s3_kms_key_id or "").strip() or None,
    )


def _build_client() -> Any:
    """Create one boto3 S3 client from the standard credential chain."""
    try:
        import boto3
        from botocore.config import Config
    except ModuleNotFoundError as exc:  # pragma: no cover - depends on the install
        raise StorageNotInstalledError(
            "STORAGE_BACKEND=s3 needs boto3. Install the optional extra: "
            "pip install -r requirements-s3.txt"
        ) from exc

    style = settings.s3_addressing_style.strip().lower() or "auto"
    if style not in {"auto", "path", "virtual"}:
        raise StorageConfigurationError(
            "S3_ADDRESSING_STYLE must be auto, path or virtual"
        )

    config = Config(
        signature_version="s3v4",
        s3={"addressing_style": "path" if style == "path" else "auto"},
        retries={"max_attempts": 3, "mode": "standard"},
        connect_timeout=5,
        read_timeout=30,
        # Newer botocore sends this by default; pinned so behaviour is explicit.
        request_checksum_calculation="when_supported",
    )
    return boto3.session.Session().client(
        "s3",
        region_name=settings.s3_region,
        endpoint_url=(settings.s3_endpoint_url or "").strip() or None,
        config=config,
    )
