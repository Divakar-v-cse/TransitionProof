"""Evidence upload, storage and permissions - the Phase 6 contract, asserted over HTTP.

WHY THESE TESTS ARE MOSTLY NEGATIVE
-----------------------------------
A working upload is one test. Everything else here is a refusal: wrong type, lying MIME
type, tampered signature, oversized file, duplicate bytes, someone else's project id,
someone else's evidence id, an engineer editing another engineer's upload.

That ratio is not pessimism. File upload is the part of a web application where an
attacker supplies the payload, so the value of the feature is defined by what it refuses.

KANNADA: ಇಲ್ಲಿ ಬಹುತೇಕ test ಗಳು "ಒಪ್ಪಬೇಡ" ಎಂದು ಪರಿಶೀಲಿಸುತ್ತವೆ - ತಪ್ಪು ಪ್ರಕಾರ, ಸುಳ್ಳು MIME,
ಬದಲಾದ signature, ದೊಡ್ಡ ಫೈಲ್, ನಕಲಿ upload, ಬೇರೆಯವರ project/evidence id. ಫೈಲ್ upload ನಲ್ಲಿ
ಎಲ್ಲಾ input ಅನ್ನೂ ಶತ್ರು ಕೊಡುತ್ತಾನೆ; ಹಾಗಾಗಿ ಸುರಕ್ಷತೆ ಎಂದರೆ ಏನನ್ನು ನಿರಾಕರಿಸುತ್ತದೆ ಎಂಬುದೇ.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.enums import UserRole
from app.models.user import User
from app.services.storage import LocalFileStorage, StorageTooLargeError

PROJECTS = "/api/v1/projects"
EVIDENCE = "/api/v1/evidence"

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
CSV_BYTES = b"host,status\nweb-01,ok\nweb-02,ok\n"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _project_body(name: str) -> dict[str, object]:
    return {
        "project_name": name,
        "source_environment": "On-Premises Linux Server",
        "target_environment": "AWS EC2",
        "application_name": "shop.example.com",
        "database_type": "MySQL",
    }


def _create_project(
    client: TestClient, name: str = "Checkout cutover", headers: dict[str, str] | None = None
) -> dict:
    response = client.post(PROJECTS, json=_project_body(name), headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _upload(
    client: TestClient,
    project_id: int,
    *,
    name: str = "validation-report.pdf",
    content: bytes = PDF_BYTES,
    content_type: str = "application/pdf",
    category: str = "validation_report",
    description: str | None = "Load test summary",
    headers: dict[str, str] | None = None,
):
    data = {"category": category}
    if description is not None:
        data["description"] = description
    return client.post(
        f"{PROJECTS}/{project_id}/evidence",
        files={"file": (name, content, content_type)},
        data=data,
        headers=headers,
    )


def _stored_files(storage_root: Path) -> list[Path]:
    evidence_dir = storage_root / "evidence"
    if not evidence_dir.exists():
        return []
    return sorted(path for path in evidence_dir.rglob("*") if path.is_file())


def _zip_with(member_name: str, payload: bytes = b"MZ\x90\x00") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(member_name, payload)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# 1. Upload
# ---------------------------------------------------------------------------
def test_upload_returns_201_with_complete_metadata(
    admin_client: TestClient, isolated_storage: Path
) -> None:
    project = _create_project(admin_client)

    response = _upload(admin_client, project["id"])

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["project_id"] == project["id"]
    assert body["file_name"] == "validation-report.pdf"
    assert body["file_type"] == "application/pdf"
    assert body["file_size"] == len(PDF_BYTES)
    assert body["category"] == "validation_report"
    assert body["description"] == "Load test summary"
    assert body["uploaded_by"] > 0
    assert body["uploaded_by_username"]
    assert body["created_at"].endswith("Z")
    assert _stored_files(isolated_storage), "the bytes must actually be on disk"


def test_response_never_exposes_the_storage_location(admin_client: TestClient) -> None:
    """A whitelist, not a filter: the key is absent from the schema entirely."""
    project = _create_project(admin_client)
    body = _upload(admin_client, project["id"]).json()

    assert "storage_key" not in body
    assert set(body) == {
        "id",
        "project_id",
        "file_name",
        "file_type",
        "file_size",
        "category",
        "description",
        "checksum",
        "uploaded_by",
        "uploaded_by_username",
        "created_at",
        "updated_at",
    }


def test_checksum_is_the_sha256_of_the_stored_bytes(
    admin_client: TestClient, isolated_storage: Path
) -> None:
    project = _create_project(admin_client)
    body = _upload(admin_client, project["id"], name="inventory.csv", content=CSV_BYTES,
                   content_type="text/csv", category="source_infrastructure").json()

    assert body["checksum"] == hashlib.sha256(CSV_BYTES).hexdigest()
    assert len(body["checksum"]) == 64

    stored = _stored_files(isolated_storage)[0]
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == body["checksum"]


def test_stored_name_is_not_the_uploaded_name(
    admin_client: TestClient, isolated_storage: Path
) -> None:
    """The user's filename is metadata only; the path is a random key."""
    project = _create_project(admin_client)
    _upload(admin_client, project["id"], name="very-identifiable-name.pdf")

    stored = _stored_files(isolated_storage)
    assert len(stored) == 1
    assert stored[0].name != "very-identifiable-name.pdf"
    assert "very-identifiable-name" not in str(stored[0])
    assert stored[0].suffix == ".pdf", "the extension is kept so files stay identifiable"


