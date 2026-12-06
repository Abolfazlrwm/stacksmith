"""Embedding providers — turn text into vectors.

Default: a local sentence-transformers model that runs on the same VPS as
the app, so documents never leave the host. This is the whole point of
self-hosting docubot.

Production override: set DOCUBOT_EMBED_PROVIDER=openai to use OpenAI's
embedding API. Useful when you already pay for OpenAI and want the larger
1536-dim vectors; in that case also set the dimension in settings and the
Chunk model migration accordingly.

This module is imported lazily by the documents task, so a missing optional
dependency (e.g. sentence-transformers not installed in CI) does not break
the app — it only breaks ingestion.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import random
import re
from collections import Counter
from collections.abc import Sequence

log = logging.getLogger(__name__)


# All-MiniLM-L6-v2 is 384-dim. If you change the provider, change this and
# run a migration that alters the `embedding` column dimension.
EMBEDDING_DIM = 384
DEFAULT_MODEL_NAME = "all-MiniLM-L6-v2"


def get_provider() -> str:
    """Which provider are we using? Defaults to 'local'."""
    return os.environ.get("DOCUBOT_EMBED_PROVIDER", "local").lower()


def embed_texts(texts: Sequence[str]) -> list[list[float]]:
    """Embed a batch of texts. Returns one vector per input.

    Dispatches on DOCUBOT_EMBED_PROVIDER:
      - local   (default) — sentence-transformers on the VPS
      - openai            — OpenAI text-embedding-3-small (1536-dim)
      - stub              — deterministic lexical vectors (hashed bag of
                            words; no model, no network). For CI and
                            `make demo` only: it matches keywords, not
                            meaning.
    """
    if not texts:
        return []
    provider = get_provider()
    if provider == "local":
        return _embed_local(texts)
    if provider == "openai":
        return _embed_openai(texts)
    if provider == "stub":
        return _embed_stub(texts)
    raise NotImplementedError(f"unsupported embed provider: {provider!r}")


_STUB_TOKEN = re.compile(r"[a-z0-9]+")
# Function words carry no topic; dropping them keeps the stub's similarity
# driven by content words, the way a real embedding model behaves.
_STUB_STOPWORDS = frozenset(
    "a an and are as at be by can do does for from how i if in is it its of on "
    "or so that the this to was we what when where which who why will with you".split()
)


def _embed_stub(texts: Sequence[str]) -> list[list[float]]:
    """Deterministic lexical embeddings for tests, CI and `make demo`.

    Feature hashing over content words: each word is hashed to one of the
    384 dimensions (with a hashed sign) and weighted by 1 + ln(count), then
    the vector is normalized. Texts that share words therefore have a
    positive cosine similarity and unrelated texts are near zero, so
    retrieval, ranking and citations are exercised end to end without a
    model or network access. It is a keyword matcher, not a semantic model:
    never use it in production.

    Before v1.4.0 the stub seeded a PRNG with the whole text, so a question
    never resembled any chunk and the CI chat load test always took the
    "no context" path.
    """
    out: list[list[float]] = []
    for text in texts:
        counts = Counter(
            tok
            for tok in _STUB_TOKEN.findall(text.lower())
            if len(tok) > 1 and tok not in _STUB_STOPWORDS
        )
        vec = [0.0] * EMBEDDING_DIM
        for tok, n in counts.items():
            h = int.from_bytes(hashlib.sha256(tok.encode("utf-8")).digest()[:8], "big")
            sign = 1.0 if (h >> 32) & 1 else -1.0
            vec[h % EMBEDDING_DIM] += sign * (1.0 + math.log(n))
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            # No content words (empty, punctuation, stopwords only): fall
            # back to a text-seeded unit vector so the output is still a
            # valid, deterministic embedding.
            seed = int.from_bytes(
                hashlib.sha256(text.encode("utf-8")).digest()[:8], "big"
            )
            rng = random.Random(seed)
            vec = [rng.uniform(-1.0, 1.0) for _ in range(EMBEDDING_DIM)]
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        out.append([v / norm for v in vec])
    return out


def _embed_local(texts: Sequence[str]) -> list[list[float]]:
    """Run the sentence-transformers model on the host.

    The model is loaded once and cached on the module so repeated calls are
    fast. Downloading the model on first use requires network access; in an
    air-gapped deployment, pre-populate the HF cache or vendor the model.
    """
    global _LOCAL_MODEL
    if _LOCAL_MODEL is None:
        log.info("[rag] loading sentence-transformers model %s", DEFAULT_MODEL_NAME)
        from sentence_transformers import SentenceTransformer

        _LOCAL_MODEL = SentenceTransformer(
            DEFAULT_MODEL_NAME,
            device=os.environ.get("DOCUBOT_EMBED_DEVICE", "cpu"),
        )
    # The model returns a numpy array; convert to plain Python lists so
    # the ORM can store them via pgvector.
    vectors = _LOCAL_MODEL.encode(list(texts), show_progress_bar=False)
    return [list(map(float, v)) for v in vectors]


def _embed_openai(texts: Sequence[str]) -> list[list[float]]:
    """OpenAI embeddings. Requires OPENAI_API_KEY and a 1536-dim migration."""
    from openai import OpenAI

    client = OpenAI()  # picks up OPENAI_API_KEY from the environment
    resp = client.embeddings.create(
        input=list(texts),
        model="text-embedding-3-small",
    )
    # OpenAI returns embeddings in input order.
    return [list(map(float, d.embedding)) for d in resp.data]


# Module-level cache for the local model. Not thread-safe across workers,
# but Celery workers are prefork — each worker process gets its own copy.
_LOCAL_MODEL = None
