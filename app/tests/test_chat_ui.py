"""The single-page chat UI at /app/ (app/templates/chat.html)."""

from __future__ import annotations

import re

import pytest

pytestmark = pytest.mark.django_db


@pytest.fixture
def page(api):
    resp = api.get("/app/")
    assert resp.status_code == 200
    assert resp["Content-Type"].startswith("text/html")
    return resp.content.decode()


def test_ui_makes_no_third_party_requests(page):
    """A self-hosted product must not leak visitor IPs to a CDN."""
    external = re.findall(r"""(?:src|href)=["'](https?:)?//""", page)
    assert external == []
    assert "fonts.googleapis" not in page


def test_ui_uses_the_v14_api_surface(page):
    for path in (
        "/api/me/",
        "/api/documents/",
        "/reindex/",
        "/api/conversations/",
        "/api/chat/",
        "conversation_id",
    ):
        assert path in page, path


def test_ui_escapes_server_text_before_inserting_html(page):
    # Every server-provided string goes through escapeHtml(); the helper
    # must cover the five HTML-significant characters.
    helper = page[page.index("function escapeHtml") :][:300]
    for ch in ("&amp;", "&lt;", "&gt;", "&quot;", "&#39;"):
        assert ch in helper


def test_ui_is_served_with_anti_framing_header(api):
    assert api.get("/app/")["X-Frame-Options"] == "DENY"
