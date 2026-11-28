"""File validation: decide whether an upload is acceptable, before it is stored.

THE ONE RULE THIS MODULE EXISTS FOR
-----------------------------------
**Never trust anything the client says about a file.**

A browser sends a filename and a `Content-Type` with every upload. Both are chosen by
the client. An attacker can send `payload.exe` named `report.pdf` with
`Content-Type: application/pdf`, and a server that believes it will happily store a
Windows executable inside a folder that some other tool later reads as documents.

So three independent checks, and all three must pass:

1. **extension** - is `.pdf` a type we accept at all?
2. **declared MIME type** - is the claimed type consistent with that extension? (This
   catches a mislabelled upload, and a client lying about the type.)
3. **actual bytes** - do the first bytes match the file's real signature? (This catches
   the tampered upload, because bytes cannot lie.)

KANNADA: Client ಹೇಳುವ ಹೆಸರು ಮತ್ತು ಪ್ರಕಾರ ಎರಡನ್ನೂ ನಂಬಬಾರದು. ಮೂರು ಪರಿಶೀಲನೆ: (1) extension
ಸರಿಯೇ, (2) client ಹೇಳುವ MIME ಆ extension ಗೆ ಹೊಂದುತ್ತದೆಯೇ, (3) ಫೈಲ್‌ನ ಮೊದಲ ಬೈಟ್‌ಗಳು
(real signature) ಹೊಂದುತ್ತವೆಯೇ. ಮೂರೂ ಆದ ಮೇಲೆಯೇ ಫೈಲ್ ಒಳಗೆ ಬರುತ್ತದೆ.
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Final

from app.core.config import settings
from app.core.errors import FileValidationError
from app.core.logging import get_logger

logger = get_logger(__name__)

# How many leading bytes we read to identify the file. 512 is enough for every
# signature in the table below and cheap enough to hold in memory.
HEAD_BYTES: Final[int] = 512

# A ZIP is not dangerous because it is a ZIP; it is dangerous because of what is
# inside and how far it expands. These two limits are the "appropriate validation"
# the brief asks for.
MAX_ARCHIVE_UNCOMPRESSED_BYTES: Final[int] = 200 * 1024 * 1024  # zip-bomb guard


@dataclass(frozen=True)
class FileTypeSpec:
    """Everything we need to know about one accepted file type."""

    extension: str  # canonical lower-case extension, with the dot
    canonical_mime: str  # what we store and return on download
    accepted_claims: frozenset[str]  # Content-Type values a client may legitimately send
    magic: tuple[bytes, ...] = ()  # byte signatures; empty means "text family"
    is_text: bool = False

    @property
    def is_archive(self) -> bool:
        return self.extension == ".zip"


# `application/octet-stream` means "bytes, type unspecified". It is not a type claim at
# all, and several mainstream clients send it for every upload (PowerShell's
# `Invoke-WebRequest -Form` and plain `curl -F` both do). Refusing it would block
# legitimate uploads while stopping no attacker - an attacker can send any Content-Type
# they like. So it is accepted as "client did not say", and the byte-signature check
# becomes the sole authority for those requests. A *specific* wrong claim (`.pdf` sent
# as `text/html`) is still refused, because that is evidence of a mislabelled file.
UNSPECIFIED_CLAIM: Final[str] = "application/octet-stream"


def _claims(*values: str) -> frozenset[str]:
    """Build an `accepted_claims` set that always tolerates the unspecified value."""
    return frozenset({*values, UNSPECIFIED_CLAIM})


# THE ALLOW-LIST. Nothing outside this table can be stored, which is why the default
# is deny: a new file type is a deliberate, reviewable code change.
FILE_TYPES: Final[dict[str, FileTypeSpec]] = {
    ".pdf": FileTypeSpec(
        extension=".pdf",
        canonical_mime="application/pdf",
        accepted_claims=_claims("application/pdf"),
        magic=(b"%PDF-",),
    ),
    ".png": FileTypeSpec(
        extension=".png",
        canonical_mime="image/png",
        accepted_claims=_claims("image/png"),
        magic=(b"\x89PNG\r\n\x1a\n",),
    ),
    ".jpg": FileTypeSpec(
        extension=".jpg",
        canonical_mime="image/jpeg",
        accepted_claims=_claims("image/jpeg", "image/jpg"),
        magic=(b"\xff\xd8\xff",),
    ),
    ".jpeg": FileTypeSpec(
        extension=".jpeg",
        canonical_mime="image/jpeg",
        accepted_claims=_claims("image/jpeg", "image/jpg"),
        magic=(b"\xff\xd8\xff",),
    ),
    ".txt": FileTypeSpec(
        extension=".txt",
        canonical_mime="text/plain",
        accepted_claims=_claims("text/plain"),
        is_text=True,
    ),
    ".csv": FileTypeSpec(
        extension=".csv",
        canonical_mime="text/csv",
        accepted_claims=_claims("text/csv", "application/csv", "text/plain", "application/vnd.ms-excel"),
        is_text=True,
    ),
    ".json": FileTypeSpec(
        extension=".json",
        canonical_mime="application/json",
        accepted_claims=_claims("application/json", "text/json", "text/plain"),
        is_text=True,
    ),
    ".zip": FileTypeSpec(
        extension=".zip",
        canonical_mime="application/zip",
        accepted_claims=_claims("application/zip", "application/x-zip-compressed", "multipart/x-zip"),
        # PK\x03\x04 = normal archive, PK\x05\x06 = empty archive, PK\x07\x08 = spanned
        magic=(b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"),
    ),
}

SUPPORTED_EXTENSIONS: Final[tuple[str, ...]] = tuple(sorted(FILE_TYPES))

# NEVER STORED, whatever the extension says. Kept as an explicit list so the refusal
# message can be specific ("executables are not evidence") instead of generic.
BLOCKED_EXTENSIONS: Final[frozenset[str]] = frozenset(
    {
        ".exe", ".dll", ".msi", ".scr", ".com", ".bat", ".cmd", ".ps1", ".vbs",
        ".js", ".jar", ".sh", ".bin", ".py", ".rb", ".php", ".pl",
    }
)

# Inside a ZIP: same idea, one level deep.
BLOCKED_ARCHIVE_MEMBERS: Final[frozenset[str]] = BLOCKED_EXTENSIONS | {".html", ".htm", ".svg"}


def normalise_filename(raw: str | None) -> str:
    """Return a safe *display* name, derived from whatever the client sent.

    This does **not** decide the storage path - that is a random key. It only
    produces the human-readable name we store in the database and show in the UI.
    Doing it here, once, means no later code has to guess whether a name is safe.

    Traversal attempts are neutered by construction: everything up to the last
    separator is discarded, so `../../etc/passwd` becomes `passwd`, which then fails
    the extension check on its own merits.
    """
    if not raw or not raw.strip():
        raise FileValidationError("A file name is required.", details={"rule": "missing_filename"})

    # Windows clients may send backslashes; normalise both separators.
    name = raw.replace("\\", "/").split("/")[-1]
    # Control characters and nulls have no business in a filename.
    name = "".join(character for character in name if character.isprintable()).strip()
    # Leading/trailing dots are invisible on Windows and confusing everywhere.
    name = name.strip(".")
    if not name:
        raise FileValidationError("A file name is required.", details={"rule": "missing_filename"})

    if len(name) > 255:
        # Keep the extension, cut the stem: a truncated name is still identifiable.
        suffix = Path(name).suffix[:20]
        name = name[: 255 - len(suffix)] + suffix

    return name


def _normalise_claim(content_type: str | None) -> str:
    """`text/csv; charset=utf-8` -> `text/csv`; missing becomes the generic value."""
    if not content_type:
        return "application/octet-stream"
    return content_type.split(";")[0].strip().lower()


def resolve_declared_type(file_name: str, claimed_mime: str | None) -> FileTypeSpec:
    """Validate the extension and the *claimed* MIME type together.

    Both checks happen here because neither is meaningful alone: `.pdf` with
    `text/html` is a mislabelled file, and `image/png` in a `.exe` is an attack.
    """
    extension = Path(file_name).suffix.lower()

    if extension in BLOCKED_EXTENSIONS:
        logger.info("upload_rejected reason=blocked_extension extension=%s", extension)
        raise FileValidationError(
            "Executable and script files are never accepted as evidence.",
            details={"rule": "blocked_extension", "extension": extension},
        )

    spec = FILE_TYPES.get(extension)
    if spec is None:
        raise FileValidationError(
            "Unsupported file type. Allowed: " + ", ".join(SUPPORTED_EXTENSIONS) + ".",
            details={"rule": "unsupported_extension", "extension": extension or None},
        )

    claim = _normalise_claim(claimed_mime)
    if claim not in spec.accepted_claims:
        logger.info(
            "upload_rejected reason=mime_mismatch extension=%s claimed=%s", extension, claim
        )
        raise FileValidationError(
            f"A {extension} file must be sent as one of: "
            + ", ".join(sorted(spec.accepted_claims))
            + f". The request declared '{claim}'.",
            details={"rule": "mime_mismatch", "claimed": claim, "extension": extension},
        )

    return spec


def _looks_like_text(head: bytes) -> bool:
    """True when the bytes decode as UTF-8 and contain no null bytes.

    A truncated multi-byte character at the 512-byte boundary is not a reason to
    reject a valid file, so up to three trailing bytes are trimmed before deciding.
    """
    if b"\x00" in head:
        return False
    for trim in range(4):
        try:
            head[: len(head) - trim if trim else len(head)].decode("utf-8")
            return True
        except UnicodeDecodeError:
            continue
    return False


def validate_signature(head: bytes, spec: FileTypeSpec) -> None:
    """Check that the actual bytes match the type the extension claims to be.

    This is the check that cannot be fooled by a client, because the bytes are the
    file. A `.pdf` whose first bytes are `\x89PNG` is a renamed image; an `.png` whose
    first bytes are `MZ` is a renamed Windows executable.
    """
    if not head:
        raise FileValidationError("The uploaded file is empty.", details={"rule": "empty_file"})

    if spec.magic and not head.startswith(spec.magic):
        logger.info("upload_rejected reason=signature_mismatch expected=%s", spec.extension)
        raise FileValidationError(
            f"The file content is not a valid {spec.extension} file "
            "(its signature does not match its extension).",
            details={"rule": "signature_mismatch", "extension": spec.extension},
        )

    if spec.is_text and not _looks_like_text(head):
        logger.info("upload_rejected reason=not_text extension=%s", spec.extension)
        raise FileValidationError(
            f"The file is not readable text, so it cannot be a {spec.extension} file.",
            details={"rule": "not_text", "extension": spec.extension},
        )


def validate_archive(stream: BinaryIO) -> None:
    """Open the ZIP's central directory and refuse dangerous or explosive archives.

    A ZIP is the one accepted type that can carry another file, so "it is a valid
    ZIP" is not enough:

    * an executable *inside* an archive is the same attack with one extra step;
    * a "zip bomb" is a few kilobytes that expand to gigabytes and fill the disk
      (a denial of service that a size check on the upload cannot catch).

    The archive is read from the upload's temporary file and the stream is rewound
    afterwards, so the caller can go on to store the bytes.
    """
    try:
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            members = archive.infolist()

            total_uncompressed = sum(member.file_size for member in members)
            if total_uncompressed > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
                raise FileValidationError(
                    "The archive expands to more than "
                    f"{MAX_ARCHIVE_UNCOMPRESSED_BYTES // (1024 * 1024)} MB and was refused.",
                    details={"rule": "archive_too_large", "bytes": total_uncompressed},
                )

            for member in members:
                member_path = PurePosixPath(member.filename)
                if member_path.is_absolute() or ".." in member_path.parts:
                    raise FileValidationError(
                        "The archive contains an unsafe path.",
                        details={"rule": "archive_path_traversal", "member": member.filename},
                    )
                if member_path.suffix.lower() in BLOCKED_ARCHIVE_MEMBERS:
                    raise FileValidationError(
                        "The archive contains an executable or script and was refused.",
                        details={"rule": "archive_blocked_member", "member": member.filename},
                    )
    except zipfile.BadZipFile as exc:
        raise FileValidationError(
            "The file is not a valid ZIP archive.", details={"rule": "bad_archive"}
        ) from exc
    finally:
        stream.seek(0)


def validate_json_document(stream: BinaryIO) -> None:
    """Optional extra check for `.json`: the whole document must parse.

    A JSON file that does not parse is not evidence of anything - it is a truncated
    download or a mislabelled file. Reading it fully is safe (the size limit has
    already been enforced by the storage layer in the same request).
    """
    try:
        stream.seek(0)
        json.loads(stream.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FileValidationError(
            "The file does not contain valid JSON.", details={"rule": "invalid_json"}
        ) from exc
    finally:
        stream.seek(0)


def max_upload_bytes() -> int:
    """The configured limit, read at call time so tests can override the setting."""
    return settings.upload_limit_bytes
