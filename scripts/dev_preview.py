#!/usr/bin/env python3
"""dev_preview.py — run docubot locally with no Docker, Postgres or Redis.

The real Django app (same views, middleware, templates and ingest task)
on a SQLite file, with the deterministic `stub` LLM and lexical `stub`
embeddings, Celery tasks executed inline, and the demo corpus preloaded.
Ideal for UI work and for trying the product in ten seconds:

    make preview                  # http://127.0.0.1:8765/app/
    python scripts/dev_preview.py --port 9000 --no-seed

Not for production. pgvector's `<=>` operator does not exist in SQLite, so
retrieval is swapped for an exact cosine search in Python (fine for a few
hundred chunks). Everything else is the code that ships.

    python scripts/dev_preview.py --check

runs the end-to-end product flow through the HTTP stack — upload, ingest,
ask, follow up, cite — and exits non-zero if any step fails. CI runs it.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CORPUS = REPO / "tests" / "demo-corpus"


def configure(data_dir: Path, port: int) -> None:
    """Point the test settings at a file database and local folders."""
    sys.path.insert(0, str(REPO / "app"))
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings_test"
    os.environ["DOCUBOT_TEST_DB"] = "sqlite"
    os.environ["DOCUBOT_TEST_UPLOAD_ROOT"] = str(data_dir / "uploads")
    os.environ.setdefault("DOCUBOT_RETRIEVAL_MIN_SCORE", "0.05")
    os.environ["DOCUBOT_LLM_PROVIDER"] = "stub"
    os.environ["DOCUBOT_EMBED_PROVIDER"] = "stub"
    os.environ["DJANGO_ALLOWED_HOSTS"] = "127.0.0.1,localhost,testserver"
    os.environ.setdefault("DOCUBOT_CORS_ORIGINS", f"http://127.0.0.1:{port}")

    from django.conf import settings

    settings.DATABASES["default"]["NAME"] = str(data_dir / "db.sqlite3")

    import django

    django.setup()

    from django.core.management import call_command

    call_command("migrate", run_syncdb=True, verbosity=0)
    _install_python_retrieval()


def _install_python_retrieval() -> None:
    """Replace pgvector search with an exact cosine search over SQLite rows."""
    from chat import views as chat_views
    from documents.models import Chunk, Document
    from rag.embeddings import embed_texts
    from rag.retrieval import RetrievalHit, default_min_score

    def retrieve(query, *, owner, top_k=5, min_score=None):
        if not owner or not owner.strip():
            raise ValueError("retrieve() requires a non-blank owner")
        floor = default_min_score() if min_score is None else min_score
        qvec = embed_texts([query])[0]
        scored = []
        chunks = Chunk.objects.select_related("document").filter(
            document__owner=owner, document__status=Document.Status.READY
        )
        for chunk in chunks:
            vec = [float(x) for x in chunk.embedding]
            scored.append((sum(a * b for a, b in zip(qvec, vec, strict=True)), chunk))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            RetrievalHit(
                chunk_id=c.id,
                document_id=c.document_id,
                document_title=c.document.title,
                ordinal=c.ordinal,
                text=c.text,
                score=score,
            )
            for score, c in scored[:top_k]
            if score >= floor
        ]

    chat_views.retrieve = retrieve


def seed(owner: str = "anonymous") -> int:
    """Upload the demo corpus through the API; returns the number of files."""
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.test import Client

    client = Client()
    files = sorted(CORPUS.glob("*.md"))
    for path in files:
        resp = client.post(
            "/api/documents/",
            {"file": SimpleUploadedFile(path.name, path.read_bytes())},
            HTTP_X_DOCUBOT_OWNER=owner,
        )
        if resp.status_code not in (200, 201):
            raise SystemExit(
                f"[preview] upload of {path.name} failed: {resp.content!r}"
            )
    return len(files)


def check() -> int:
    """End-to-end product flow; returns a process exit code."""
    from django.test import Client

    client = Client()
    owner = {"HTTP_X_DOCUBOT_OWNER": "preview-check"}

    def fail(step: str, resp) -> int:
        print(f"[check] FAIL {step}: HTTP {resp.status_code} {resp.content[:300]!r}")
        return 1

    count = seed("preview-check")
    docs = client.get("/api/documents/", **owner).json()
    states = sorted(d["status"] for d in docs)
    if states != ["ready"] * count:
        print(f"[check] FAIL ingest: statuses {states}")
        return 1
    print(f"[check] ok   {count} documents uploaded and ingested")

    first = client.post(
        "/api/chat/",
        {"question": "What is docubot?"},
        content_type="application/json",
        **owner,
    )
    if first.status_code != 200 or not first.json()["citations"]:
        return fail("grounded answer", first)
    conv_id = first.json()["conversation_id"]
    print(f"[check] ok   answer cites {len(first.json()['citations'])} passage(s)")

    follow = client.post(
        "/api/chat/",
        {"question": "How is it deployed?", "conversation_id": conv_id},
        content_type="application/json",
        **owner,
    )
    if follow.status_code != 200 or follow.json()["conversation_id"] != conv_id:
        return fail("follow-up", follow)
    detail = client.get(f"/api/conversations/{conv_id}/", **owner).json()
    if detail["message_count"] != 4:
        print(f"[check] FAIL history: {detail['message_count']} messages")
        return 1
    print("[check] ok   follow-up kept the conversation (4 messages)")

    ui = client.get("/app/")
    if ui.status_code != 200:
        return fail("chat UI", ui)
    print("[check] ok   chat UI served")
    print("[check] PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument(
        "--data-dir",
        type=Path,
        default=REPO / ".dev-preview",
        help="where the SQLite file and uploads live (wiped on start)",
    )
    ap.add_argument("--no-seed", action="store_true", help="start with no documents")
    ap.add_argument("--check", action="store_true", help="run the E2E check and exit")
    args = ap.parse_args()

    shutil.rmtree(args.data_dir, ignore_errors=True)
    args.data_dir.mkdir(parents=True)
    configure(args.data_dir, args.port)

    if args.check:
        return check()
    if not args.no_seed:
        print(f"[preview] loaded {seed()} demo documents from {CORPUS}")

    from django.core.management import call_command

    print(f"[preview] open http://127.0.0.1:{args.port}/app/  (Ctrl+C to stop)")
    call_command("runserver", f"127.0.0.1:{args.port}", use_reloader=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
