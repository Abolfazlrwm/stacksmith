# Development guide

How to work on the StackSmith codebase as a contributor. For the local
*stack* walkthrough (clone → `make up` → dashboards), see
[getting-started.md](getting-started.md). This guide covers the
developer workflow: tests, lint, ADRs, and the app code under `app/`.

## Layout

```text
app/                     # the docubot Django project
  config/                # settings, urls, tenancy, origin + ratelimit middleware
  chat/                  # chat API + LLM adapters
  documents/             # upload, ingestion, storage, tasks
  rag/                   # retrieval over pgvector
  health/                # /health/live + /health/ready
  templates/             # chat.html (product UI), demo.html (showcase)
  tests/                 # pytest suite (255 tests; SQLite locally, pgvector in CI)
docs/                    # architecture, runbooks, ADRs, this file
scripts/                 # dev_preview, check-env, rotate-secrets, stacksmith-health
tests/load/              # k6 load scripts
.github/workflows/       # 36 CI workflows
```

## Ten-second preview (no Docker)

```bash
python -m venv .venv && . .venv/bin/activate
grep -vE '^(torch|sentence-transformers)==|^--extra-index-url' app/requirements.txt \
  | pip install -r /dev/stdin pytest==8.3.3 pytest-django==4.9.0
python scripts/dev_preview.py          # http://127.0.0.1:8765/app/
python scripts/dev_preview.py --check  # end-to-end product check, exits non-zero on failure
```

The real app on a SQLite file with the deterministic `stub` LLM and
lexical `stub` embeddings, Celery tasks run inline and the demo corpus
preloaded. Only vector search differs (an exact cosine search in Python,
since SQLite has no pgvector). Use it for UI and API work; use `make up`
for anything that touches Postgres, Redis, nginx or the worker.

## Prerequisites

| Tool | Version | Why |
|---|---|---|
| Python | 3.12 | matches the container + CI |
| Docker | 24.0 | compose v2.20+ |
| `make` | any | wraps common ops |
| `git` | 2.30 | `.githooks/` |

No Node, no Go, no Terraform for app work.

## First-time setup

```bash
git clone https://github.com/Abolfazlrwm/stacksmith.git
cd stacksmith
cp .env.example .env
git config core.hooksPath .githooks   # commitlint + pre-push
make doctor                           # verify host + env
```

Install the Python deps into a venv (CI installs the same set minus the
heavy ML wheels):

```bash
python -m venv .venv && source .venv/bin/activate
grep -vE '^(torch|sentence-transformers)==' app/requirements.txt > /tmp/reqs.txt
pip install -r /tmp/reqs.txt pytest==8.3.3 ruff==0.8.0
```

## Running the unit suite

The unit suite is **DB-free** by design (`app/tests/conftest.py`):
every test stubs the embed + LLM providers and proves the pure-logic
layers (extraction, chunking, serializers, citation, health, ratelimit,
storage projections). It runs anywhere Python runs — no postgres,
pgvector, or torch wheels required.

```bash
cd app && python -m pytest tests/ -q
```

127 tests, ~1.2 s. DB-backed behavior (upload → ingest → retrieve →
chat end-to-end) is proven by the smoke stack and the drill workflows,
not by pytest — that split is deliberate (ADR-0036).

## Lint and format

```bash
ruff check app/            # lint (enforced in CI: ruff.yml)
ruff format --check app/   # format (pre-commit; not yet CI-enforced)
```

Pre-commit (`pip install pre-commit && pre-commit install`) also runs
markdownlint, yamllint, shellcheck, and commitlint. CI backstops the
lint half so a contributor who skips pre-commit cannot land unlinted
Python.

## Adding an Architecture Decision Record

Decisions live in `docs/adr/`. To add one:

1. Copy `docs/adr/0001-use-compose-as-the-deployment-unit.md` as a
   template.
2. Number it `00NN` — the next free number (see `docs/adr/INDEX.md`).
   Gaps in numbering are intentional (superseded proposals are removed,
   not renumbered).
3. Fill Context / Decision / Rationale / Consequences.
4. Add a row to `docs/adr/INDEX.md` with status `Accepted`.
5. Update the ADR count in `README.md` and the badge.

## Working on the product UI

- `app/templates/chat.html` — the real product UI at `/app/` (upload →
  ask → cite). Responsive under 720px; focus-visible for keyboard users;
  `aria-live` on the conversation thread.
- `app/templates/demo.html` — the static showcase deployed to Vercel +
  GitHub Pages. Self-contained (no backend). OG/Twitter meta is in the
  `<head>` so sharing the Vercel URL yields a real card.

Both share one palette/typography block. The tokens are defined inline
in each file's `:root` today; if you change a token, change it in both.

## Conventional commits

Enforced by `.githooks/commit-msg` and the `commitlint.yml` workflow:

```text
feat(chat): add streaming responses
fix(documents): reject empty filenames
docs(adr): add ADR-0039 on streaming
chore(deps): bump psycopg to 3.3.10
```

Squash-merge only; the PR title becomes the commit message.

## Release flow

Releases are cut from `main` after CI is green. See
[CONTRIBUTING.md](../CONTRIBUTING.md) §Releases and the
`release-drafter.yml` + `release-notes.yml` workflows. Tags follow
`vMAJOR.MINOR.PATCH` (SemVer); `VERSION` and `CHANGELOG.md` are bumped
in the same PR.
