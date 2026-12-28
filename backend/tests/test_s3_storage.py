"""S3-compatible storage backend (Phase B), tested against moto's in-process S3.

WHY MOTO, AND WHAT IT DOES NOT PROVE
------------------------------------
`moto` runs an S3 implementation inside the test process: no AWS account, no bucket,
no credentials, nothing to clean up, and it is fast enough to run in CI. It exercises
the real boto3 client - request signing, parameters, error shapes, metadata - so a
wrong parameter name or a missing `ExtraArgs` fails here exactly as it would on AWS.

It is not AWS. Bucket policies, IAM, KMS key permissions and cross-region behaviour
are *not* covered by these tests and the guide says so; those are checked by the
Terraform plan and by a one-off staging run, not here.

KANNADA: moto ಎಂಬುದು ನಿಜವಾದ AWS ಇಲ್ಲದೆ, ನಮ್ಮ ಗಣಕದ ಒಳಗೇ S3 ನಂತೆ ವರ್ತಿಸುವ ಸಾಧನ. ಬකೆಟ್,
ಖಾತೆ, ಕೀ ಏನೂ ಬೇಕಿಲ್ಲ. boto3 ನಿಜವಾಗಿ ಕರೆಯುವುದರಿಂದ ತಪ್ಪು parameter ಹಿಡಿಯುತ್ತದೆ. ಆದರೆ ಇದು
ನಿಜವಾದ AWS ಅಲ್ಲ - IAM/KMS ಅನುಮತಿಗಳನ್ನು ಇಲ್ಲಿ ಪರೀಕ್ಷಿಸಿಲ್ಲ ಎಂದು ದಾಖಲೆಯಲ್ಲಿ ಸ್ಪಷ್ಟವಾಗಿ ಬರೆದಿದೆ.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

boto3 = pytest.importorskip("boto3")
pytest.importorskip("moto")

from app.core.config import settings
from app.models.user import User
from app.services import s3_storage
from app.services.s3_storage import S3Storage, build_s3_storage
from app.services.storage import (
    LocalFileStorage,
    StorageConfigurationError,
    StorageFailureError,
    StorageTooLargeError,
    get_storage,
)

BUCKET = "transitionproof-test-bucket"
REGION = "ap-south-1"
PROJECTS = "/api/v1/projects"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def s3_client() -> Iterator[object]:
    """An in-process S3 with one empty bucket in ap-south-1."""
    from moto import mock_aws

    with mock_aws():
        client = boto3.client("s3", region_name=REGION)
        client.create_bucket(
            Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": REGION}
        )
        yield client


@pytest.fixture
def s3_storage_instance(s3_client: object) -> S3Storage:
    return S3Storage(bucket=BUCKET, prefix="evidence", client=s3_client)


@pytest.fixture
def s3_settings(s3_client: object, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point the whole application at the moto bucket.

    `_build_client` is patched rather than the settings alone: every caller goes
    through `get_storage()` -> `build_s3_storage()` -> `_build_client()`, so this is
    the single seam that makes the *real* upload path talk to moto.
    """
    monkeypatch.setattr(settings, "storage_backend", "s3")
    monkeypatch.setattr(settings, "s3_bucket", BUCKET)
    monkeypatch.setattr(settings, "s3_prefix", "evidence")
    monkeypatch.setattr(settings, "s3_region", REGION)
    monkeypatch.setattr(settings, "s3_endpoint_url", None)
    monkeypatch.setattr(settings, "s3_kms_key_id", None)
    monkeypatch.setattr(s3_storage, "_build_client", lambda: s3_client)
    yield


def _keys(client: object) -> list[str]:
    response = client.list_objects_v2(Bucket=BUCKET)  # type: ignore[attr-defined]
    return sorted(item["Key"] for item in response.get("Contents", []))


def _project_body(name: str) -> dict[str, object]:
    return {
        "project_name": name,
        "source_environment": "On-Premises Linux Server",
        "target_environment": "AWS EC2",
        "application_name": "shop.example.com",
        "database_type": "MySQL",
    }


# ---------------------------------------------------------------------------
# 1. Round trip and key layout
# ---------------------------------------------------------------------------
def test_save_and_read_back_the_same_bytes(s3_storage_instance: S3Storage) -> None:
    payload = b"hello evidence" * 100
    stored = s3_storage_instance.save(
        io.BytesIO(payload), project_id=7, extension=".txt", max_bytes=10_000
    )

    assert stored.size == len(payload)
    assert stored.checksum == hashlib.sha256(payload).hexdigest()
    assert b"".join(s3_storage_instance.iter_chunks(stored.key)) == payload


