"""Conversation history API and /api/me/ (v1.4.0)."""

from __future__ import annotations

import pytest
from chat.models import Conversation, Message

pytestmark = pytest.mark.django_db

ALICE = {"HTTP_X_DOCUBOT_OWNER": "alice"}
BOB = {"HTTP_X_DOCUBOT_OWNER": "bob"}


def _conv(owner="alice", title="t", turns=1):
    conv = Conversation.objects.create(owner=owner, title=title)
    for i in range(turns):
        Message.objects.create(conversation=conv, role="user", content=f"q{i}")
        Message.objects.create(
            conversation=conv,
            role="assistant",
            content=f"a{i} [1]",
            citations=[
                {
                    "chunk_id": 1,
                    "document_id": 2,
                    "document_title": "doc",
                    "ordinal": 0,
                    "score": 0.5,
                    "snippet": "s",
                }
            ],
            retrieved_count=1,
            model="stub",
        )
    return conv


def test_list_is_owner_scoped_and_newest_first(api):
    older = _conv(title="older")
    newer = _conv(title="newer", turns=2)
    _conv(owner="bob", title="bob's")
    Conversation.objects.filter(id=newer.id).update(updated_at=older.updated_at)
    Conversation.objects.filter(id=older.id).update(
        updated_at=older.updated_at.replace(year=2020)
    )
    resp = api.get("/api/conversations/", **ALICE)
    assert resp.status_code == 200
    body = resp.json()
    assert [c["title"] for c in body] == ["newer", "older"]
    assert body[0]["message_count"] == 4
    assert set(body[0]) == {"id", "title", "created_at", "updated_at", "message_count"}


def test_list_limit_is_validated(api):
    for i in range(3):
        _conv(title=str(i))
    assert len(api.get("/api/conversations/?limit=2", **ALICE).json()) == 2
    assert api.get("/api/conversations/?limit=0", **ALICE).status_code == 400
    assert api.get("/api/conversations/?limit=201", **ALICE).status_code == 400
    assert api.get("/api/conversations/?limit=abc", **ALICE).status_code == 400


def test_detail_returns_messages_in_order_with_citations(api):
    conv = _conv(turns=2)
    resp = api.get(f"/api/conversations/{conv.id}/", **ALICE)
    assert resp.status_code == 200
    msgs = resp.json()["messages"]
    assert [m["content"] for m in msgs] == ["q0", "a0 [1]", "q1", "a1 [1]"]
    assert msgs[1]["citations"][0]["document_title"] == "doc"
    assert "usage" not in msgs[1]


def test_detail_query_count_does_not_grow_with_messages(
    api, django_assert_max_num_queries
):
    conv = _conv(turns=20)
    with django_assert_max_num_queries(3):
        api.get(f"/api/conversations/{conv.id}/", **ALICE)


def test_other_owners_conversation_is_404(api):
    conv = _conv()
    assert api.get(f"/api/conversations/{conv.id}/", **BOB).status_code == 404
    resp = api.delete(f"/api/conversations/{conv.id}/", **BOB)
    assert resp.status_code == 404
    assert Conversation.objects.filter(id=conv.id).exists()


def test_delete_removes_conversation_and_messages(api):
    conv = _conv(turns=3)
    resp = api.delete(f"/api/conversations/{conv.id}/", **ALICE)
    assert resp.status_code == 204
    assert not Conversation.objects.exists()
    assert not Message.objects.exists()


# --- /api/me/ --------------------------------------------------------------


def test_me_reports_effective_owner_and_local_providers(api, monkeypatch):
    monkeypatch.setenv("DOCUBOT_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("DOCUBOT_EMBED_PROVIDER", "local")
    body = api.get("/api/me/", **ALICE).json()
    assert body["owner"] == "alice"
    assert body["anonymous"] is False
    assert body["llm_provider"] == "ollama"
    assert body["remote_llm"] is False
    assert body["remote_embeddings"] is False
    assert body["max_upload_bytes"] > 0


def test_me_flags_remote_providers(api, monkeypatch):
    monkeypatch.setenv("DOCUBOT_LLM_PROVIDER", "openai")
    monkeypatch.setenv("DOCUBOT_EMBED_PROVIDER", "openai")
    body = api.get("/api/me/").json()
    assert body["owner"] == "anonymous"
    assert body["anonymous"] is True
    assert body["remote_llm"] is True
    assert body["remote_embeddings"] is True


def test_me_exposes_no_secrets(api, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-should-never-leak")
    monkeypatch.setenv("DOCUBOT_OLLAMA_URL", "http://10.1.2.3:11434")
    text = api.get("/api/me/").content.decode()
    assert "sk-test" not in text
    assert "10.1.2.3" not in text
