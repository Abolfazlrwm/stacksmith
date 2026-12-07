"""Cross-origin write protection for the JSON API (CSRF defence).

The API has no session authentication, so Django's CSRF middleware does not
apply to it (DRF exempts views without SessionAuthentication). That was safe
only while nothing ambient identified the caller. The documented way to give
visitors identities is nginx Basic Auth (nginx/default.conf), and browsers
attach cached Basic credentials to *every* request to the host — including a
form or fetch() fired by another site. A malicious page could then upload or
delete the victim's documents, or burn their LLM budget through /api/chat/.

This middleware rejects state-changing requests (POST, PUT, PATCH, DELETE)
under /api/ that a browser marks as coming from another site:

* ``Sec-Fetch-Site: cross-site`` (sent by all current browsers), or
* an ``Origin`` whose host is neither this host nor an allow-listed origin
  (``DOCUBOT_CORS_ORIGINS`` / ``CSRF_TRUSTED_ORIGINS``), including the opaque
  ``Origin: null``.

Requests with neither header are non-browser clients (curl, scripts, the
k6 load test): they carry no ambient credentials, so they are allowed.

Hosts are compared without the port on purpose: nginx forwards ``$host``
(no port), while the browser's Origin includes it (e.g. :8080 in dev).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from urllib.parse import urlsplit

from django.conf import settings
from django.http import HttpRequest, HttpResponse, JsonResponse

log = logging.getLogger(__name__)

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PROTECTED_PREFIX = "/api/"


def _hostname(origin: str) -> str | None:
    try:
        parts = urlsplit(origin)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return parts.hostname.lower()


def _request_hostname(request: HttpRequest) -> str | None:
    try:
        host = request.get_host()  # validated against ALLOWED_HOSTS
    except Exception:  # noqa: BLE001 - DisallowedHost; CommonMiddleware 400s it
        return None
    return _hostname(f"http://{host}")


def _trusted_origins() -> set[str]:
    configured = [
        *getattr(settings, "CORS_ALLOWED_ORIGINS", []),
        *getattr(settings, "CSRF_TRUSTED_ORIGINS", []),
    ]
    return {o.rstrip("/").lower() for o in configured if o}


def is_cross_site_write(request: HttpRequest) -> bool:
    """True if a browser is sending this unsafe /api/ request from another site."""
    if request.method not in UNSAFE_METHODS:
        return False
    if not request.path.startswith(PROTECTED_PREFIX):
        return False

    origin = request.headers.get("Origin")
    fetch_site = (request.headers.get("Sec-Fetch-Site") or "").lower()

    if origin is not None:
        normalized = origin.rstrip("/").lower()
        if normalized in _trusted_origins():
            return False
        origin_host = _hostname(origin)  # "null" and junk -> None
        return origin_host is None or origin_host != _request_hostname(request)

    # No Origin: older browsers on some same-origin requests, or a
    # non-browser client. Only an explicit cross-site marker is rejected.
    return fetch_site == "cross-site"


class CrossOriginWriteMiddleware:
    """Reject cross-site state-changing API requests with 403."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if is_cross_site_write(request):
            log.warning("rejected cross-site %s %s", request.method, request.path[:200])
            return JsonResponse(
                {"detail": "cross-site requests to this API are not allowed"},
                status=403,
            )
        return self.get_response(request)
