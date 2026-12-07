"""The hand-written OpenAPI spec must not drift from the code.

docs/api/README.md chose a hand-written spec and named drift as its
weakness; these tests make drift a test failure instead of a surprise.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from django.urls import URLPattern, URLResolver, get_resolver

SPEC_PATH = (
    Path(__file__).resolve().parents[2] / "docs" / "api" / "product-openapi.json"
)


@pytest.fixture(scope="module")
def spec():
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


def _api_routes() -> set[str]:
    """Every URL pattern under /api/, in OpenAPI path syntax."""
    routes: set[str] = set()

    def walk(patterns, prefix):
        for p in patterns:
            route = prefix + str(p.pattern)
            if isinstance(p, URLResolver):
                walk(p.url_patterns, route)
            elif isinstance(p, URLPattern):
                routes.add("/" + re.sub(r"<(?:\w+:)?(\w+)>", "{id}", route))

    walk(get_resolver().url_patterns, "")
    return {r for r in routes if r.startswith("/api/")}


def test_every_api_route_is_documented(spec):
    missing = _api_routes() - set(spec["paths"])
    assert not missing, f"routes missing from product-openapi.json: {sorted(missing)}"


def test_spec_documents_no_route_that_does_not_exist(spec):
    stale = set(spec["paths"]) - _api_routes()
    assert not stale, f"spec paths with no URL route: {sorted(stale)}"


def test_spec_version_matches_the_release(spec):
    version = (Path(__file__).resolve().parents[2] / "VERSION").read_text().strip()
    assert spec["info"]["version"] == version


@pytest.mark.parametrize(
    "schema, serializer_path",
    [
        ("Document", "documents.views.DocumentSerializer"),
        ("Conversation", "chat.serializers.ConversationSerializer"),
        ("Message", "chat.serializers.MessageSerializer"),
        ("Citation", "chat.serializers.CitationSerializer"),
        ("ChatResponse", "chat.serializers.ChatResponseSerializer"),
    ],
)
def test_schema_properties_match_serializer_fields(spec, schema, serializer_path):
    import importlib

    module, name = serializer_path.rsplit(".", 1)
    serializer = getattr(importlib.import_module(module), name)()
    documented = set(spec["components"]["schemas"][schema]["properties"])
    assert documented == set(serializer.fields), schema


def test_every_ref_resolves(spec):
    text = json.dumps(spec)
    for ref in set(re.findall(r'"\$ref": "#/([^"]+)"', text)):
        node = spec
        for part in ref.split("/"):
            assert part in node, f"dangling $ref #/{ref}"
            node = node[part]
