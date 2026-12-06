"""API tests for /api/documents/ — upload, dedup, storage failures.

Runs against SQLite by default (config.settings_test); the ingest task is
not executed here unless a test captures on_commit callbacks explicitly.
"""

from __future__ import annotations

import hashlib
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from documents.models import Document

pytestmark = pytest.mark.django_db

OWNER = {"HTTP_X_DOCUBOT_OWNER": "alice"}
MD = b"# Backups\n\nBackups run nightly and are encrypted with age.\n"


def _upload(api, name="notes.md", data=MD, owner=OWNER, **extra):
    return api.post(
        "/api/documents/",
        {"file": SimpleUploadedFile(name, data), **extra},
        format="multipart",
        **owner,
    )


def test_upload_stores_bytes_and_creates_pending_document(api, upload_root):
    resp = _upload(api)
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["status"] == "pending"
    assert body["kind"] == "markdown"
    assert body["title"] == "notes"
    sha = hashlib.sha256(MD).hexdigest()
    assert (upload_root / "alice" / sha).read_bytes() == MD
    doc = Document.objects.get(id=body["id"])
    assert doc.owner == "alice"
    assert doc.checksum == sha


def test_upload_uses_explicit_title(api, upload_root):
    resp = _upload(api, title="Ops handbook")
    assert resp.json()["title"] == "Ops handbook"


def test_unwritable_volume_returns_503_not_500(api, upload_root):
    """Regression: a missing/unwritable upload volume used to raise an
    unhandled PermissionError (HTTP 500) on every upload (ADR-0039)."""
    (upload_root / "alice").write_bytes(b"a file where the owner dir should be")
    resp = _upload(api)
    assert resp.status_code == 503
    assert "storage" in resp.json()["detail"]
    assert not Document.objects.exists()


def test_duplicate_upload_returns_existing_document(api, upload_root):
    first = _upload(api).json()
    resp = _upload(api, name="renamed.md")
    assert resp.status_code == 200
    assert resp.json()["id"] == first["id"]
    assert Document.objects.count() == 1


def test_same_file_for_different_owners_is_not_deduplicated(api, upload_root):
    _upload(api)
    resp = _upload(api, owner={"HTTP_X_DOCUBOT_OWNER": "bob"})
    assert resp.status_code == 201
    assert Document.objects.count() == 2


def test_invalid_upload_is_rejected_without_detail_leak(api, upload_root):
    resp = _upload(api, name="evil.pdf", data=b"MZ\x90\x00binary")
    assert resp.status_code == 400
    assert resp.json() == {"detail": "invalid or unsupported file"}
    assert not any(upload_root.rglob("*"))


def test_upload_enqueues_ingestion_after_commit(
    api, upload_root, django_capture_on_commit_callbacks
):
    with mock.patch("documents.tasks.ingest_document.delay") as delay:
        with django_capture_on_commit_callbacks(execute=True):
            resp = _upload(api)
    delay.assert_called_once_with(resp.json()["id"])


def test_broker_outage_keeps_upload_successful(
    api, upload_root, django_capture_on_commit_callbacks
):
    with mock.patch(
        "documents.tasks.ingest_document.delay", side_effect=ConnectionError("down")
    ):
        with django_capture_on_commit_callbacks(execute=True):
            resp = _upload(api)
    assert resp.status_code == 201
    assert Document.objects.get(id=resp.json()["id"]).status == "pending"
