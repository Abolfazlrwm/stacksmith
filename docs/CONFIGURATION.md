# Configuration reference

Every runtime knob in StackSmith is an environment variable read from
`.env` (loaded by docker-compose via `env_file`). This page is the
authoritative reference; `.env.example` is the quick-start template and
`scripts/check-env.sh` is the pre-flight validator.

> **Principle.** Secrets are never committed. The default for every
> security-relevant value *fails closed* (ADR-0037): a missing
> `DJANGO_SECRET_KEY` refuses to boot, `ALLOWED_HOSTS` never defaults to
> `*`, `DEBUG` is `false` unless explicitly set.

## Generate the secrets you need

```bash
# Django session/signing key (required)
python -c "import secrets; print(secrets.token_urlsafe(50))"

# Postgres + Grafana passwords (required)
openssl rand -base64 24

# age key pair for encrypted off-host backups (ADR-0007)
age-keygen -o age.key        # private key — chmod 600, never commit
# the public key (age1...) goes in BACKUP_AGE_RECIPIENT
```

---

## Django / app

| Variable | Default | Required | Notes |
|---|---|---|---|
| `DJANGO_SECRET_KEY` | — | **yes (prod)** | Session/signing key. The app **refuses to boot** without it unless `DJANGO_ALLOW_INSECURE_SECRET_KEY=true` (dev/tests only). |
| `DJANGO_DEBUG` | `false` | no | Never set `true` in production. When true, CORS allows all origins. |
| `DJANGO_ALLOWED_HOSTS` | `docubot.example.com,localhost,127.0.0.1` | no | Comma-separated. Never defaults to `*`. Add every hostname the deployment serves. |
| `DJANGO_SSL_REDIRECT` | `false` | no | App-level http→https redirect. Off by default because the in-container readiness probe speaks plain HTTP; turn on only if the app is directly internet-facing. |
| `DJANGO_HSTS_PRELOAD` | `false` | no | Opt-in HSTS preload submission. Irrevocable — only set after registering at hstspreload.org. |
| `DJANGO_ALLOW_INSECURE_SECRET_KEY` | unset | no | Dev/tests only. Lets the app boot with a throwaway key. **Never in production.** |

## Postgres

| Variable | Default | Required | Notes |
|---|---|---|---|
| `POSTGRES_DB` | `docubot` | no | Database name. |
| `POSTGRES_USER` | `docubot` | no | Database role. |
| `POSTGRES_PASSWORD` | — | **yes (prod)** | `check-env.sh` rejects the `change-me` placeholder. |
| `POSTGRES_HOST` | `postgres` | no | Service name in the compose network. |
| `POSTGRES_PORT` | `5432` | no | |

## Redis & Celery

| Variable | Default | Notes |
|---|---|---|
| `REDIS_URL` | `redis://redis:6379/0` | Cache + session store. |
| `CELERY_RESULT_BACKEND` | `redis://redis:6379/2` | Separate DB index from the cache. |

## Gunicorn

| Variable | Default | Notes |
|---|---|---|
| `GUNICORN_WORKERS` | `3` | Tune to `2 × cores + 1` for a larger host. |
| `GUNICORN_TIMEOUT` | `60` | Matches nginx `proxy_read_timeout`. Keep above `DOCUBOT_LLM_TIMEOUT`. |

## Nginx

| Variable | Default | Notes |
|---|---|---|
| `NGINX_HTTP_PORT` | `80` | Host port mapping. |
| `NGINX_HTTPS_PORT` | `443` | Host port mapping. |

Body size limit is `50m`, matching `DATA_UPLOAD_MAX_MEMORY_SIZE` (both
layers agree — nginx 413s first, so a smaller nginx value would silently
lower the real ceiling). An API rate-limit zone (`30 r/s per IP, burst
10`) backs up the app-layer limiter so a Redis outage does not leave
`/api/` unprotected.

## Observability

