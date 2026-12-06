# ADR-0039: a shared, writable upload volume for the API and the worker

- **Status:** accepted
- **Date:** 2026-12-06
- **Supersedes:** none (completes ADR-0036's upload flow)

## Context

The upload flow (ADR-0036) is split across two processes:

1. The API (`app-blue` / `app-green`) validates the upload, writes the
   raw bytes to `DOCUBOT_UPLOAD_ROOT/<owner>/<sha256>` and creates a
   `Document` row in `pending`.
2. The Celery `worker` reads those bytes back, extracts text, chunks,
   embeds, and marks the document `ready`.

`DOCUBOT_UPLOAD_ROOT` defaults to `/data/uploads`, and both
`.env.example` and `settings.py` said the directory was "mounted into
both the API and the worker containers". It was not:

- `docker-compose.prod.yml` declared no volume for it, so each
  container had its own private filesystem.
- The image runs as the non-root `appuser` and never created `/data`,
  so `os.makedirs("/data/uploads/<owner>")` raised `PermissionError`
  and **every upload returned HTTP 500**.

CI did not catch it: the `k6-chat` job seeded its corpus with
`scripts/demo.py ... || true`, so the seed failure was swallowed and the
"RAG load test" ran against an empty corpus (observed on run
47568884842: `500 Internal Server Error for url .../api/documents/`).

## Decision

- Create `/data/uploads` in the image, owned by `appuser`. Docker seeds
  an empty named volume from the image directory (ownership included),
  so the non-root process can write to it.
- Declare a named volume `uploads` (`stacksmith_uploads`) and mount it
  at `/data/uploads` in both app colors and the worker.
- Run the worker and beat from the same `${APP_IMAGE}` as the API, and
  have `scripts/deploy.sh` recreate them after the canary passes, so the
  ingest code never lags the API that enqueues it.
- Remove `|| true` from the CI seed step: the load test now fails if the
  product's core workflow (upload → ingest → chat) is broken.
- The API maps storage failures to `503` with a clear message instead
  of an unhandled 500.

## Rationale

- **Named volume over a bind mount.** A bind mount needs a host path
  with the right UID; a named volume is created and owned correctly by
  Docker on any host, and is what `pgdata` already uses.
- **Object storage rejected for now.** S3/MinIO would remove the
  shared-filesystem requirement but adds a service and credentials for a
  single-VPS kit (ADR-0001). The storage layer is already isolated in
  `documents/storage.py`, so the swap stays cheap later.

## Consequences

- Backups: `scripts/backup-db.sh` covers Postgres only. Extracted text
  and chunks are in Postgres, so a restored database answers questions
  without the volume; `POST /api/documents/<id>/reindex/` re-chunks from
  the stored text when the raw bytes are gone. Byte-exact originals need
  the `stacksmith_uploads` volume to be backed up separately.
- Deleting a document removes its file from the volume.