def test_upload_without_category_is_rejected(admin_client: TestClient) -> None:
    project = _create_project(admin_client)

    response = admin_client.post(
        f"{PROJECTS}/{project['id']}/evidence",
        files={"file": ("a.pdf", PDF_BYTES, "application/pdf")},
    )

    assert response.status_code == 422


def test_unknown_category_is_rejected(admin_client: TestClient) -> None:
    project = _create_project(admin_client)

    response = _upload(admin_client, project["id"], category="not_a_category")

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# 2. Download
# ---------------------------------------------------------------------------
def test_download_returns_the_exact_bytes(admin_client: TestClient) -> None:
    project = _create_project(admin_client)
    created = _upload(admin_client, project["id"]).json()

    response = admin_client.get(f"{EVIDENCE}/{created['id']}/download")

    assert response.status_code == 200
    assert response.content == PDF_BYTES, "byte-for-byte, not text-decoded"
    assert response.headers["content-type"].startswith("application/pdf")
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert "validation-report.pdf" in disposition
    assert response.headers["x-content-type-options"] == "nosniff"


def test_download_of_a_csv_is_not_interpreted_as_html(admin_client: TestClient) -> None:
    """`nosniff` + attachment is what stops a stored HTML-ish file from running."""
    project = _create_project(admin_client)
    created = _upload(
        admin_client, project["id"], name="hosts.csv", content=CSV_BYTES,
        content_type="text/csv", category="source_infrastructure"
    ).json()

    response = admin_client.get(f"{EVIDENCE}/{created['id']}/download")

    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"


def test_missing_stored_file_returns_a_clean_404(
    admin_client: TestClient, isolated_storage: Path
) -> None:
    """The row exists but the bytes do not - say so, do not send a truncated 200."""
    project = _create_project(admin_client)
    created = _upload(admin_client, project["id"]).json()

    _stored_files(isolated_storage)[0].unlink()

    response = admin_client.get(f"{EVIDENCE}/{created['id']}/download")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "storage_missing"


# ---------------------------------------------------------------------------
# 3. Details and listing
# ---------------------------------------------------------------------------
def test_details_return_metadata_not_bytes(admin_client: TestClient) -> None:
    project = _create_project(admin_client)
    created = _upload(admin_client, project["id"]).json()

    response = admin_client.get(f"{EVIDENCE}/{created['id']}")

    assert response.status_code == 200
    assert response.json()["checksum"] == created["checksum"]
    assert "storage_key" not in response.json()


