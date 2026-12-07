"""Document detail, delete, reindex and list filtering (v1.4.0 API)."""

from __future__ import annotations

import hashlib
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone
from documents import tasks
from documents.models import Chunk, Document
from documents.storage import read_upload, write_upload

pytestmark = pytest.mark.django_db

ALICE = {"HTTP_X_DOCUBOT_OWNER": "alice"}
BOB = {"HTTP_X_DOCUBOT_OWNER": "bob"}
DATA = b"# Runbook\n\nRestore with scripts/restore-db.sh.\n"
SHA = hashlib.sha256(DATA).hexdigest()


def _doc(owner="alice", status=Document.Status.READY, checksum=SHA, **kw):
    return Document.objects.create(
        owner=owner,
        title="runbook",
        kind="markdown",
        checksum=checksum,
        status=status,
        **kw,
    )


# --- detail ----------------------------------------------------------------


def test_detail_returns_the_owners_document(api):
    doc = _doc()
    resp = api.get(f"/api/documents/{doc.id}/", **ALICE)
    assert resp.status_code == 200
    assert resp.json()["id"] == doc.id
    assert "raw_text" not in resp.json()


def test_detail_of_another_owners_document_is_404(api):
    doc = _doc()
    assert api.get(f"/api/documents/{doc.id}/", **BOB).status_code == 404


# --- delete ----------------------------------------------------------------


def test_delete_removes_row_chunks_and_file(api, upload_root):
    write_upload("alice", SHA, DATA)
    doc = _doc()
    Chunk.objects.create(document=doc, ordinal=0, text="Restore with ...")
    resp = api.delete(f"/api/documents/{doc.id}/", **ALICE)
    assert resp.status_code == 204
    assert not Document.objects.exists()
    assert not Chunk.objects.exists()
    assert read_upload("alice", SHA) is None


def test_delete_succeeds_when_the_file_is_already_gone(api, upload_root):
    doc = _doc()
    resp = api.delete(f"/api/documents/{doc.id}/", **ALICE)
    assert resp.status_code == 204


def test_delete_of_another_owners_document_is_404_and_keeps_it(api, upload_root):
    write_upload("alice", SHA, DATA)
    doc = _doc()
    resp = api.delete(f"/api/documents/{doc.id}/", **BOB)
    assert resp.status_code == 404
    assert Document.objects.filter(id=doc.id).exists()
    assert read_upload("alice", SHA) == DATA


def test_delete_allows_reuploading_the_same_file(api, upload_root):
    from django.core.files.uploadedfile import SimpleUploadedFile

    def upload():
        return api.post(
            "/api/documents/",
            {"file": SimpleUploadedFile("runbook.md", DATA)},
            format="multipart",
            **ALICE,
        )

    first = upload().json()
    api.delete(f"/api/documents/{first['id']}/", **ALICE)
    second = upload()
    assert second.status_code == 201
    assert second.json()["id"] != first["id"]


# --- reindex ---------------------------------------------------------------


def test_reindex_failed_document_queues_it_again(
    api, django_capture_on_commit_callbacks
):
    doc = _doc(status=Document.Status.FAILED, error="boom")
    with mock.patch("documents.tasks.ingest_document.delay") as delay:
        with django_capture_on_commit_callbacks(execute=True):
            resp = api.post(f"/api/documents/{doc.id}/reindex/", **ALICE)
    assert resp.status_code == 202
    assert resp.json()["status"] == "pending"
    assert resp.json()["error"] == ""
    delay.assert_called_once_with(doc.id)


def test_reindex_ready_document_rebuilds_chunks(api, upload_root):
    """ready -> pending (API) -> ready again (task, run eagerly here)."""
    write_upload("alice", SHA, DATA)
    doc = _doc(status=Document.Status.READY)
    resp = api.post(f"/api/documents/{doc.id}/reindex/", **ALICE)
    assert resp.status_code == 202
    assert Document.objects.get(id=doc.id).status == Document.Status.PENDING
    tasks.ingest_document.apply(args=(doc.id,))
    doc.refresh_from_db()
    assert doc.status == Document.Status.READY
    assert doc.chunk_count == 1


def test_reindex_while_actively_ingesting_is_409(api):
    doc = _doc(status=Document.Status.INGESTING)
    resp = api.post(f"/api/documents/{doc.id}/reindex/", **ALICE)
    assert resp.status_code == 409


def test_reindex_recovers_a_stale_ingesting_document(api):
    doc = _doc(status=Document.Status.INGESTING)
    Document.objects.filter(id=doc.id).update(
        updated_at=timezone.now() - tasks.stale_after() - timedelta(seconds=5)
    )
    with mock.patch("documents.tasks.ingest_document.delay"):
        resp = api.post(f"/api/documents/{doc.id}/reindex/", **ALICE)
    assert resp.status_code == 202


def test_reindex_of_another_owners_document_is_404(api):
    doc = _doc()
    resp = api.post(f"/api/documents/{doc.id}/reindex/", **BOB)
    assert resp.status_code == 404
    assert Document.objects.get(id=doc.id).status == Document.Status.READY


# --- list filtering --------------------------------------------------------


def test_list_filters_by_status(api):
    _doc(checksum="1", status=Document.Status.READY)
    _doc(checksum="2", status=Document.Status.FAILED)
    resp = api.get("/api/documents/?status=failed", **ALICE)
    assert resp.status_code == 200
    assert [d["status"] for d in resp.json()] == ["failed"]


def test_list_rejects_unknown_status(api):
    resp = api.get("/api/documents/?status=bogus", **ALICE)
    assert resp.status_code == 400


def test_list_does_not_load_raw_text(api):
    _doc(raw_text="x" * 100_000)
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as ctx:
        api.get("/api/documents/", **ALICE)
    select = next(
        q["sql"] for q in ctx.captured_queries if "documents_document" in q["sql"]
    )
    assert "raw_text" not in select