| Variable | Default | Notes |
|---|---|---|
| `GRAFANA_ADMIN_USER` | `admin` | |
| `GRAFANA_ADMIN_PASSWORD` | — | **Required (prod).** |
| `SLACK_WEBHOOK_URL` | empty | Alertmanager receiver. Empty = disabled. |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | empty | OpenTelemetry → Tempo. Empty = tracing disabled. |

## Backup encryption (age — ADR-0007)

| Variable | Default | Required | Notes |
|---|---|---|---|
| `BACKUP_AGE_RECIPIENT` | `age1...` | **yes (prod)** | Public key used to encrypt backups. |
| `BACKUP_AGE_IDENTITY` | `/opt/stacksmith/age.key` | **yes (restore)** | Path to the private key file for decryption. Never commit. |

## docubot product

| Variable | Default | Notes |
|---|---|---|
| `DOCUBOT_UPLOAD_ROOT` | `/data/uploads` | Named volume `stacksmith_uploads`, mounted into the API colors and the worker (ADR-0039). |
| `DOCUBOT_MAX_UPLOAD_BYTES` | `52428800` (50 MB) | App-level upload ceiling (413 above it). Keep equal to nginx `client_max_body_size`. |
| `DOCUBOT_RETRIEVAL_MIN_SCORE` | `0.20` | Cosine-similarity floor for citing a chunk. Tuned for all-MiniLM-L6-v2; use about `0.05` with the `stub` embedder. |
| `DOCUBOT_INGEST_STALE_SECONDS` | `900` | An `ingesting` document older than this is presumed abandoned (dead worker) and may be re-ingested or reindexed. |
| `DOCUBOT_LLM_TIMEOUT` | `45` | Seconds per provider request. Must stay below `GUNICORN_TIMEOUT`, or gunicorn kills the worker mid-request. |
| `DOCUBOT_RATELIMIT_RATE` | `60/m` | Per-owner limit on `/api/chat/` (ADR-0038). `0/m` disables. |
| `DOCUBOT_EMBED_PROVIDER` | `local` | `local` (sentence-transformers, no egress) · `openai` (1536-dim, needs migration) · `stub` (tests only). |
| `DOCUBOT_LLM_PROVIDER` | `openai` | `openai` · `anthropic` · `ollama` (local, no egress) · `stub` (tests). |
| `DOCUBOT_LLM_MODEL` | provider default | Override the model for the chosen provider. |
| `DOCUBOT_LLM_TEMPERATURE` | `0.2` | |
| `DOCUBOT_LLM_MAX_TOKENS` | `800` | |
| `DOCUBOT_OLLAMA_URL` | `http://ollama:11434` | Only used when `DOCUBOT_LLM_PROVIDER=ollama`. |
| `OPENAI_API_KEY` | — | Required when provider is `openai`. |
| `ANTHROPIC_API_KEY` | — | Required when provider is `anthropic`. |
| `DOCUBOT_CORS_ORIGINS` | `http://localhost:5173` | Comma-separated. The `/app/` UI is same-origin in prod. Also the allow-list for cross-site writes to `/api/` (ADR-0040): a UI served from another origin must be listed here. |

## Container image

| Variable | Default | Notes |
|---|---|---|
| `APP_IMAGE` | `stacksmith/app:latest` | Override to pull the signed GHCR image: `ghcr.io/abolfazlrwm/stacksmith/app:latest`. |

---

## Validation

`make doctor` runs `scripts/check-env.sh`, which fails fast on:

- a missing or placeholder `DJANGO_SECRET_KEY`
- a missing or placeholder `POSTGRES_PASSWORD` / `GRAFANA_ADMIN_PASSWORD`
- an `age1...` placeholder `BACKUP_AGE_RECIPIENT`

Run it before every `make up`. CI drill workflows set the secrets via
`sed` on `.env` before bringing the stack up, so the same fail-closed
guard is exercised on every push.

## Changing config at runtime

Most variables require a restart (`docker compose -f
docker-compose.prod.yml up -d app-blue`). Secret rotation (the
`DJANGO_SECRET_KEY` and `POSTGRES_PASSWORD` pair) has a zero-downtime
drill — see `docs/runbooks/` and ADR-0013.
