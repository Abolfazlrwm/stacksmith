"""Cross-origin write protection on /api/ (config/origin.py)."""

from __future__ import annotations

import pytest
from chat.models import Conversation
from django.core.files.uploadedfile import SimpleUploadedFile
from documents.models import Document

pytestmark = pytest.mark.django_db

ALICE = {"HTTP_X_DOCUBOT_OWNER": "alice"}


@pytest.fixture(autouse=True)
def no_vector_search(monkeypatch):
    """Allowed requests reach the chat view; pgvector is not on SQLite."""
    from chat import views as chat_views

    monkeypatch.setattr(chat_views, "retrieve", lambda *a, **k: [])


def _chat(api, **headers):
    return api.post("/api/chat/", {"question": "hi"}, format="json", **ALICE, **headers)


# --- rejected: a browser on another site ----------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"HTTP_ORIGIN": "https://evil.example"},
        {"HTTP_ORIGIN": "null"},  # sandboxed iframe / data: URL
        {"HTTP_ORIGIN": "https://testserver.evil.example"},
        {"HTTP_SEC_FETCH_SITE": "cross-site"},
        {"HTTP_ORIGIN": "https://evil.example", "HTTP_SEC_FETCH_SITE": "cross-site"},
    ],
)
def test_cross_site_chat_is_rejected_before_any_work(api, headers):
    resp = _chat(api, **headers)
    assert resp.status_code == 403
    assert resp.json()["detail"].startswith("cross-site")
    assert not Conversation.objects.exists()


def test_cross_site_form_upload_is_rejected(api, upload_root):
    resp = api.post(
        "/api/documents/",
        {"file": SimpleUploadedFile("x.txt", b"planted")},
        format="multipart",
        HTTP_ORIGIN="https://evil.example",
        **ALICE,
    )
    assert resp.status_code == 403
    assert not Document.objects.exists()


def test_cross_site_delete_is_rejected(api):
    doc = Document.objects.create(owner="alice", title="t", kind="text", checksum="c")
    resp = api.delete(
        f"/api/documents/{doc.id}/", HTTP_SEC_FETCH_SITE="cross-site", **ALICE
    )
    assert resp.status_code == 403
    assert Document.objects.filter(id=doc.id).exists()


# --- allowed ---------------------------------------------------------------


def test_same_origin_browser_request_is_allowed(api):
    resp = _chat(
        api, HTTP_ORIGIN="http://testserver", HTTP_SEC_FETCH_SITE="same-origin"
    )
    assert resp.status_code == 200


def test_origin_port_is_ignored_because_nginx_forwards_host_without_it(api):
    # nginx sends Host: $host (no port); the browser's Origin has :8080.
    assert _chat(api, HTTP_ORIGIN="http://testserver:8080").status_code == 200


def test_allow_listed_dev_origin_is_allowed(api, settings):
    settings.CORS_ALLOWED_ORIGINS = ["http://localhost:5173"]
    resp = _chat(
        api, HTTP_ORIGIN="http://localhost:5173", HTTP_SEC_FETCH_SITE="cross-site"
    )
    assert resp.status_code == 200


def test_non_browser_clients_without_origin_are_allowed(api):
    assert _chat(api).status_code == 200


def test_safe_methods_are_never_blocked(api):
    resp = api.get("/api/documents/", HTTP_ORIGIN="https://evil.example", **ALICE)
    assert resp.status_code == 200


def test_paths_outside_the_api_are_not_affected(api):
    # The admin is covered by Django's own CSRF middleware instead.
    resp = api.get("/health/live/", HTTP_SEC_FETCH_SITE="cross-site")
    assert resp.status_code == 200
