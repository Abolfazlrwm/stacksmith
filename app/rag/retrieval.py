"""Retrieval — find the most relevant Chunks for a query.

Uses pgvector's cosine-distance operator (`<=>`) for ANN search over the
HNSW index created in the documents migration.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from django.db import DatabaseError, connection, transaction
from documents.models import Chunk, Document

log = logging.getLogger(__name__)


@dataclass
class RetrievalHit:
    """One retrieved passage, with everything the chat layer needs to cite it."""

    chunk_id: int
    document_id: int
    document_title: str
    ordinal: int
    text: str
    score: float  # similarity, higher is better (1 - cosine_distance)


def default_min_score() -> float:
    """Similarity floor below which a chunk is not worth citing.

    0.20 suits all-MiniLM-L6-v2. Other models have different similarity
    distributions (and the lexical stub scores keyword overlap low), so
    operators tune it with DOCUBOT_RETRIEVAL_MIN_SCORE.
    """
    return float(os.environ.get("DOCUBOT_RETRIEVAL_MIN_SCORE", "0.20"))


def retrieve(
    query: str, *, owner: str, top_k: int = 5, min_score: float | None = None
) -> list[RetrievalHit]:
    """Find the top_k chunks most similar to `query`, restricted to `owner`.

    `owner` is mandatory and must be non-blank: it is the multi-user
    isolation boundary (user A must never retrieve user B's documents).
    Before v1.4.0 an empty owner silently dropped the filter and searched
    every tenant's corpus; that is now a programming error.
    """
    from .embeddings import embed_texts

    if not owner or not owner.strip():
        raise ValueError("retrieve() requires a non-blank owner")
    if not query.strip():
        return []
    if min_score is None:
        min_score = default_min_score()

    # Embed the query with the same model/provider used for chunks.
    qvec = embed_texts([query])[0]

    # Only READY documents of this owner; never a half-ingested document.
    # .only() keeps the row narrow: select_related("document") would
    # otherwise load each hit's full Document.raw_text (the whole extracted
    # file) and every chunk's 384-float embedding, none of which is used.
    qs = (
        Chunk.objects.select_related("document")
        .filter(
            document__owner=owner,
            document__status=Document.Status.READY,
            embedding__isnull=False,
        )
        .only("id", "ordinal", "text", "document", "document__title")
        .annotate(distance=models_pgvector_distance(qvec))
        .order_by("distance")[:top_k]
    )

    with transaction.atomic():
        _enable_iterative_index_scan()
        rows = list(qs)
    # relaxed_order may return near-ties slightly out of order; re-sort.
    rows.sort(key=lambda c: float(c.distance))

    hits: list[RetrievalHit] = []
    for chunk in rows:
        # Convert distance (0=identical, 2=opposite) to similarity.
        sim = 1.0 - float(chunk.distance)
        if sim < min_score:
            continue
        hits.append(
            RetrievalHit(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_title=chunk.document.title,
                ordinal=chunk.ordinal,
                text=chunk.text,
                score=sim,
            )
        )
    return hits


def _enable_iterative_index_scan() -> None:
    """Let the HNSW scan keep going until the owner filter is satisfied.

    An HNSW index scan returns the ``hnsw.ef_search`` (default 40) nearest
    chunks across *all* tenants; the owner/status filter is applied
    afterwards. With many tenants, a user's own chunks may not be among
    those 40 and retrieval returns nothing even though they have matching
    documents. pgvector >= 0.8 fixes this with iterative index scans.

    SET LOCAL lasts until the end of the surrounding transaction. It runs in
    a savepoint so an older pgvector (unknown parameter) degrades to the
    previous behaviour instead of aborting the transaction.
    """
    if connection.vendor != "postgresql":
        return
    try:
        with transaction.atomic(), connection.cursor() as cur:
            cur.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
    except DatabaseError:
        log.info("pgvector without iterative index scans; using a plain HNSW scan")


# Tiny shim so the import inside `retrieve` works without polluting the
# top-level namespace with django-pgvector internals. `pgvector.django`
# exposes a `CosineDistance` expression; we use it through a deferred
# import to keep this module importable even if pgvector is not installed.
def models_pgvector_distance(vec):
    from pgvector.django import CosineDistance

    return CosineDistance("embedding", vec)