def test_key_layout_matches_the_filesystem_layout(s3_storage_instance: S3Storage) -> None:
    stored = s3_storage_instance.save(
        io.BytesIO(b"x"), project_id=42, extension=".pdf", max_bytes=100
    )
    prefix, project, name = stored.key.split("/")
    assert prefix == "evidence"
    assert project == "42"
    assert name.endswith(".pdf")
    assert len(name) == 32 + len(".pdf")  # uuid4 hex + extension


def test_two_saves_of_identical_bytes_get_different_keys(
    s3_storage_instance: S3Storage,
) -> None:
    """The checksum dedupe lives in the database; storage must never overwrite."""
    first = s3_storage_instance.save(io.BytesIO(b"same"), project_id=1, extension=".txt", max_bytes=100)
    second = s3_storage_instance.save(io.BytesIO(b"same"), project_id=1, extension=".txt", max_bytes=100)
    assert first.key != second.key
    assert first.checksum == second.checksum


def test_empty_prefix_still_produces_a_project_scoped_key(s3_client: object) -> None:
    storage = S3Storage(bucket=BUCKET, prefix="", client=s3_client)
    stored = storage.save(io.BytesIO(b"x"), project_id=3, extension=".csv", max_bytes=100)
    assert stored.key.startswith("3/")


# ---------------------------------------------------------------------------
# 2. Object metadata
# ---------------------------------------------------------------------------
def test_metadata_and_content_type_are_stored(s3_client: object, s3_storage_instance: S3Storage) -> None:
    stored = s3_storage_instance.save(
        io.BytesIO(b"%PDF-1.4 mini"),
        project_id=5,
        extension=".pdf",
        max_bytes=1000,
        content_type="application/pdf",
    )
    head = s3_client.head_object(Bucket=BUCKET, Key=stored.key)  # type: ignore[attr-defined]
    assert head["ContentType"] == "application/pdf"
    assert head["Metadata"]["sha256"] == stored.checksum
    assert head["Metadata"]["size-bytes"] == str(stored.size)
    assert head["Metadata"]["project-id"] == "5"


def test_content_type_is_guessed_when_the_caller_does_not_say(s3_client: object, s3_storage_instance: S3Storage) -> None:
    stored = s3_storage_instance.save(
        io.BytesIO(b"%PDF-1.4 mini"), project_id=5, extension=".pdf", max_bytes=1000
    )
    head = s3_client.head_object(Bucket=BUCKET, Key=stored.key)  # type: ignore[attr-defined]
    assert head["ContentType"] == "application/pdf"


def test_kms_key_is_requested_when_configured(s3_client: object) -> None:
    storage = S3Storage(bucket=BUCKET, prefix="evidence", client=s3_client, kms_key_id="alias/aws/s3")
    stored = storage.save(io.BytesIO(b"x"), project_id=1, extension=".txt", max_bytes=100)
    head = s3_client.head_object(Bucket=BUCKET, Key=stored.key)  # type: ignore[attr-defined]
    assert head["ServerSideEncryption"] == "aws:kms"


# ---------------------------------------------------------------------------
# 3. Refusals: empty, oversized, missing
# ---------------------------------------------------------------------------
def test_empty_file_is_refused_and_nothing_is_stored(s3_client: object, s3_storage_instance: S3Storage) -> None:
    with pytest.raises(StorageFailureError):
        s3_storage_instance.save(io.BytesIO(b""), project_id=1, extension=".txt", max_bytes=100)
    assert _keys(s3_client) == []


def test_oversized_file_is_refused_before_anything_is_uploaded(s3_client: object, s3_storage_instance: S3Storage) -> None:
    with pytest.raises(StorageTooLargeError):
        s3_storage_instance.save(
            io.BytesIO(b"a" * 101), project_id=1, extension=".txt", max_bytes=100
        )
    assert _keys(s3_client) == [], "the limit must be enforced before the upload starts"


def test_reading_a_missing_object_raises_storage_failure(s3_storage_instance: S3Storage) -> None:
    with pytest.raises(StorageFailureError):
        list(s3_storage_instance.iter_chunks("evidence/1/does-not-exist.txt"))


def test_exists_reflects_reality(s3_storage_instance: S3Storage) -> None:
    stored = s3_storage_instance.save(io.BytesIO(b"x"), project_id=1, extension=".txt", max_bytes=100)
    assert s3_storage_instance.exists(stored.key) is True
    assert s3_storage_instance.exists("evidence/1/nope.txt") is False


