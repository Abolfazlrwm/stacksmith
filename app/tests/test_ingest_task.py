"""The ingest task's state machine, run eagerly against SQLite.

Covers the paths that had no test before v1.4.0 (tasks.py was at 0%
coverage): success, permanent vs transient failures, the retry policy,
concurrent runs, deletion mid-ingest and the raw_text fallback.
"""

from __future__ import annotations

import hashlib
from datetime import timedelta

import pytest
from django.utils import timezone
from documents import tasks
from documents.models import Chunk, Document
from documents.storage import write_upload
from rag import embeddings

pytestmark = pytest.mark.django_db

TEXT = "# Backups\n\nBackups run nightly and are encrypted with age.\n\n" + (
    "Restore drills run in CI on every push. " * 80
)
DATA = TEXT.encode()
SHA = hashlib.sha256(DATA).hexdigest()


def _doc(owner="alice", status=Document.Status.PENDING, **fields):
    return Document.objects.create(
        owner=owner,
        title="ops",
        kind="markdown",
        checksum=SHA,
        byte_size=len(DATA),
        status=status,
        **fields,
    )


def _ingest(doc_id):
    """Run the task eagerly; return the exception it ended with, if any."""
    try:
        tasks.ingest_document.apply(args=(doc_id,))
    except Exception as exc:  # noqa: BLE001 - eager mode propagates
        return exc
    return None


def test_ingests_chunks_with_embeddings(upload_root):
    write_upload("alice", SHA, DATA)
    doc = _doc()
    assert _ingest(doc.id) is None
    doc.refresh_from_db()
    assert doc.status == Document.Status.READY
    assert doc.error == ""
    assert doc.chunk_count >= 2
    chunks = list(doc.chunks.order_by("ordinal"))
    assert [c.ordinal for c in chunks] == list(range(doc.chunk_count))
    assert all(len(c.embedding) == embeddings.EMBEDDING_DIM for c in chunks)
    assert "Backups run nightly" in doc.raw_text


def test_ready_document_is_skipped(upload_root, monkeypatch):
    doc = _doc(status=Document.Status.READY)
    monkeypatch.setattr(embeddings, "embed_texts", pytest.fail)
    assert _ingest(doc.id) is None


def test_missing_document_is_a_no_op(upload_root):
    assert _ingest(424242) is None


def test_missing_bytes_fail_permanently_without_retry(upload_root, monkeypatch):
    calls = []
    real = tasks._read_raw_bytes

    def counting_read(doc):
        calls.append(doc.id)
        return real(doc)

    monkeypatch.setattr(tasks, "_read_raw_bytes", counting_read)
    doc = _doc()
    assert isinstance(_ingest(doc.id), tasks.PermanentIngestError)
    doc.refresh_from_db()
    assert doc.status == Document.Status.FAILED
    assert doc.error == "the uploaded file is no longer on the server; upload it again"
    assert calls == [doc.id]  # exactly one attempt


def test_missing_bytes_fall_back_to_stored_text(upload_root):
    """Reindex after a database restore on a host without the upload volume."""
    doc = _doc(raw_text=TEXT)
    assert _ingest(doc.id) is None
    doc.refresh_from_db()
    assert doc.status == Document.Status.READY
    assert doc.chunk_count >= 2


def test_checksum_mismatch_fails_permanently(upload_root):
    write_upload("alice", SHA, b"tampered bytes")
    doc = _doc()
    assert isinstance(_ingest(doc.id), tasks.PermanentIngestError)
    doc.refresh_from_db()
    assert doc.status == Document.Status.FAILED
    assert "checksum" in doc.error


def test_unreadable_pdf_fails_permanently_with_a_safe_message(upload_root):
    data = b"%PDF-1.7\nthis is not really a pdf"
    sha = hashlib.sha256(data).hexdigest()
    write_upload("alice", sha, data)
    doc = Document.objects.create(owner="alice", title="x", kind="pdf", checksum=sha)
    assert isinstance(_ingest(doc.id), tasks.PermanentIngestError)
    doc.refresh_from_db()
    assert doc.status == Document.Status.FAILED
    assert doc.error == "the file could not be read (damaged or password-protected?)"


def test_wrong_embedding_dimension_fails_permanently(upload_root, monkeypatch):
    write_upload("alice", SHA, DATA)
    monkeypatch.setattr(
        embeddings, "embed_texts", lambda texts: [[0.1] * 1536 for _ in texts]
    )
    doc = _doc()
    assert isinstance(_ingest(doc.id), tasks.PermanentIngestError)
    doc.refresh_from_db()
    assert doc.status == Document.Status.FAILED
    assert "1536-dimensional" in doc.error
    assert not Chunk.objects.exists()


