"""Retrieval against a real pgvector database (DOCUBOT_TEST_DB=postgres).

Skipped on SQLite. The `integration` CI job runs these with the real
migrations, so the HNSW index from documents/0002 exists.
"""

from __future__ import annotations

import pytest
from django.db import connection
from documents.models import Chunk, Document
from rag.embeddings import embed_texts
from rag.retrieval import retrieve

pytestmark = [pytest.mark.postgres, pytest.mark.django_db]


def _doc(owner, texts, status=Document.Status.READY, title=None):
    doc = Document.objects.create(
        owner=owner,
        title=title or f"{owner}-doc",
        kind="text",
        checksum=f"{owner}-{len(texts)}-{texts[0][:20]}",
        status=status,
    )
    Chunk.objects.bulk_create(
        Chunk(document=doc, ordinal=i, text=t, embedding=v)
        for i, (t, v) in enumerate(zip(texts, embed_texts(texts), strict=True))
    )
    return doc


def test_migrations_created_the_hnsw_index():
    with connection.cursor() as cur:
        cur.execute(
            "SELECT indexdef FROM pg_indexes WHERE indexname = 'chunk_embedding_hnsw'"
        )
        row = cur.fetchone()
    assert row is not None
    assert "hnsw" in row[0] and "vector_cosine_ops" in row[0]


def test_results_are_ranked_and_scoped_to_the_owner():
    _doc("alice", ["backups are encrypted nightly", "chat ui renders citations"])
    _doc("bob", ["backups are encrypted nightly with age"])
    hits = retrieve("encrypted backups", owner="alice", top_k=5, min_score=0.0)
    assert hits, "expected at least one hit"
    assert all(h.document_title == "alice-doc" for h in hits)
    assert hits[0].text == "backups are encrypted nightly"
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


def test_only_ready_documents_are_searched():
    _doc("alice", ["restore drill runs in ci"], status=Document.Status.INGESTING)
    assert retrieve("restore drill", owner="alice", min_score=0.0) == []


def test_min_score_filters_weak_matches():
    _doc("alice", ["completely unrelated gardening notes"])
    assert retrieve("encrypted backups", owner="alice", min_score=0.5) == []


def _pgvector_version() -> str:
    with connection.cursor() as cur:
        cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        return cur.fetchone()[0]


def test_iterative_scan_is_enabled_inside_retrieval_transactions():
    from django.db import transaction
    from rag.retrieval import _enable_iterative_index_scan

    with transaction.atomic():
        _enable_iterative_index_scan()
        with connection.cursor() as cur:
            cur.execute("SHOW hnsw.iterative_scan")
            value = cur.fetchone()[0]
    assert value == "relaxed_order", f"pgvector {_pgvector_version()}: {value}"


def test_tenant_is_not_starved_by_closer_chunks_of_other_tenants():
    """Regression for the HNSW post-filter problem (iterative index scans).

    Bob owns 200 chunks (far more than ef_search) that are all *closer* to
    the query than any of Alice's.
    A plain HNSW scan returns the ef_search (40) nearest chunks overall —
    all Bob's — and the owner filter then leaves Alice with nothing.
    Sequential scans are disabled so the planner must use the index.
    """
    import random

    from django.db import transaction
    from rag.retrieval import _enable_iterative_index_scan, models_pgvector_distance

    query = "encrypted nightly backups retention policy"
    # Alice's documents exist first (as in a real shared deployment); Bob's
    # 200 chunks all contain the full query, so every one of them is closer
    # than Alice's, but each carries distinct filler words so they are not
    # near-duplicates (a dense duplicate cluster is a different HNSW recall
    # limit: pruned incoming links can make other nodes unreachable).
    _doc("alice", ["backups retention is thirty days", "nightly backups"])
    rng = random.Random(7)
    vocab = [f"term{n:03d}" for n in range(400)]
    _doc("bob", [f"{query} {' '.join(rng.sample(vocab, 3))}" for _ in range(200)])
    with connection.cursor() as cur:
        cur.execute("SET enable_seqscan = off")
    try:
        hits = retrieve(query, owner="alice", top_k=2, min_score=0.0)
        diagnostics = ""
        if len(hits) != 2:
            qs = (
                Chunk.objects.filter(document__owner="alice")
                .annotate(distance=models_pgvector_distance(embed_texts([query])[0]))
                .order_by("distance")[:2]
            )
            with transaction.atomic():
                _enable_iterative_index_scan()
                plan = qs.explain()
            diagnostics = f"pgvector {_pgvector_version()}\n{plan}"
    finally:
        with connection.cursor() as cur:
            cur.execute("RESET enable_seqscan")
    assert len(hits) == 2, diagnostics
    assert {h.document_title for h in hits} == {"alice-doc"}