def test_delete_is_idempotent(s3_client: object, s3_storage_instance: S3Storage) -> None:
    stored = s3_storage_instance.save(io.BytesIO(b"x"), project_id=1, extension=".txt", max_bytes=100)
    assert s3_storage_instance.delete(stored.key) is True
    assert s3_storage_instance.exists(stored.key) is False
    assert s3_storage_instance.delete(stored.key) is False
    assert _keys(s3_client) == []


# ---------------------------------------------------------------------------
# 4. Path traversal and prefix escape
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad_key",
    [
        "../other/1/file.txt",  # parent traversal
        "evidence/1/../../other/file.txt",  # traversal in the middle
        "/evidence/1/file.txt",  # absolute
        "evidence\\1\\file.txt",  # Windows separator
        "evidence/1/./file.txt",  # dot segment
        "evidence//1/file.txt",  # empty segment collapsed by a path library
        "evidence/1/file.txt/",  # trailing slash
        "",  # empty
    ],
)
def test_traversal_shaped_keys_are_refused(s3_storage_instance: S3Storage, bad_key: str) -> None:
    with pytest.raises(StorageFailureError):
        list(s3_storage_instance.iter_chunks(bad_key))
    with pytest.raises(StorageFailureError):
        s3_storage_instance.delete(bad_key)
    assert s3_storage_instance.exists(bad_key) is False


def test_a_key_outside_the_configured_prefix_is_refused(s3_storage_instance: S3Storage) -> None:
    with pytest.raises(StorageFailureError):
        list(s3_storage_instance.iter_chunks("other-prefix/1/file.txt"))


def test_key_for_rejects_a_bad_extension_and_project_id(s3_storage_instance: S3Storage) -> None:
    with pytest.raises(StorageFailureError):
        s3_storage_instance.key_for(project_id=1, extension="../../etc/passwd")
    with pytest.raises(StorageFailureError):
        s3_storage_instance.key_for(project_id=0, extension=".txt")


# ---------------------------------------------------------------------------
# 5. Configuration and the factory
# ---------------------------------------------------------------------------
def test_selecting_s3_without_a_bucket_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "storage_backend", "s3")
    monkeypatch.setattr(settings, "s3_bucket", "")
    with pytest.raises(StorageConfigurationError):
        get_storage()


def test_unknown_addressing_style_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "storage_backend", "s3")
    monkeypatch.setattr(settings, "s3_bucket", BUCKET)
    monkeypatch.setattr(settings, "s3_addressing_style", "weird")
    with pytest.raises(StorageConfigurationError):
        build_s3_storage()


def test_settings_rejects_an_unknown_backend() -> None:
    with pytest.raises(ValueError, match="STORAGE_BACKEND"):
        settings.__class__(storage_backend="S4")


def test_settings_rejects_s3_without_a_bucket() -> None:
    with pytest.raises(ValueError, match="S3_BUCKET"):
        settings.__class__(storage_backend="s3", s3_bucket="")


def test_factory_returns_s3_when_selected(s3_settings: None) -> None:
    assert isinstance(get_storage(), S3Storage)


def test_factory_still_returns_the_filesystem_by_default(
    isolated_storage: object,
) -> None:
    assert isinstance(get_storage(), LocalFileStorage)


def test_describe_storage_names_the_backend_without_secrets(s3_settings: None) -> None:
    from app.services.storage import describe_storage

    description = describe_storage()
    assert description["backend"] == "s3"
    assert description["bucket"] == BUCKET
    assert "aws_access_key_id" not in str(description).lower()


