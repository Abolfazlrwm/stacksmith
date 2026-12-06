"""Tenant identity — the one place that turns a request into an owner.

The reverse proxy authenticates the visitor and sets ``X-Docubot-Owner``
(nginx/default.conf overwrites whatever the client sent with
``$remote_user``). Every owner-scoped query in the app goes through
``owner_from_request()`` so the rules below cannot drift between views:

* A missing or blank header is the shared ``anonymous`` tenant. A blank
  value must never become ``""``: an empty owner used to disable the owner
  filter in retrieval, i.e. search every tenant's documents.
* Surrounding whitespace is stripped.
* Values longer than the model column (128) or containing control
  characters are rejected with 400. Before this, Postgres raised
  ``DataError`` (value too long / NUL byte) and the request failed with 500.
"""

from __future__ import annotations

import re

from rest_framework.exceptions import ParseError

OWNER_HEADER = "X-Docubot-Owner"
ANONYMOUS_OWNER = "anonymous"
MAX_OWNER_LEN = 128

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class InvalidOwner(ValueError):
    """The owner header is present but unusable."""


def normalize_owner(raw: str | None) -> str:
    """Return the canonical owner for a raw header value.

    Raises InvalidOwner when the value is too long or contains control
    characters.
    """
    value = (raw or "").strip()
    if not value:
        return ANONYMOUS_OWNER
    if len(value) > MAX_OWNER_LEN:
        raise InvalidOwner(f"owner must be at most {MAX_OWNER_LEN} characters")
    if _CONTROL_CHARS.search(value):
        raise InvalidOwner("owner must not contain control characters")
    return value


def owner_from_request(request) -> str:
    """Resolve the owner for a DRF/Django request; invalid values raise 400."""
    try:
        return normalize_owner(request.headers.get(OWNER_HEADER))
    except InvalidOwner as exc:
        # ParseError renders as {"detail": "..."} with status 400.
        raise ParseError(f"invalid {OWNER_HEADER} header: {exc}") from exc
