"""Tenant identity: header normalization and its enforcement at the API.

Regression coverage for two v1.3.x defects:

* a blank X-Docubot-Owner became the owner "" — and retrieve(owner="")
  silently dropped the owner filter, searching every tenant's chunks;
* an over-long or control-character owner reached Postgres and failed
  with DataError (HTTP 500) instead of a 400.
"""

from __future__ import annotations

import pytest
from config.tenancy import (
    ANONYMOUS_OWNER,
    MAX_OWNER_LEN,
    InvalidOwner,
    normalize_owner,
)
from rag.retrieval import retrieve

# ---------------------------------------------------------------------------
# normalize_owner — pure function
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("raw", [None, "", " ", "\t  "])
def test_missing_or_blank_owner_is_anonymous(raw):
    assert normalize_owner(raw) == ANONYMOUS_OWNER


def test_owner_is_stripped():
    assert normalize_owner("  alice  ") == "alice"


def test_owner_at_column_limit_is_accepted():
    assert normalize_owner("a" * MAX_OWNER_LEN) == "a" * MAX_OWNER_LEN


def test_owner_over_column_limit_is_rejected():
    with pytest.raises(InvalidOwner, match="at most"):
        normalize_owner("a" * (MAX_OWNER_LEN + 1))


@pytest.mark.parametrize("raw", ["al\x00ice", "bob\x1b[31m", "eve\x7f"])
def test_control_characters_are_rejected(raw):
    with pytest.raises(InvalidOwner, match="control"):
        normalize_owner(raw)


def test_ordinary_identities_pass_through_unchanged():
    for raw in ("alice", "acme.team-7", "user@example.com", "Ünïcode Name"):
        assert normalize_owner(raw) == raw


# ---------------------------------------------------------------------------
# retrieval refuses to run unscoped
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("owner", ["", "   "])
def test_retrieve_requires_an_owner(owner):
    with pytest.raises(ValueError, match="owner"):
        retrieve("what is docubot?", owner=owner)


# ---------------------------------------------------------------------------
# enforcement at the HTTP boundary
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_blank_header_lists_the_anonymous_tenant(api):
    from documents.models import Document

    Document.objects.create(
        owner="anonymous", title="shared", kind="text", checksum="a"
    )
    Document.objects.create(owner="alice", title="private", kind="text", checksum="b")
    resp = api.get("/api/documents/", HTTP_X_DOCUBOT_OWNER="  ")
    assert resp.status_code == 200
    assert [d["title"] for d in resp.json()] == ["shared"]


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/api/documents/", "/api/conversations/", "/api/me/"])
def test_overlong_owner_is_a_400_not_a_500(api, path):
    resp = api.get(path, HTTP_X_DOCUBOT_OWNER="x" * 500)
    assert resp.status_code == 400
    assert "X-Docubot-Owner" in resp.json()["detail"]


@pytest.mark.django_db
def test_control_character_owner_is_rejected_on_chat(api):
    resp = api.post(
        "/api/chat/",
        {"question": "hi"},
        format="json",
        HTTP_X_DOCUBOT_OWNER="mallory\x00",
    )
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# rate-limit keys use the normalized, hashed identity
# ---------------------------------------------------------------------------


def test_ratelimit_key_is_normalized_and_bounded():
    from config.ratelimit import _client_key
    from django.test import RequestFactory

    rf = RequestFactory()
    plain = _client_key(rf.get("/", HTTP_X_DOCUBOT_OWNER="alice"), "chat")
    padded = _client_key(rf.get("/", HTTP_X_DOCUBOT_OWNER="  alice "), "chat")
    hostile = _client_key(rf.get("/", HTTP_X_DOCUBOT_OWNER="x\x00" * 4000), "chat")
    assert plain == padded
    assert len(hostile) < 64
    assert all(c.isprintable() for c in hostile)
