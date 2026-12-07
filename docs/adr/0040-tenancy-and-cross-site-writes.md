# ADR-0040: tenant resolution and cross-site write protection for the API

- **Status:** accepted
- **Date:** 2026-12-06
- **Supersedes:** none (extends ADR-0037 app hardening)

## Context

docubot has no login of its own: the reverse proxy authenticates and
nginx sets `X-Docubot-Owner` to `$remote_user`, overwriting anything the
client sent. Two gaps remained in v1.3.x:

1. **Owner handling was duplicated and unvalidated.** Each view read the
   header itself. A blank value became the owner `""`, and
   `retrieve(owner="")` skipped the owner filter, i.e. it searched every
   tenant's chunks. Values longer than the 128-character column or
   containing NUL bytes failed in Postgres with HTTP 500.
2. **No CSRF defence on the API.** DRF exempts views without session
   authentication from CSRF. Once an operator enables the documented nginx
   Basic Auth, browsers attach the cached credentials to requests fired by
   any other site, so a malicious page could upload or delete documents or
   spend the victim's LLM budget.

## Decision

- `config/tenancy.py` is the only place that turns a request into an
  owner: missing or blank means `anonymous`; >128 characters or control
  characters are a 400. `retrieve()` refuses a blank owner.
- `config/origin.py` (`CrossOriginWriteMiddleware`) rejects POST, PUT,
  PATCH and DELETE under `/api/` with 403 when the browser marks the
  request as cross-site: `Sec-Fetch-Site: cross-site`, or an `Origin`
  whose host is not this host and not in `DOCUBOT_CORS_ORIGINS` /
  `CSRF_TRUSTED_ORIGINS` (`Origin: null` included). Requests without
  either header (curl, scripts, k6) carry no ambient credentials and pass.
- Hosts are compared without the port, because nginx forwards `$host`
  (no port) while the browser's Origin includes it.

## Rationale

- **Origin checking over CSRF tokens.** Tokens need a session and a page
  that embeds them; the API is consumed by a static page and by scripts.
  Every browser that supports Basic Auth sends `Origin` on cross-origin
  writes, and current browsers send `Sec-Fetch-Site` too.
- **SameSite cookies do not apply.** Basic credentials are not cookies.
- **Rejecting requests without Origin was rejected:** it would break every
  non-browser client for no gain, since they hold no ambient credentials.

## Consequences

- A UI served from another origin must be listed in
  `DOCUBOT_CORS_ORIGINS`.
- The rate limiter keys on the normalized, hashed owner, so hostile
  headers cannot inject control characters into or bloat Redis keys.
