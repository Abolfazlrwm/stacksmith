"""Celery task: ingest a Document — extract, chunk, embed, persist.

This is the async half of the upload flow. The HTTP handler stores the raw
bytes and creates a Document row (status=pending); this task does the heavy
work off the request thread.

State machine (Document.status):

    pending ──► ingesting ──► ready
       ▲            │
       │            ├──► pending   transient error, a retry is scheduled
       │            └──► failed    permanent error, or retries exhausted
       └── POST /api/documents/<id>/reindex/  (from ready, failed or stale)

Errors shown to users (Document.error) are short, fixed sentences. The
exception detail (paths, provider messages, stack traces) goes to the
worker log only.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import timedelta

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from .models import Chunk, Document

log = logging.getLogger(__name__)

MAX_RETRIES = 3


def stale_after() -> timedelta:
    """How long an `ingesting` document may go without progress.

    Within this window a second task for the same document backs off (the
    first is still working); after it, the first worker is presumed dead
    and the document may be re-ingested.
    """
    return timedelta(seconds=int(os.environ.get("DOCUBOT_INGEST_STALE_SECONDS", "900")))


class PermanentIngestError(Exception):
    """Retrying cannot help (missing bytes, corrupt file, bad config).

    The message is user-facing and is stored on Document.error verbatim.
    """


@shared_task(
    name="documents.ingest_document",
    bind=True,
    autoretry_for=(Exception,),
    dont_autoretry_for=(PermanentIngestError,),
    retry_backoff=30,
    retry_backoff_max=600,
    max_retries=MAX_RETRIES,
)
def ingest_document(self, document_id: int) -> None:
    """Ingest a Document: extract text, split chunks, embed each, persist.

    Idempotent: a READY document is skipped, and a document another worker
    is actively ingesting is left alone. Re-running a FAILED, PENDING or
    stale INGESTING document replaces its chunks atomically.
    """
    # Import lazily so the worker does not fail to boot if extraction
    # libraries are missing (the API still works for /health/ etc.).
    from rag.embeddings import EMBEDDING_DIM, embed_texts

    from .ingestion import approx_token_count, extract, split_chunks

    with transaction.atomic():
        doc = Document.objects.select_for_update().filter(id=document_id).first()
        if doc is None:
            log.warning("ingest_document: document %s not found", document_id)
            return
        if doc.status == Document.Status.READY:
            log.info("ingest_document: %s already ready, skipping", doc.id)
            return
        if (
            doc.status == Document.Status.INGESTING
            and doc.updated_at > timezone.now() - stale_after()
        ):
            # Another worker claimed it recently (e.g. an upload's task and
            # a reindex racing). Two runs would delete each other's chunks.
            log.info("ingest_document: %s is being ingested elsewhere", doc.id)
            return
        doc.status = Document.Status.INGESTING
        doc.error = ""
        doc.save(update_fields=["status", "error", "updated_at"])

    try:
        text, byte_size = _load_text(doc, extract)
        chunks_text = split_chunks(text)

        # Embed all chunks in one batch — the local model is most efficient
        # when given a list. Provider errors propagate to the retry policy.
        embeddings = embed_texts(chunks_text) if chunks_text else []
        if len(embeddings) != len(chunks_text):
            raise PermanentIngestError(
                "the embedding provider returned the wrong number of vectors"
            )
        for vec in embeddings:
            if len(vec) != EMBEDDING_DIM:
                # e.g. DOCUBOT_EMBED_PROVIDER=openai (1536-d) without the
                # matching column migration; Postgres would reject the insert.
                raise PermanentIngestError(
                    f"the embedding provider returned {len(vec)}-dimensional "
                    f"vectors but the index stores {EMBEDDING_DIM}; check "
                    "DOCUBOT_EMBED_PROVIDER"
                )

        with transaction.atomic():
            # Re-lock: the document may have been deleted, or reindexed and
            # claimed by another worker, while we were embedding.
            current = Document.objects.select_for_update().filter(id=doc.id).first()
            if current is None:
                log.info("ingest_document: %s was deleted during ingestion", doc.id)
                return
            current.chunks.all().delete()
            Chunk.objects.bulk_create(
                [
                    Chunk(
                        document=current,
                        ordinal=i,
                        text=chunk,
                        token_count=approx_token_count(chunk),
                        embedding=vec,
                    )
                    for i, (chunk, vec) in enumerate(
                        zip(chunks_text, embeddings, strict=True)
                    )
                ],
                batch_size=64,
            )
            current.raw_text = text
            current.chunk_count = len(chunks_text)
            current.byte_size = byte_size
            current.status = Document.Status.READY
            current.error = ""
            current.save(
                update_fields=[
                    "raw_text",
                    "chunk_count",
                    "byte_size",
                    "status",
                    "error",
                    "updated_at",
                ]
            )

        log.info("ingest_document: %s ready, %d chunks", doc.id, len(chunks_text))

    except PermanentIngestError as exc:
        log.warning("ingest_document: %s failed permanently: %s", document_id, exc)
        _record_failure(document_id, str(exc), retrying=False)
        raise
    except Exception as exc:
        log.exception("ingest_document: %s failed", document_id)
        if self.request.retries < MAX_RETRIES:
            _record_failure(
                document_id,
                f"temporary error ({type(exc).__name__}); retrying automatically",
                retrying=True,
            )
        else:
            _record_failure(
                document_id,
                f"ingestion failed after {MAX_RETRIES + 1} attempts "
                f"({type(exc).__name__}); see the worker log, then reindex",
                retrying=False,
            )
        raise


def _record_failure(document_id: int, message: str, *, retrying: bool) -> None:
    """Record a failed attempt without ever demoting a READY document.

    A document with a retry scheduled goes back to `pending`; otherwise it
    is `failed` until someone reindexes it.
    """
    new_status = Document.Status.PENDING if retrying else Document.Status.FAILED
    Document.objects.filter(id=document_id).exclude(
        status=Document.Status.READY
    ).update(status=new_status, error=message[:2000], updated_at=timezone.now())


def _load_text(doc: Document, extract) -> tuple[str, int]:
    """Return (plain text, byte size) for a document.

    Prefers the original bytes on the upload volume (verified against the
    stored checksum). If they are gone — e.g. the database was restored on
    a fresh host without the uploads volume (ADR-0039) — a reindex falls
    back to the extracted text kept in Document.raw_text.
    """
    raw = _read_raw_bytes(doc)
    if raw is None:
        if doc.raw_text:
            log.info(
                "ingest_document: %s bytes missing; re-chunking stored text", doc.id
            )
            return doc.raw_text, doc.byte_size
        raise PermanentIngestError(
            "the uploaded file is no longer on the server; upload it again"
        )

    # Verify checksum — guards against silent corruption on the volume.
    if hashlib.sha256(raw).hexdigest() != doc.checksum:
        raise PermanentIngestError(
            "the stored file does not match its checksum; upload it again"
        )
    try:
        extracted = extract(raw, doc.kind)
    except ValueError as exc:
        raise PermanentIngestError(f"unsupported document kind {doc.kind!r}") from exc
    except Exception as exc:
        # PyMuPDF raises its own types for damaged / encrypted PDFs.
        log.warning("ingest_document: %s extraction failed: %r", doc.id, exc)
        raise PermanentIngestError(
            "the file could not be read (damaged or password-protected?)"
        ) from exc
    return extracted.text, len(raw)


def _read_raw_bytes(doc: Document) -> bytes | None:
    """Read the raw bytes for a document from the local upload volume.

    The path is built from the owner + checksum so it is stable across
    restarts. Returns None if the file is missing (e.g. volume rotated) or
    if the row's checksum is not a SHA-256 digest (a corrupted or legacy
    row is skipped rather than opening a path we cannot prove is safe).
    """
    from .storage import log_safe, read_upload, upload_path

    if upload_path(doc.owner, doc.checksum) is None:
        log.error(
            "refusing to read document %s: checksum %s is not a sha256 hex digest",
            doc.pk,
            log_safe(str(doc.checksum or ""), limit=64),
        )
        return None
    return read_upload(doc.owner, doc.checksum)