def test_switching_backends_copies_nothing(tmp_path: object, s3_client: object, s3_settings: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """The contract: a backend change is a pointer change, never a data migration."""
    local_root = tmp_path / "storage"  # type: ignore[operator]
    monkeypatch.setattr(settings, "storage_dir", local_root)

    # A file that exists on the local backend.
    local = LocalFileStorage(local_root)
    local_object = local.save(io.BytesIO(b"on disk"), project_id=1, extension=".txt", max_bytes=100)

    # Now switch to S3: the bucket is empty and the old file is untouched.
    storage = get_storage()
    assert isinstance(storage, S3Storage)
    assert _keys(s3_client) == []
    assert "".join(chunk.decode() for chunk in local.iter_chunks(local_object.key)) == "on disk"
    assert storage.exists(local_object.key) is False


def test_health_check_uses_head_bucket(s3_settings: None) -> None:
    storage = get_storage()
    assert isinstance(storage, S3Storage)
    storage.check()  # must not raise for an existing bucket


def test_health_check_raises_for_a_missing_bucket(s3_client: object) -> None:
    storage = S3Storage(bucket="no-such-bucket-xyz", prefix="evidence", client=s3_client)
    with pytest.raises(StorageFailureError):
        storage.check()


# ---------------------------------------------------------------------------
# 6. Through the real API: upload and download on S3
# ---------------------------------------------------------------------------
def test_upload_and_download_through_the_api_on_s3(
    s3_settings: None,
    s3_client: object,
    engineer_client: TestClient,
) -> None:
    created = engineer_client.post(PROJECTS, json=_project_body("S3 upload probe"))
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]

    payload = b"col1,col2\n1,2\n"
    upload = engineer_client.post(
        f"{PROJECTS}/{project_id}/evidence",
        files={"file": ("data.csv", io.BytesIO(payload), "text/csv")},
        data={"category": "other"},
    )
    assert upload.status_code == 201, upload.text
    evidence = upload.json()

    keys = _keys(s3_client)
    assert len(keys) == 1
    assert keys[0].startswith(f"evidence/{project_id}/")
    assert keys[0].endswith(".csv")

    head = s3_client.head_object(Bucket=BUCKET, Key=keys[0])  # type: ignore[attr-defined]
    assert head["ContentLength"] == len(payload)
    assert head["Metadata"]["sha256"] == evidence["checksum"]

    download = engineer_client.get(f"/api/v1/evidence/{evidence['id']}/download")
    assert download.status_code == 200
    assert download.content == payload
    assert download.headers["x-content-type-options"] == "nosniff"


def test_duplicate_upload_on_s3_removes_the_second_object(
    s3_settings: None,
    s3_client: object,
    engineer_client: TestClient,
) -> None:
    created = engineer_client.post(PROJECTS, json=_project_body("S3 duplicate probe"))
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]

    def _upload() -> object:
        return engineer_client.post(
            f"{PROJECTS}/{project_id}/evidence",
            files={"file": ("data.csv", io.BytesIO(b"a,b\n1,2\n"), "text/csv")},
            data={"category": "other"},
        )

    assert _upload().status_code == 201  # type: ignore[union-attr]
    second = _upload()
    assert second.status_code == 409  # type: ignore[union-attr]
    assert len(_keys(s3_client)) == 1, "the duplicate's object must be deleted again"


def test_admin_delete_removes_the_s3_object(
    s3_settings: None,
    s3_client: object,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    created = admin_client.post(PROJECTS, json=_project_body("S3 delete probe"))
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]

    upload = admin_client.post(
        f"{PROJECTS}/{project_id}/evidence",
        files={"file": ("data.csv", io.BytesIO(b"a,b\n1,2\n"), "text/csv")},
        data={"category": "other"},
    )
    assert upload.status_code == 201, upload.text
    assert len(_keys(s3_client)) == 1

    deleted = admin_client.delete(f"/api/v1/evidence/{upload.json()['id']}")
    assert deleted.status_code == 204
    assert _keys(s3_client) == []


def test_switching_back_reports_the_evidence_as_missing(
    s3_settings: None,
    s3_client: object,
    engineer_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    isolated_storage: object,
) -> None:
    """A row written on S3 is honestly reported missing once the backend is local."""
    created = engineer_client.post(PROJECTS, json=_project_body("S3 missing probe"))
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]
    upload = engineer_client.post(
        f"{PROJECTS}/{project_id}/evidence",
        files={"file": ("data.csv", io.BytesIO(b"a,b\n1,2\n"), "text/csv")},
        data={"category": "other"},
    )
    assert upload.status_code == 201, upload.text
    evidence_id = upload.json()["id"]

    monkeypatch.setattr(settings, "storage_backend", "local")
    download = engineer_client.get(f"/api/v1/evidence/{evidence_id}/download")
    assert download.status_code == 404
    assert download.json()["error"]["code"] == "storage_missing"


def test_custom_endpoint_region_auto_and_path_style_reach_boto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Cloudflare R2 / MinIO shape: endpoint URL, region "auto", path addressing.

    No request is made here - only the client is constructed - but this is the seam
    that decides where the S3 backend sends its calls. If the endpoint or the
    addressing style were dropped, an R2 deployment would silently be pointed at an
    AWS bucket instead of the configured one.
    """
    pytest.importorskip("boto3")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret")
    endpoint = "https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com"
    monkeypatch.setattr(settings, "s3_region", "auto")
    monkeypatch.setattr(settings, "s3_endpoint_url", endpoint)
    monkeypatch.setattr(settings, "s3_addressing_style", "path")

    client = s3_storage._build_client()

    assert client.meta.endpoint_url.rstrip("/") == endpoint
    assert client.meta.region_name == "auto"
    assert client.meta.config.s3 == {"addressing_style": "path"}
