# StackSmith × docubot

<div align="center">

<img src="docs/social-preview.png" alt="docubot — self-hosted document chat" width="100%">

**Self-hosted document chat with RAG over pgvector.** One VPS · no Kubernetes · no cloud lock-in.

[![lint](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/lint.yml/badge.svg)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/lint.yml)
[![unit](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/unit.yml/badge.svg)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/unit.yml)
[![smoke](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/smoke.yml/badge.svg)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/smoke.yml)
[![restore drill](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/restore-drill.yml/badge.svg)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/restore-drill.yml)
[![disaster recovery](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/disaster-recovery-drill.yml/badge.svg)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/disaster-recovery-drill.yml)
[![latency SLI](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/latency-sli-drill.yml/badge.svg)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/latency-sli-drill.yml)
[![cosign at deploy](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/cosign-at-deploy.yml/badge.svg)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/cosign-at-deploy.yml)
[![security](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/codeql.yml/badge.svg)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/codeql.yml)
[![container scan](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/container-scan.yml/badge.svg)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/container-scan.yml)
[![Pages demo](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/deploy-demo-pages.yml/badge.svg)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/deploy-demo-pages.yml)
[![Vercel demo](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/vercel-deploy.yml/badge.svg)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/vercel-deploy.yml)

[![Release](https://img.shields.io/github/v/release/Abolfazlrwm/stacksmith?sort=semver)](https://github.com/Abolfazlrwm/stacksmith/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Conventional Commits](https://img.shields.io/badge/commits-conventional-fe5d0f)](https://github.com/Abolfazlrwm/stacksmith/blob/main/docs/adr/0032-enforce-conventional-commits.md)
[![tests](https://img.shields.io/badge/tests-249%20passing-34D399)](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/unit.yml)
[![ADRs](https://img.shields.io/badge/ADRs-34-38BDF8)](docs/adr/INDEX.md)

**🌐 Live demo → <https://stacksmith-demo.vercel.app>** ·
mirror: <https://abolfazlrwm.github.io/stacksmith/> ·
**📦 Latest release → [Releases](https://github.com/Abolfazlrwm/stacksmith/releases/latest)**

</div>

---

> **docubot** is a self-hosted document-chat platform: upload PDFs,
> Markdown, and plain-text documents, then ask questions of them in a
> chat interface. Answers are grounded in your own documents via
> retrieval-augmented generation (RAG) over a `pgvector` index. The
> corpus stays on your VPS; if you configure a remote LLM, retrieved
> excerpts are sent to that provider. Local inference keeps them on-host.
>
> **StackSmith** is the production deployment kit for docubot: a single
> VPS, no Kubernetes, no cloud lock-in — everything runs on one machine
> you can ssh into. It packages the app with nginx, Postgres, Redis, a
> full observability stack (Prometheus, Loki, Tempo, Alertmanager,
> Grafana), encrypted off-host backups, blue-green deploys, signed
> images, and the runbooks + SLOs that make it operable.

**Choosing a project:** [DocuBot](https://github.com/Abolfazlrwm/docubot) is the standalone RAG backend.
StackSmith includes its own app under `app/` and the single-server deployment stack.
To see how a restore is verified, start with the [recovery runbook](docs/runbooks/backup-and-restore.md)
and the [restore drill runs](https://github.com/Abolfazlrwm/stacksmith/actions/workflows/restore-drill.yml).

## Contents

- [Overview](#overview)
- [Screenshots](#screenshots)
- [Product features](#product-features-docubot)
- [How it compares](#how-it-compares)
- [Quick start](#quick-start)
- [Architecture](#architecture)
- [What works today (proven in CI)](#what-works-today-proven-in-ci)
- [Architecture decisions (34 ADRs)](#architecture-decisions-34-adrs)
- [Stability & maturity](#stability)
- [Runbooks](#runbooks)
- [Star history](#star-history)
- [Contributors](#contributors)
- [Governance](#governance)
- [License](#license)

## Overview

## Screenshots

All screenshots are from the **[live showcase](https://stacksmith-demo.vercel.app)** — no mockups.

<p align="center">
<img src="docs/screenshots/hero.jpg" alt="Hero — interactive showcase" width="100%"><br>
<em>The showcase opens with a live chat over the real sample corpus.<br>
Ask a question, get an answer with citations and similarity scores.</em>
</p>

<p align="center">
<img src="docs/screenshots/chat-and-code.jpg" alt="Chat UI beside the code that powers it" width="100%"><br>
<em>Left: the product UI. Right: the actual <code>ChatView.post()</code><br>
code that produced the answer. Compare feature and implementation side by side.</em>
</p>

<p align="center">
<img src="docs/screenshots/architecture.jpg" alt="12-container architecture" width="100%"><br>
<em>Twelve containers on one VPS, four layers:<br>edge → app → data → observability.</em>
</p>

<p align="center">
<img src="docs/screenshots/security.jpg" alt="Upload validation + security checklist" width="100%"><br>
<em>Click an evil file (<code>payload.exe</code>, <code>evil.pdf</code>,<br>
<code>binary.txt</code>) and see the exact layer that rejects it.<br>
Right: a 16-item security checklist, each mapped to its enforcing file.</em>
</p>

## How it compares

docubot is for operators who want the convenience of a hosted
document-chat product without handing their corpus to a third party.
The trade-offs against the obvious alternatives:

| | **docubot** | Hosted SaaS (e.g. ChatGPT Plus, custom GPTs) | PrivateGPT | Dify |
|---|---|---|---|---|
| Self-hosted, no cloud lock-in | ✅ one VPS | ❌ | ✅ | ✅ |
| Original files stay on your host | ✅ | ❌ | ✅ | ⚠️ depends on config |
| Multi-user isolation | ✅ owner-scoped queries | n/a | ❌ single-user | ✅ |
| Production ops included | ✅ backups, blue-green, SLOs, runbooks | ✅ (their problem) | ❌ | ⚠️ partial |
| Observability stack | ✅ Prometheus + Loki + Tempo + Grafana | hidden | ❌ | ⚠️ |
| Signed deploys (cosign) | ✅ | hidden | ❌ | ❌ |
| Restore drill in CI | ✅ every push | n/a | ❌ | ❌ |
| Vector store | pgvector (Postgres-native) | hidden | ChromaDB | multiple |
| Deployment unit | docker-compose, one machine | SaaS | local/docker | k8s or docker |

docubot does not try to be the most feature-rich RAG framework — it is
the most *operable* one. Every claim above is backed by a CI workflow
that proves it on every push.

## Product features (docubot)

- **Document chat** — ask questions of your uploaded documents; answers
  cite the source passages.
- **RAG over pgvector** — semantic search of your corpus using
  Postgres-native vector storage; no separate vector DB to run.
- **Multi-format ingestion** — PDF, Markdown, plain text.
- **Self-hosted** — original files and the database stay on your machine.
  Retrieved excerpts are sent to the LLM endpoint you configure; use a local
  provider when document content must never leave the host.
- **Multi-user** — per-user document collections and chat history,
  enforced by one tenant resolver; another user's ids are always a 404.
- **Multi-turn conversations** — follow-up questions keep context; history
  is browsable, deep-linkable (`/app/#c=<id>`) and deletable.
- **Document lifecycle** — upload several files at once, watch ingestion,
  see why a file failed, reindex or delete it.
- **Honest data boundary** — the UI tells users when a remote LLM or
  embedding provider will receive their excerpts, and loads nothing from
  third-party hosts.
- **Open source** — MIT licensed, no proprietary runtime.

<p align="center">
<img src="docs/screenshots/app-chat.png" width="100%"
  alt="docubot chat UI: document library, conversation history, cited answer"><br>
<em>The self-hosted chat UI at <code>/app/</code><br>
(captured from a local run with the deterministic stub providers).</em>
</p>

### API at a glance

| Endpoint | Purpose |
|---|---|
| `POST /api/documents/` · `GET /api/documents/[?status=]` | Upload (multipart) · list your documents |
| `GET` / `DELETE /api/documents/<id>/` | Inspect · delete (chunks and stored file too) |
| `POST /api/documents/<id>/reindex/` | Retry a failed or stuck document, rebuild chunks |
| `POST /api/chat/` | Ask; pass `conversation_id` for a follow-up |
| `GET /api/conversations/` · `GET` / `DELETE /api/conversations/<id>/` | Conversation history |
| `GET /api/me/` | Effective identity and data-boundary flags |

Full contract: [`docs/api/product-openapi.json`](docs/api/product-openapi.json)
(kept in sync with the code by `app/tests/test_openapi_contract.py`).

## Operational features (StackSmith)

- **Zero-downtime deploy** — blue/green via docker-compose, with
  canary probes and auto-rollback (proven in CI).
- **Encrypted backups** — `pg_dump` → age encryption → off-host copy,
  with restore + integrity drills.
- **Disaster recovery** — total VPS loss → encrypted restore → verify
  data and app (proven in CI).
- **Full observability** — metrics (Prometheus), logs (Loki), traces
  (Tempo), alerts (Alertmanager, six dashboards).
- **SLOs** — 99.5% availability over 30d, P99 latency < 500ms, 5xx
  ratio < 2% (ADR-0033, ADR-0035).
- **Security** — CodeQL, Trivy, dependency review, SBOM, cosign image
  signing + verify gate.
- **App hardening** — `ALLOWED_HOSTS` fails closed, `SECURE_*` headers
  set at the app (not just the proxy), upload path validates extension,
  magic bytes, UTF-8, and rejects path-traversal names (ADR-0037);
  `/api/chat/` rate-limited at 60/min per owner to cap LLM cost
  cascades (ADR-0038); one tenant resolver and cross-site write
  rejection on `/api/` (ADR-0040); 249 tests, run on SQLite and again on
  real pgvector in CI, guard the app's security edges.
- **Infrastructure as code** — Terraform for Hetzner + DigitalOcean.

## Stability

v1.0.0 declared the operational surface stable (ADR-0031); v1.1.x
adds the SLO/SLI layer:

| Surface | Commitment |
|---|---|
| Scripts (`deploy.sh`, `backup-db.sh`, etc.) | CLI is stable; no breaking changes in v1.x |
| Compose (`docker-compose.prod.yml`) | Service names and volumes are stable |
| CI workflows (28) | No workflow removed without a replacement |
| ADRs (34) | No ADR reversed without a superseding ADR |

## Maturity model

| Capability | Status | Proof |
|---|---|---|
| Zero-downtime deploy | ✅ shipped | deploy + rollback drill, canary failure drill |
| Encrypted backups | ✅ shipped | encryption drill, restore drill |
| Disaster recovery | ✅ shipped | total VPS loss drill (destroy → restore → verify) |
| Observability | ✅ shipped | metrics, logs, traces, alerts (5 CI drills) |
| SLO / error budget | ✅ shipped | 99.5% availability, latency + 5xx alerts (ADR-0033, ADR-0035) |
| Security scanning | ✅ shipped | CodeQL, Trivy, dependency review, SBOM |
| Supply chain | ✅ shipped | multi-arch GHCR, cosign sign + verify, build provenance |
| TLS automation | ✅ shipped | certbot renewal loop |
| Secret rotation | ✅ shipped | rotation drill (key + password, zero downtime) |
| Load testing | ✅ shipped | k6 on `/health/live/` (50 VUs, p95 < 500ms) and on `/api/chat/` (10 VUs, p95 < 2.5s, end-to-end RAG) |
| Chaos engineering | ✅ shipped | kill worker + stop nginx → verify recovery |
| Infrastructure as code | ✅ shipped | Terraform (Hetzner + DigitalOcean) |
| Maintenance mode | ✅ shipped | nginx 503 + health probes stay 200 |
| Capacity planning | ✅ shipped | disk exhaustion prediction dashboard |
| Audit trail | ✅ shipped | JSON-lines log for deploy/rollback/restore/backup |
| Document chat (the product) | ✅ shipped | upload → RAG over pgvector → chat with citations; `make demo` proves it end-to-end |
| cosign verify at deploy time | ✅ shipped | `scripts/test_deploy_verify.sh` proves all three branches of the deploy-time gate |
| Multi-host HA | 📋 evaluated | ADR-0015 (not shipped; reopens when traffic requires) |

## Quick start

**No setup required to see the product** — the live showcase is at
<https://stacksmith-demo.vercel.app> (mirror:
<https://abolfazlrwm.github.io/stacksmith/>). Both serve the same
self-contained demo; neither calls a backend. To run the full stack
locally:

```bash
git clone https://github.com/Abolfazlrwm/stacksmith.git
cd stacksmith
cp .env.example .env          # fill in the required values
make doctor                   # verify the host is ready
make up                       # bring the stack up
bash scripts/stacksmith-health.sh  # one-command health check
make demo                     # ingest the sample corpus + ask a question
make backup                   # take a database backup
```

Once the stack is up, open:

- <http://localhost:8080/> — service root (version, JSON)
- <http://localhost:8080/app/> — the chat UI (upload → ask → cite)
- <http://localhost:8080/demo/> — the interactive product + code showcase

For the full walkthrough (TLS, dashboards, blue-green, backup/restore),
see [docs/getting-started.md](docs/getting-started.md).

## What works today (proven in CI)

- **Lint** — yamllint, shellcheck, docker compose config
- **Smoke** — stub + prod stack, health probes through nginx
- **Deploy drill** — blue → green → blue with canary probes
- **Canary failure → auto-rollback** — break green, verify rollback
- **Restore drill** — backup → wipe → restore → verify row counts + metric
- **Encryption drill** — encrypt → restore from .age → verify
- **Integrity drill** — row count diff against throwaway database
- **Rotation drill** — rotate key + password, verify still serving
- **Logs drill** — Loki ingest → query
- **Alerts drill** — Alertmanager → webhook delivery
- **Tracing drill** — Tempo ingest → query
- **Chaos drill** — kill worker + stop nginx → verify recovery
- **DR drill** — total VPS loss → encrypted restore → verify data + app
- **Latency SLI drill** — nginx JSON access log → promtail → prometheus
  → recording rules → SLO alerts loaded
- **SLO metrics drill** — nginx-exporter up, availability SLI, alert
  rules loaded
- **Load test** — k6 on `/health/live/` (50 VUs, p95 < 500ms)
- **Chat load test** — k6 on `POST /api/chat/` end-to-end (10 VUs, p95 < 2.5s, RAG + citations)
- **cosign at deploy** — unit test for all three branches of the deploy-time verify gate
- **CodeQL** — semantic code analysis
- **Trivy** — container CVE scan
- **SBOM** — syft + grype
- **Registry build** — multi-arch (amd64 + arm64) GHCR push
- **cosign sign + verify** — keyless signing, SBOM attestation

## Known limitations

See [docs/known-limitations.md](docs/known-limitations.md).

## Documentation

| Doc | What it covers |
|---|---|
| [docs/getting-started.md](docs/getting-started.md) | clone → `make up` → dashboards → deploy → backup |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | every env var, defaults, required flags |
| [docs/architecture.md](docs/architecture.md) | topology, CI pipeline, deploy + backup/DR sequences (Mermaid) |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | contributor workflow: tests, lint, ADRs, UI |
| [docs/FAQ.md](docs/FAQ.md) | honest answers — vs. Paperless/khoj/Danswer, hardware, auth, privacy |
| [docs/known-limitations.md](docs/known-limitations.md) | what is not implemented / not yet run in prod |
| [docs/runbooks/](docs/runbooks/) | operations, deploy, backup-and-restore, failure playbook |
| [docs/adr/](docs/adr/INDEX.md) | Architecture decisions and their status |

## Architecture

See [docs/architecture.md](docs/architecture.md) for four Mermaid
diagrams (topology, CI pipeline, deploy sequence, backup/DR flow).

See [docs/api/health-openapi.json](docs/api/health-openapi.json) for the
OpenAPI 3.0 spec.

## Architecture decisions (34 ADRs)

ADR numbers are non-contiguous — gaps (0021/22, 0024, 0026/27, 0029)
are drafts that were merged into adjacent ADRs before publication and
are intentionally not renumbered. The published records are listed
below; keep this navigation list in sync with the canonical
[ADR index](docs/adr/INDEX.md).

- [ADR-0001: compose as the deployment unit](docs/adr/0001-use-compose-as-the-deployment-unit.md)
- [ADR-0002: blue-green with compose](docs/adr/0002-blue-green-with-compose.md)
- [ADR-0003: dump-based backups over WAL shipping](docs/adr/0003-dump-based-backups-over-wal-shipping.md)
- [ADR-0004: metrics-first, logs-second observability](docs/adr/0004-metrics-first-logs-second-observability.md)
- [ADR-0005: secrets in .env with documented rotation](docs/adr/0005-secrets-in-env-with-documented-rotation.md)
- [ADR-0006: backup freshness as a textfile metric](docs/adr/0006-backup-freshness-as-textfile-metric.md)
- [ADR-0007: off-host encryption with age](docs/adr/0007-off-host-encryption-with-age.md)
- [ADR-0008: canary checks post-switch with auto-rollback](docs/adr/0008-canary-checks-post-switch.md)
- [ADR-0009: Loki as a secondary observability signal](docs/adr/0009-loki-as-secondary-observability.md)
- [ADR-0010: automated TLS with certbot](docs/adr/0010-automated-tls-with-certbot.md)
- [ADR-0011: Alertmanager with severity routing](docs/adr/0011-alertmanager-with-severity-routing.md)
- [ADR-0012: backup integrity verification](docs/adr/0012-backup-integrity-verification.md)
- [ADR-0013: secret rotation with zero downtime](docs/adr/0013-secret-rotation-with-zero-downtime.md)
- [ADR-0014: OpenTelemetry traces to Tempo](docs/adr/0014-opentelemetry-traces-to-tempo.md)
- [ADR-0015: multi-host readiness](docs/adr/0015-multi-host-readiness.md)
- [ADR-0016: automated security scanning](docs/adr/0016-automated-security-scanning.md)
- [ADR-0017: SBOM generation with syft](docs/adr/0017-sbom-generation-with-syft.md)
- [ADR-0018: load testing with k6](docs/adr/0018-load-testing-with-k6.md)
- [ADR-0019: multi-arch registry images](docs/adr/0019-multi-arch-registry-images.md)
- [ADR-0020: cosign, terraform, chaos](docs/adr/0020-cosign-and-terraform-and-chaos.md)
- [ADR-0023: cosign verify and disaster recovery](docs/adr/0023-cosign-verify-and-disaster-recovery.md)
- [ADR-0025: deploy verify automation cost](docs/adr/0025-deploy-verify-automation-cost.md)
- [ADR-0028: multi-provider and architecture](docs/adr/0028-multi-provider-and-architecture.md)
- [ADR-0030: operational excellence](docs/adr/0030-operational-excellence.md)
- [ADR-0031: v1.0.0 stability declaration](docs/adr/0031-v1.0.0-stability-declaration.md)
- [ADR-0032: enforce conventional commits](docs/adr/0032-enforce-conventional-commits.md)
- [ADR-0033: SLO, SLI, and error budget](docs/adr/0033-slo-sli-error-budget.md)
- [ADR-0034: nginx exporter and the OSS latency gap](docs/adr/0034-nginx-exporter-and-oss-latency-gap.md)
- [ADR-0035: latency and 5xx SLI from promtail metrics pipeline](docs/adr/0035-latency-sli-from-promtail-metrics.md)
- [ADR-0036: docubot — real product surface, not a health-check stub](docs/adr/0036-docubot-real-product-surface.md)
- [ADR-0037: app hardening — fail-closed defaults, upload validation](docs/adr/0037-app-hardening-fail-closed-defaults.md)
- [ADR-0038: rate limiting on the LLM-bearing endpoint](docs/adr/0038-rate-limiting-on-chat-endpoint.md)
- [ADR-0039: shared uploads for API and worker](docs/adr/0039-shared-upload-volume.md)
- [ADR-0040: tenant resolution and cross-site writes](docs/adr/0040-tenancy-and-cross-site-writes.md)

## Runbooks

- [Operations](docs/runbooks/operations.md) — daily, weekly, incident paths
- [Deploy](docs/runbooks/deploy.md) — normal and rollback paths
- [Backup and restore](docs/runbooks/backup-and-restore.md)
- [Failure playbook](docs/runbooks/failure-playbook.md) — disk full, OOM,
  cert expiry, pg fail, nginx fail

## Layout

```text
.
├── docker-compose.prod.yml       # the deployment unit
├── docker-compose.monitoring.yml # observability overlay
├── docker-compose.tls.yml        # TLS overlay (certbot)
├── Makefile                      # one entry point for ops
├── scripts/                      # 18 operational scripts
├── app/                          # bundled Django document-chat app
├── nginx/                        # reverse proxy + upstreams + TLS
├── postgres/                     # tuned postgresql.conf
├── monitoring/                   # prometheus, alert + recording rules, blackbox
├── grafana/                      # 6 provisioned dashboards
├── terraform/                    # multi-provider VPS provisioning
├── deploy/systemd/               # backup timer + service units
└── docs/
    ├── adr/                      # 34 ADRs
    ├── runbooks/                 # 4 runbooks
    ├── architecture.md           # 4 Mermaid diagrams
    ├── configuration.md          # env-var reference
    ├── development.md            # contributor workflow
    ├── faq.md                    # honest Q&A
    ├── api/                      # OpenAPI 3.0 spec
    └── known-limitations.md
```

## Star history

<a href="https://star-history.com/#Abolfazlrwm/stacksmith&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=Abolfazlrwm/stacksmith&type=Date&theme=dark">
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=Abolfazlrwm/stacksmith&type=Date">
  </picture>
</a>

## Contributors

<!-- ALL-CONTRIBUTORS-LIST:START - Do not remove or modify this section -->
<!-- prettier-ignore-start -->
<!-- markdownlint-disable -->
<table>
  <tr>
    <td align="center"><a href="https://github.com/Abolfazlrwm"><img src="https://avatars.githubusercontent.com/u/Abolfazlrwm?v=4" width="40px;" alt="Abolfazl Rahimi"/><br /><sub><b>Abolfazl Rahimi</b></sub></a><br /><a title="Architecture">🤔</a> <a title="Code">💻</a> <a title="Documentation">📖</a> <a title="Design">🎨</a> <a title="Infrastructure">🚇</a> <a title="Security">🛡️</a> <a title="Tests">⚠️</a> <a title="Reviewed Pull Requests">👀</a> <a title="Maintenance">🚧</a> <a title="Tooling">🔧</a></td>
  </tr>
</table>
<!-- markdownlint-restore -->
<!-- prettier-ignore-end -->
<!-- ALL-CONTRIBUTORS-LIST:END -->

Contributions of any kind are welcome — code, docs, bug reports,
reviews, ideas. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to
get started, and the [emoji key](https://allcontributors.org/docs/en/emoji-key)
for what each icon means. This table is generated by the
[All Contributors](https://allcontributors.org) bot; add yourself
by commenting `@all-contributors please add <user> for <contribution>`
on any issue or PR.

## Governance

StackSmith is **single-maintainer, open to contributors** — not a
foundation project. The full model (roles, decision process, branch
protection, the path to becoming a maintainer) is in
[GOVERNANCE.md](docs/GOVERNANCE.md); the current maintainer list is
in [MAINTAINERS.md](docs/MAINTAINERS.md). The short version:

- `main` is **always deployable**; no direct pushes, everything is a
  PR with green CI.
- Lazy consensus: propose in a PR, proceed if no objection in 3
  days (patch) or 7 days (feature).
- Architectural decisions are recorded as ADRs
  ([decision index](docs/adr/INDEX.md)) — the log is the institutional
  memory of the project.

## License

[MIT](LICENSE)