def test_list_is_empty_for_a_new_project(admin_client: TestClient) -> None:
    project = _create_project(admin_client)

    body = admin_client.get(f"{PROJECTS}/{project['id']}/evidence").json()

    assert body["items"] == []
    assert body["total"] == 0


def test_list_returns_newest_first(admin_client: TestClient) -> None:
    project = _create_project(admin_client)
    for index in range(3):
        # Distinct bytes on purpose: identical files are duplicates (409), which is a
        # different test.
        _upload(
            admin_client, project["id"], name=f"report-{index}.pdf",
            content=PDF_BYTES + bytes([index])
        )

    body = admin_client.get(f"{PROJECTS}/{project['id']}/evidence").json()

    assert body["total"] == 3
    assert [item["file_name"] for item in body["items"]] == [
        "report-2.pdf",
        "report-1.pdf",
        "report-0.pdf",
    ]


def test_list_filters_by_category(admin_client: TestClient) -> None:
    project = _create_project(admin_client)
    _upload(admin_client, project["id"], name="a.pdf", category="network_configuration")
    _upload(admin_client, project["id"], name="b.csv", content=CSV_BYTES,
            content_type="text/csv", category="performance_test")

    body = admin_client.get(
        f"{PROJECTS}/{project['id']}/evidence", params={"category": "performance_test"}
    ).json()

    assert body["total"] == 1
    assert body["items"][0]["file_name"] == "b.csv"


def test_list_pagination_reports_the_filtered_total(admin_client: TestClient) -> None:
    project = _create_project(admin_client)
    for index in range(5):
        _upload(admin_client, project["id"], name=f"r{index}.pdf", content=PDF_BYTES + bytes([index]))

    body = admin_client.get(
        f"{PROJECTS}/{project['id']}/evidence", params={"limit": 2, "offset": 2}
    ).json()

    assert len(body["items"]) == 2
    assert body["total"] == 5


