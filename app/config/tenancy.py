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


TOO_LONG = f"owner must be at most {MAX_OWNER_LEN} characters"
HAS_CONTROL_CHARS = "owner must not contain control characters"


def owner_problem(value: str) -> str | None:
    """Return a fixed description of what is wrong with `value`, or None."""
    if len(value) > MAX_OWNER_LEN:
        return TOO_LONG
    if _CONTROL_CHARS.search(value):
        return HAS_CONTROL_CHARS
    return None


def normalize_owner(raw: str | None) -> str:
    """Return the canonical owner for a raw header value.

    Raises InvalidOwner when the value is too long or contains control
    characters.
    """
    value = (raw or "").strip()
    if not value:
        return ANONYMOUS_OWNER
    problem = owner_problem(value)
    if problem is not None:
        raise InvalidOwner(problem)
    return value


def owner_from_request(request) -> str:
    """Resolve the owner for a DRF/Django request; invalid values raise 400.

    The 400 message is built from the constants above, never from an
    exception object, so no exception text can reach a response.
    """
    value = (request.headers.get(OWNER_HEADER) or "").strip()
    problem = owner_problem(value) if value else None
    if problem is not None:
        # ParseError renders as {"detail": "..."} with status 400.
        raise ParseError(f"invalid {OWNER_HEADER} header: {problem}")
    return normalize_owner(value)
