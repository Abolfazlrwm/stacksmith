"""API tests for POST /api/chat/ — conversation flow, failures, history.

Retrieval is replaced with a fake (pgvector operators are not available on
SQLite; the real query is covered by test_retrieval.py under Postgres). The
LLM runs through the deterministic `stub` provider unless a test swaps it.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from chat import views as chat_views
from chat.llm import LLMResponse, LLMUnavailable
from chat.models import Conversation, Message
from django.utils import timezone
from rag.retrieval import RetrievalHit

pytestmark = pytest.mark.django_db

ALICE = {"HTTP_X_DOCUBOT_OWNER": "alice"}

HIT = RetrievalHit(
    chunk_id=11,
    document_id=3,
    document_title="ops-handbook",
    ordinal=0,
    text="Backups run nightly at 02:00 and are encrypted with age.",
    score=0.82,
)


@pytest.fixture
def retrieval(monkeypatch):
    """Record retrieve() calls and return one canned hit."""
    calls: list[dict] = []

    def fake_retrieve(query, *, owner, top_k=5, min_score=0.2):
        calls.append({"query": query, "owner": owner, "top_k": top_k})
        return [HIT]

    monkeypatch.setattr(chat_views, "retrieve", fake_retrieve)
    return calls


@pytest.fixture
def llm_calls(monkeypatch):
    """Record llm.answer() calls; answer deterministically citing [1]."""
    calls: list[dict] = []

    def fake_answer(question, passages, *, owner="", history=None):
        calls.append({"question": question, "passages": passages, "history": history})
        return LLMResponse(text="Nightly at 02:00 [1].", model="fake", usage={})

    monkeypatch.setattr(chat_views, "llm_answer", fake_answer)
    return calls


def _ask(api, question, owner=ALICE, **body):
    return api.post(
        "/api/chat/", {"question": question, **body}, format="json", **owner
    )


def test_first_question_creates_a_conversation(api, retrieval, llm_calls):
    resp = _ask(api, "When do backups run?")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["answer"] == "Nightly at 02:00 [1]."
    assert body["retrieved_count"] == 1
    assert body["citations"][0]["document_title"] == "ops-handbook"
    conv = Conversation.objects.get(id=body["conversation_id"])
    assert conv.owner == "alice"
    assert conv.title == "When do backups run?"
    roles = list(conv.messages.values_list("role", flat=True))
    assert roles == ["user", "assistant"]
    assert retrieval == [
        {"query": "When do backups run?", "owner": "alice", "top_k": 5}
    ]
    assert llm_calls[0]["history"] == []


def test_stub_provider_end_to_end(api, retrieval):
    """No LLM fake: the real adapter dispatch with the stub provider."""
    resp = _ask(api, "When do backups run?")
    assert resp.status_code == 200
    assert resp.json()["model"] == "stub"
    assert resp.json()["citations"][0]["chunk_id"] == HIT.chunk_id


def test_follow_up_sends_history_and_contextualizes_retrieval(
    api, retrieval, llm_calls
):
    conv_id = _ask(api, "When do backups run?").json()["conversation_id"]
    resp = _ask(api, "Are they encrypted?", conversation_id=conv_id)
    assert resp.status_code == 200
    assert resp.json()["conversation_id"] == conv_id
    assert llm_calls[1]["history"] == [
        {"role": "user", "content": "When do backups run?"},
        {"role": "assistant", "content": "Nightly at 02:00 [1]."},
    ]
    # Retrieval sees the previous question too; the LLM gets the bare one.
    assert retrieval[1]["query"] == "When do backups run?\nAre they encrypted?"
    assert llm_calls[1]["question"] == "Are they encrypted?"
    assert Message.objects.filter(conversation_id=conv_id).count() == 4


def test_follow_up_bumps_conversation_updated_at(api, retrieval, llm_calls):
    conv_id = _ask(api, "first").json()["conversation_id"]
    stale = timezone.now() - timedelta(days=1)
    Conversation.objects.filter(id=conv_id).update(updated_at=stale)
    _ask(api, "second", conversation_id=conv_id)
    assert Conversation.objects.get(id=conv_id).updated_at > stale


def test_unknown_conversation_is_404_before_any_spend(api, retrieval, llm_calls):
    resp = _ask(api, "hello", conversation_id=999)
    assert resp.status_code == 404
    assert retrieval == [] and llm_calls == []


def test_other_owners_conversation_is_404(api, retrieval, llm_calls):
    conv_id = _ask(api, "mine").json()["conversation_id"]
    resp = _ask(
        api, "theirs", owner={"HTTP_X_DOCUBOT_OWNER": "bob"}, conversation_id=conv_id
    )
    assert resp.status_code == 404
    assert len(llm_calls) == 1  # only alice's original question


def test_missing_owner_header_uses_anonymous_tenant(api, retrieval, llm_calls):
    resp = _ask(api, "hello", owner={})
    assert resp.status_code == 200
    assert retrieval[0]["owner"] == "anonymous"


def test_llm_outage_is_a_clean_502_and_persists_nothing(api, retrieval, monkeypatch):
    def broken(*args, **kwargs):
        raise LLMUnavailable("openai request failed: APITimeoutError")

    monkeypatch.setattr(chat_views, "llm_answer", broken)
    resp = _ask(api, "When do backups run?")
    assert resp.status_code == 502
    assert resp.json() == {
        "detail": "the language model is unavailable; try again later"
    }
    assert not Conversation.objects.exists()


def test_retrieval_outage_is_a_clean_503(api, llm_calls, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("embedding model unavailable")

    monkeypatch.setattr(chat_views, "retrieve", broken)
    resp = _ask(api, "When do backups run?")
    assert resp.status_code == 503
    assert llm_calls == []


def test_question_is_validated(api, retrieval, llm_calls):
    assert _ask(api, "").status_code == 400
    assert _ask(api, "x" * 4001).status_code == 400
    assert _ask(api, "ok", top_k=0).status_code == 400
    assert _ask(api, "ok", top_k=21).status_code == 400
    assert retrieval == []


def test_history_is_bounded(api, retrieval, llm_calls):
    conv_id = _ask(api, "q0").json()["conversation_id"]
    for i in range(1, 6):
        _ask(api, f"q{i}", conversation_id=conv_id)
    from chat.llm import MAX_HISTORY_MESSAGES

    assert len(llm_calls[-1]["history"]) == MAX_HISTORY_MESSAGES
    # Oldest first, ending with the previous assistant answer.
    assert llm_calls[-1]["history"][-1]["role"] == "assistant"
    assert llm_calls[-1]["history"][-2] == {"role": "user", "content": "q4"}