# ---------------------------------------------------------------------------
# 4. Update
# ---------------------------------------------------------------------------
def test_update_changes_description_and_category(admin_client: TestClient) -> None:
    project = _create_project(admin_client)
    created = _upload(admin_client, project["id"]).json()

    response = admin_client.put(
        f"{EVIDENCE}/{created['id']}",
        json={"description": "Corrected summary", "category": "other"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["description"] == "Corrected summary"
    assert body["category"] == "other"
    assert body["checksum"] == created["checksum"], "the file identity must not change"
    assert body["file_name"] == created["file_name"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("checksum", "0" * 64),
        ("storage_key", "evil/key"),
        ("uploaded_by", 1),
        ("project_id", 999),
        ("file_size", 1),
        ("file_name", "renamed.pdf"),
    ],
)
def test_update_rejects_immutable_fields(
    admin_client: TestClient, field: str, value: object
) -> None:
    """`extra="forbid"`: provenance cannot be rewritten, only corrected."""
    project = _create_project(admin_client)
    created = _upload(admin_client, project["id"]).json()

    response = admin_client.put(f"{EVIDENCE}/{created['id']}", json={field: value})

    assert response.status_code == 422, field


def test_update_with_an_empty_body_is_rejected(admin_client: TestClient) -> None:
    project = _create_project(admin_client)
    created = _upload(admin_client, project["id"]).json()

    assert admin_client.put(f"{EVIDENCE}/{created['id']}", json={}).status_code == 422


def test_engineer_can_edit_their_own_upload(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    engineer = make_user(UserRole.ENGINEER)
    headers = auth_headers(engineer)
    project = _create_project(admin_client)
    admin_client.post(f"{PROJECTS}/{project['id']}/members", json={"user_id": engineer.id})

    created = _upload(db_client, project["id"], headers=headers).json()
    assert created["uploaded_by"] == engineer.id

    response = db_client.put(
        f"{EVIDENCE}/{created['id']}", json={"description": "mine to fix"}, headers=headers
    )

    assert response.status_code == 200


def test_engineer_cannot_edit_another_engineers_upload(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    author = make_user(UserRole.ENGINEER)
    other = make_user(UserRole.ENGINEER)
    project = _create_project(admin_client)
    for user in (author, other):
        admin_client.post(f"{PROJECTS}/{project['id']}/members", json={"user_id": user.id})

    created = _upload(db_client, project["id"], headers=auth_headers(author)).json()

    response = db_client.put(
        f"{EVIDENCE}/{created['id']}", json={"description": "not mine"}, headers=auth_headers(other)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "not_your_evidence"


def test_admin_can_edit_anyones_upload(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    engineer = make_user(UserRole.ENGINEER)
    project = _create_project(admin_client)
    admin_client.post(f"{PROJECTS}/{project['id']}/members", json={"user_id": engineer.id})
    created = _upload(db_client, project["id"], headers=auth_headers(engineer)).json()

    response = admin_client.put(f"{EVIDENCE}/{created['id']}", json={"category": "other"})

    assert response.status_code == 200


def test_viewer_cannot_update_metadata(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    viewer = make_user(UserRole.VIEWER)
    project = _create_project(admin_client)
    admin_client.post(f"{PROJECTS}/{project['id']}/members", json={"user_id": viewer.id})
    created = _upload(admin_client, project["id"]).json()

    response = db_client.put(
        f"{EVIDENCE}/{created['id']}", json={"description": "nope"}, headers=auth_headers(viewer)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "insufficient_role"


# ---------------------------------------------------------------------------
# 5. Delete
# ---------------------------------------------------------------------------
def test_admin_delete_removes_row_and_file(
    admin_client: TestClient, isolated_storage: Path
) -> None:
    project = _create_project(admin_client)
    created = _upload(admin_client, project["id"]).json()
    assert len(_stored_files(isolated_storage)) == 1

    response = admin_client.delete(f"{EVIDENCE}/{created['id']}")

    assert response.status_code == 204
    assert response.content == b""
    assert admin_client.get(f"{EVIDENCE}/{created['id']}").status_code == 404
    assert _stored_files(isolated_storage) == [], "the bytes must not be orphaned"


def test_engineer_cannot_delete_evidence(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    engineer = make_user(UserRole.ENGINEER)
    project = _create_project(admin_client)
    admin_client.post(f"{PROJECTS}/{project['id']}/members", json={"user_id": engineer.id})
    created = _upload(db_client, project["id"], headers=auth_headers(engineer)).json()

    response = db_client.delete(f"{EVIDENCE}/{created['id']}", headers=auth_headers(engineer))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "insufficient_role"


def test_viewer_cannot_delete_evidence(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    viewer = make_user(UserRole.VIEWER)
    project = _create_project(admin_client)
    admin_client.post(f"{PROJECTS}/{project['id']}/members", json={"user_id": viewer.id})
    created = _upload(admin_client, project["id"]).json()

    response = db_client.delete(f"{EVIDENCE}/{created['id']}", headers=auth_headers(viewer))

    assert response.status_code == 403


def test_delete_missing_evidence_returns_404(admin_client: TestClient) -> None:
    response = admin_client.delete(f"{EVIDENCE}/987654")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_deleting_a_project_deletes_its_evidence_and_files(
    db_client: TestClient, admin_client: TestClient, isolated_storage: Path
) -> None:
    """The Phase 5 -> Phase 6 seam: a database cascade cannot delete a file."""
    project = _create_project(admin_client)
    created = _upload(admin_client, project["id"]).json()
    assert len(_stored_files(isolated_storage)) == 1

    assert admin_client.delete(f"{PROJECTS}/{project['id']}").status_code == 204

    assert admin_client.get(f"{EVIDENCE}/{created['id']}").status_code == 404
    assert _stored_files(isolated_storage) == []


# ---------------------------------------------------------------------------
# 6. Authentication and IDOR
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "path", "needs_project"),
    [
        ("post", PROJECTS + "/{pid}/evidence", True),
        ("get", PROJECTS + "/{pid}/evidence", True),
        ("get", EVIDENCE + "/{eid}", False),
        ("put", EVIDENCE + "/{eid}", False),
        ("delete", EVIDENCE + "/{eid}", False),
        ("get", EVIDENCE + "/{eid}/download", False),
    ],
)
def test_anonymous_is_refused_everywhere(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
    method: str,
    path: str,
    needs_project: bool,
) -> None:
    # Setup uses explicit admin headers rather than the `admin_client` fixture: that
    # fixture mutates the shared client's default headers, which would make the
    # "anonymous" request authenticated - and the test would prove nothing.
    admin_headers = auth_headers(make_user(UserRole.ADMIN))
    project = _create_project(db_client, headers=admin_headers)
    created = _upload(db_client, project["id"], headers=admin_headers).json()
    url = path.replace("{pid}", str(project["id"])).replace("{eid}", str(created["id"]))

    response = db_client.request(method.upper(), url)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_stranger_cannot_read_evidence_by_guessing_the_id(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """IDOR: knowledge of an id is not permission. 404, never 403."""
    project = _create_project(admin_client)
    created = _upload(admin_client, project["id"]).json()
    stranger = auth_headers(make_user(UserRole.ENGINEER))

    details = db_client.get(f"{EVIDENCE}/{created['id']}", headers=stranger)
    download = db_client.get(f"{EVIDENCE}/{created['id']}/download", headers=stranger)

    assert details.status_code == 404
    assert download.status_code == 404


def test_stranger_cannot_upload_or_list(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    project = _create_project(admin_client)
    stranger = auth_headers(make_user(UserRole.ENGINEER))

    upload = _upload(db_client, project["id"], headers=stranger)
    listing = db_client.get(f"{PROJECTS}/{project['id']}/evidence", headers=stranger)

    assert upload.status_code == 404
    assert listing.status_code == 404


def test_assigned_engineer_can_upload_and_view(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    engineer = make_user(UserRole.ENGINEER)
    project = _create_project(admin_client)
    admin_client.post(f"{PROJECTS}/{project['id']}/members", json={"user_id": engineer.id})
    headers = auth_headers(engineer)

    created = _upload(db_client, project["id"], headers=headers)

    assert created.status_code == 201
    assert created.json()["uploaded_by"] == engineer.id
    listing = db_client.get(f"{PROJECTS}/{project['id']}/evidence", headers=headers)
    assert listing.json()["total"] == 1


def test_viewer_can_download_but_not_upload(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    viewer = make_user(UserRole.VIEWER)
    project = _create_project(admin_client)
    admin_client.post(f"{PROJECTS}/{project['id']}/members", json={"user_id": viewer.id})
    created = _upload(admin_client, project["id"]).json()
    headers = auth_headers(viewer)

    download = db_client.get(f"{EVIDENCE}/{created['id']}/download", headers=headers)
    upload = _upload(db_client, project["id"], headers=headers, name="mine.pdf")

    assert download.status_code == 200
    assert download.content == PDF_BYTES
    assert upload.status_code == 403
    assert upload.json()["error"]["code"] == "insufficient_role"


def test_invalid_ids_are_validation_errors_not_500s(admin_client: TestClient) -> None:
    assert admin_client.get(f"{EVIDENCE}/0").status_code == 422
    assert admin_client.get(f"{EVIDENCE}/999999").status_code == 404
    assert admin_client.get(f"{PROJECTS}/0/evidence").status_code == 422
    assert admin_client.get(f"{PROJECTS}/999999/evidence").status_code == 404


# ---------------------------------------------------------------------------
# 7. File validation
# ---------------------------------------------------------------------------
def test_executable_upload_is_refused(admin_client: TestClient, isolated_storage: Path) -> None:
    project = _create_project(admin_client)

    response = _upload(
        admin_client, project["id"], name="payload.exe", content=b"MZ\x90\x00",
        content_type="application/octet-stream"
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_file"
    assert response.json()["error"]["details"]["rule"] == "blocked_extension"
    assert _stored_files(isolated_storage) == []


def test_unsupported_type_is_refused(admin_client: TestClient) -> None:
    project = _create_project(admin_client)

    response = _upload(
        admin_client, project["id"], name="design.docx", content=b"PK\x03\x04docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"]["rule"] == "unsupported_extension"


def test_mime_type_must_match_the_extension(admin_client: TestClient) -> None:
    """`.pdf` sent as `text/html` is either a mislabel or an attack. Neither is stored."""
    project = _create_project(admin_client)

    response = _upload(admin_client, project["id"], content_type="text/html")

    assert response.status_code == 422
    assert response.json()["error"]["details"]["rule"] == "mime_mismatch"


def test_generic_content_type_is_treated_as_unspecified(admin_client: TestClient) -> None:
    """Found while verifying by hand: PowerShell's `-Form` (and `curl -F`) send
    `application/octet-stream` for every file.

    Refusing it blocked legitimate uploads without stopping an attacker, who can send
    any header they like. So the value means "client did not say", and the signature
    check decides. The stored `file_type` is what WE determined.
    """
    project = _create_project(admin_client)

    response = _upload(admin_client, project["id"], content_type="application/octet-stream")

    assert response.status_code == 201
    assert response.json()["file_type"] == "application/pdf"


def test_unspecified_content_type_still_requires_the_right_bytes(
    admin_client: TestClient,
) -> None:
    project = _create_project(admin_client)

    response = _upload(
        admin_client, project["id"], name="renamed.pdf", content=PNG_BYTES,
        content_type="application/octet-stream"
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"]["rule"] == "signature_mismatch"


def test_content_signature_must_match_the_extension(admin_client: TestClient) -> None:
    """The check a client cannot fake: PNG bytes behind a `.pdf` name."""
    project = _create_project(admin_client)

    response = _upload(
        admin_client, project["id"], name="looks-like.pdf", content=PNG_BYTES,
        content_type="application/pdf"
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"]["rule"] == "signature_mismatch"


def test_text_file_must_be_text(admin_client: TestClient) -> None:
    project = _create_project(admin_client)

    response = _upload(
        admin_client, project["id"], name="notes.txt", content=b"\x00\x01\x02binary",
        content_type="text/plain"
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"]["rule"] == "not_text"


def test_empty_file_is_refused(admin_client: TestClient) -> None:
    project = _create_project(admin_client)

    response = _upload(admin_client, project["id"], content=b"")

    assert response.status_code == 422
    assert response.json()["error"]["details"]["rule"] == "empty_file"


def test_invalid_json_is_refused(admin_client: TestClient) -> None:
    project = _create_project(admin_client)

    response = _upload(
        admin_client, project["id"], name="inventory.json", content=b'{"hosts": [',
        content_type="application/json"
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"]["rule"] == "invalid_json"


def test_zip_containing_an_executable_is_refused(admin_client: TestClient) -> None:
    """A ZIP is a box; the rule is about what is inside it."""
    project = _create_project(admin_client)

    response = _upload(
        admin_client, project["id"], name="logs.zip", content=_zip_with("run.exe"),
        content_type="application/zip"
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"]["rule"] == "archive_blocked_member"


def test_valid_zip_is_accepted(admin_client: TestClient) -> None:
    project = _create_project(admin_client)

    response = _upload(
        admin_client, project["id"], name="logs.zip",
        content=_zip_with("hosts.csv", b"host,status\nweb-01,ok\n"),
        content_type="application/zip"
    )

    assert response.status_code == 201
    assert response.json()["file_type"] == "application/zip"


def test_path_traversal_filename_is_neutralised(
    admin_client: TestClient, isolated_storage: Path
) -> None:
    """`../../evil.pdf` must not escape the storage root - and does not."""
    project = _create_project(admin_client)

    response = _upload(admin_client, project["id"], name="../../evil.pdf")

    assert response.status_code == 201
    assert response.json()["file_name"] == "evil.pdf", "path components are discarded"
    files = _stored_files(isolated_storage)
    assert len(files) == 1
    assert files[0].parent.parent.name == "evidence"
    assert not list(isolated_storage.parent.rglob("evil.pdf")), "nothing outside the root"


def test_windows_style_traversal_is_refused(admin_client: TestClient) -> None:
    project = _create_project(admin_client)

    response = _upload(admin_client, project["id"], name="..\\..\\win.ini")

    # `..\\..\\win.ini` normalises to `win.ini`, whose extension is not allowed.
    assert response.status_code == 422
    assert response.json()["error"]["details"]["rule"] == "unsupported_extension"


def test_oversized_upload_is_refused_with_413(
    admin_client: TestClient, isolated_storage: Path
) -> None:
    project = _create_project(admin_client)
    oversized = PDF_BYTES + b"0" * (11 * 1024 * 1024)

    response = _upload(admin_client, project["id"], content=oversized)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"
    assert _stored_files(isolated_storage) == []


def test_storage_removes_a_partial_file_when_the_limit_is_hit(isolated_storage: Path) -> None:
    """The streaming guard, tested directly - the API cannot easily bypass it."""
    storage = LocalFileStorage(isolated_storage)
    stream = io.BytesIO(b"x" * 100)

    with pytest.raises(StorageTooLargeError):
        storage.save(stream, project_id=1, extension=".txt", max_bytes=10)

    assert _stored_files(isolated_storage) == [], "no half-written file may be left"


# ---------------------------------------------------------------------------
# 8. Duplicates and database consistency
# ---------------------------------------------------------------------------
def test_duplicate_upload_returns_409_and_keeps_one_copy(
    admin_client: TestClient, isolated_storage: Path
) -> None:
    project = _create_project(admin_client)
    first = _upload(admin_client, project["id"]).json()

    second = _upload(admin_client, project["id"], name="same-bytes-different-name.pdf")

    assert second.status_code == 409
    error = second.json()["error"]
    assert error["code"] == "duplicate_evidence"
    assert error["details"]["evidence_id"] == first["id"]
    assert len(_stored_files(isolated_storage)) == 1, "the duplicate copy must be removed"


def test_the_same_bytes_in_two_projects_are_two_records(admin_client: TestClient) -> None:
    """Duplicates are per project: the same report may legitimately prove two migrations."""
    first_project = _create_project(admin_client, "Cutover one")
    second_project = _create_project(admin_client, "Cutover two")

    first = _upload(admin_client, first_project["id"])
    second = _upload(admin_client, second_project["id"])

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["checksum"] == second.json()["checksum"]


def test_deleting_the_last_file_removes_the_empty_project_folder(
    admin_client: TestClient, isolated_storage: Path
) -> None:
    """The storage tree should mirror the database, not accumulate empty folders."""
    project = _create_project(admin_client)
    created = _upload(admin_client, project["id"]).json()
    project_folder = isolated_storage / "evidence" / str(project["id"])
    assert project_folder.is_dir()

    admin_client.delete(f"{EVIDENCE}/{created['id']}")

    assert not project_folder.exists()


def test_database_row_and_file_agree_after_delete(
    db_session, admin_client: TestClient, isolated_storage: Path
) -> None:
    from sqlalchemy import func, select

    from app.models.evidence import Evidence

    project = _create_project(admin_client)
    created = _upload(admin_client, project["id"]).json()

    admin_client.delete(f"{EVIDENCE}/{created['id']}")

    remaining = db_session.scalar(select(func.count()).select_from(Evidence))
    assert remaining == 0
    assert _stored_files(isolated_storage) == []
