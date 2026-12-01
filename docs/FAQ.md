# Frequently asked questions

Honest answers to the questions that come up most often. If something
here is wrong, open an issue — these track the real state of the
project, not marketing.

## What is StackSmith, exactly?

Two things in one repo:

1. **docubot** — a self-hosted document-chat application. Upload PDFs,
   Markdown, and text; ask questions; get answers with citations
   grounded in your own documents via RAG over a `pgvector` index.
2. **StackSmith** — the production deployment *kit* around docubot:
   nginx, Postgres, Redis, Celery, a full observability stack
   (Prometheus / Loki / Tempo / Grafana / Alertmanager), encrypted
   off-host backups, blue-green deploys, signed images, and the
   runbooks + SLOs that make it operable on a single VPS.

The repo is the kit. You run `make up` and you have a production-shaped
docubot, not a toy.

## How is this different from Paperless-ngx / khoj / Danswer?

Different center of gravity:

- **Paperless-ngx** is document *management* — scanning, OCR, tagging,
  filing. It is not a chat product.
- **khoj** is a personal assistant across your notes and tools, with
  search and chat. Broader scope, lighter on the ops kit.
- **Danswer** is a workplace knowledge assistant with connectors to
  many sources. Multi-tenant, connector-heavy.
- **StackSmith** is document *chat* packaged as an ops-complete
  deployment kit. The monitoring, backup/restore drills, blue-green
  deploys, and SLOs are first-class, not DIY. It is built for one
  operator who wants to run it on one VPS they control.

## Why docker-compose and not Kubernetes?

Deliberate, recorded in [ADR-0001](adr/0001-use-compose-as-the-deployment-unit.md)
and [ADR-0015](adr/0015-multi-host-readiness.md). For a single-owner
deployment the operational cost of Kubernetes outweighs the benefits.
Compose + blue-green + canary probes gets the same availability story
with one file you can read end-to-end. Multi-host HA is evaluated but
not shipped — see [known-limitations.md](known-limitations.md).

## What hardware do I need?

Built and drilled for a single VPS. The smoke and disaster-recovery
drills run the full production stack in CI on 2-vCPU runners. In
practice Postgres + pgvector + the local embedding model
(`all-MiniLM-L6-v2`) are the heaviest parts; 4 GB RAM is a reasonable
starting point, 8 GB is comfortable. CPU: 2 vCPU minimum. Disk depends
on your corpus — the embedding index is modest (one 384-dim vector per
~512-token chunk).

## Do my documents leave my machine?

With the default `DOCUBOT_EMBED_PROVIDER=local`, no — embeddings run
on the VPS via `sentence-transformers`. With
`DOCUBOT_LLM_PROVIDER=ollama`, the LLM also runs locally and nothing
egresses. With `DOCUBOT_LLM_PROVIDER=openai` or `anthropic`, the
question + retrieved passages are sent to that provider's API; the
documents themselves are not re-sent, only the chunks the retriever
selects. Choose the provider that matches your threat model.

## Is there authentication?

The shipped default trusts the reverse proxy: nginx sets
`X-Docubot-Owner` from `$remote_user`, and the app derives the tenant
from that header. With basic auth disabled (the default), every visitor
is the `anonymous` tenant and shares one corpus. To give visitors real
identities, enable `auth_basic` in nginx (see the commented block in
`nginx/default.conf`) and the authenticated username becomes the
tenant. A per-owner rate limiter (60/min on `/api/chat/`, ADR-0038)
caps cost abuse either way. This is documented honestly in
[SECURITY.md](../SECURITY.md).

## Can I use a different LLM?

Yes. `DOCUBOT_LLM_PROVIDER` selects `openai`, `anthropic`, `ollama`, or
`stub`. `DOCUBOT_LLM_MODEL` overrides the default model for the chosen
provider. The provider is a thin adapter (`app/chat/llm.py`); adding a
new one is a small, self-contained change. See
[ADR-0028](adr/0028-multi-provider-and-architecture.md).

## How are backups handled?

Dump-based, encrypted off-host with `age`, verified by a restore drill
in CI on every push (ADR-0003, ADR-0007). The drill does backup → wipe
→ restore → verify row counts, so "backup works" is a tested claim, not
a hope. Disaster recovery (total VPS loss → encrypted restore → verify
data + app) has its own drill. Keys rotate with zero downtime
(ADR-0013).

## What is proven in CI vs. only tested locally?

Everything in the README's "What works today" section has a workflow
that proves it. The 127-test pytest suite is unit-only (DB-free); the
DB-backed behavior is proven by the compose drills (smoke, restore,
encryption, integrity, rotation, chaos, disaster-recovery, latency SLI,
load). If a claim is in the README, a CI job backs it — that is a
project rule (see the PR template checklist).

## Is this production-ready?

It is production-shaped and operationally drilled, run by a single
maintainer. The honest status — what is implemented, what is tested but
not yet run in production, and what is not implemented — is in
[known-limitations.md](known-limitations.md). Read it before trusting it
with real data.

## How do I contribute?

See [CONTRIBUTING.md](../CONTRIBUTING.md). Conventional commits,
squash-merge, an ADR for any decision that future-you will want to
understand. The issue templates cover bugs, features, and security
advisories.