def _ingest_attempt(doc_id, retries):
    """Run one eager attempt as if it were retry number `retries`."""
    try:
        tasks.ingest_document.apply(args=(doc_id,), retries=retries)
    except Exception as exc:  # noqa: BLE001 - eager mode propagates
        return exc
    return None


def test_retry_policy_skips_permanent_errors():
    task = tasks.ingest_document
    assert task.max_retries == tasks.MAX_RETRIES
    assert tasks.PermanentIngestError in task.dont_autoretry_for
    assert Exception in task.autoretry_for


def test_transient_error_with_retries_left_stays_pending(upload_root, monkeypatch):
    write_upload("alice", SHA, DATA)

    def flaky(texts):
        raise ConnectionError("embedding service at 10.0.0.7 refused connection")

    monkeypatch.setattr(embeddings, "embed_texts", flaky)
    doc = _doc()
    assert _ingest_attempt(doc.id, retries=0) is not None
    doc.refresh_from_db()
    # Not shown as failed while a retry is scheduled.
    assert doc.status == Document.Status.PENDING
    assert doc.error == "temporary error (ConnectionError); retrying automatically"


def test_transient_error_on_last_attempt_fails_with_safe_message(
    upload_root, monkeypatch
):
    write_upload("alice", SHA, DATA)

    def flaky(texts):
        raise ConnectionError("embedding service at 10.0.0.7 refused connection")

    monkeypatch.setattr(embeddings, "embed_texts", flaky)
    doc = _doc()
    assert _ingest_attempt(doc.id, retries=tasks.MAX_RETRIES) is not None
    doc.refresh_from_db()
    assert doc.status == Document.Status.FAILED
    assert "after 4 attempts (ConnectionError)" in doc.error
    assert "10.0.0.7" not in doc.error  # internals stay in the log


def test_transient_error_then_successful_retry(upload_root, monkeypatch):
    write_upload("alice", SHA, DATA)
    real = embeddings.embed_texts
    attempts = []

    def flaky_once(texts):
        attempts.append(1)
        if len(attempts) == 1:
            raise TimeoutError("slow")
        return real(texts)

    monkeypatch.setattr(embeddings, "embed_texts", flaky_once)
    doc = _doc()
    assert _ingest_attempt(doc.id, retries=0) is not None
    assert _ingest_attempt(doc.id, retries=1) is None
    doc.refresh_from_db()
    assert doc.status == Document.Status.READY
    assert doc.error == ""


def test_recently_claimed_document_is_left_to_its_worker(upload_root, monkeypatch):
    write_upload("alice", SHA, DATA)
    doc = _doc(status=Document.Status.INGESTING)
    monkeypatch.setattr(embeddings, "embed_texts", pytest.fail)
    assert _ingest(doc.id) is None
    doc.refresh_from_db()
    assert doc.status == Document.Status.INGESTING


def test_stale_ingesting_document_is_recovered(upload_root):
    write_upload("alice", SHA, DATA)
    doc = _doc(status=Document.Status.INGESTING)
    Document.objects.filter(id=doc.id).update(
        updated_at=timezone.now() - tasks.stale_after() - timedelta(seconds=1)
    )
    assert _ingest(doc.id) is None
    doc.refresh_from_db()
    assert doc.status == Document.Status.READY


def test_reingest_replaces_previous_chunks(upload_root):
    write_upload("alice", SHA, DATA)
    doc = _doc()
    _ingest(doc.id)
    first = set(Chunk.objects.values_list("id", flat=True))
    Document.objects.filter(id=doc.id).update(status=Document.Status.PENDING)
    _ingest(doc.id)
    second = set(Chunk.objects.values_list("id", flat=True))
    assert first.isdisjoint(second)
    assert len(second) == Document.objects.get(id=doc.id).chunk_count


def test_document_deleted_during_ingestion(upload_root, monkeypatch):
    write_upload("alice", SHA, DATA)
    doc = _doc()
    real = embeddings.embed_texts

    def delete_then_embed(texts):
        Document.objects.filter(id=doc.id).delete()
        return real(texts)

    monkeypatch.setattr(embeddings, "embed_texts", delete_then_embed)
    assert _ingest(doc.id) is None
    assert not Chunk.objects.exists()


def test_failure_never_demotes_a_ready_document():
    doc = _doc(status=Document.Status.READY)
    tasks._record_failure(doc.id, "late failure", retrying=False)
    doc.refresh_from_db()
    assert doc.status == Document.Status.READY
    assert doc.error == ""
