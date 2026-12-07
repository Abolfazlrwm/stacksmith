# Known limitations

What works today is proven in CI. What does not is listed here, honestly.

## Not implemented

- **Single host.** Everything runs on one VPS. There is no HA, no
  multi-host failover, no horizontal scaling. ADR-0001 documents this as
  a deliberate choice; ADR-0015 documents what multi-host would require.
- **No automated secret rotation schedule.** `scripts/rotate-secrets.sh`
  exists and is tested in CI (ADR-0013), but scheduling it (e.g.
  quarterly via cron) is a manual operator decision.
- **Terraform is provider-specific.** The module ships for Hetzner Cloud
  only. Swapping to DigitalOcean or AWS requires changing the provider
  block (ADR-0021).

- **The upload volume is not in the backup.** `scripts/backup-db.sh`
  dumps Postgres only. Extracted text and chunks live in Postgres, so a
  restored database still answers questions and `reindex` re-chunks from
  the stored text; byte-exact originals need the `stacksmith_uploads`
  volume backed up separately (ADR-0039).
- **No built-in login.** Identity comes from the reverse proxy
  (`X-Docubot-Owner`). Without nginx auth every visitor shares the
  `anonymous` tenant (ADR-0040).
- **Changing the embedding model needs a migration.** The `embedding`
  column is 384-dimensional; a provider with another size is rejected at
  ingest with a clear error rather than migrated automatically.

## Tested but not in production

- The backup and restore scripts are tested in CI against a fresh
  database. They have not been run against a large production database.
  The restore time for a multi-GB dump is unknown.
- The blue-green deploy is tested in CI with a health probe. It has not
  been tested under real traffic with long-lived connections (websockets,
  streaming uploads). The `GRACE_PERIOD` may need tuning.
- The disaster recovery drill destroys and rebuilds the stack on a CI
  runner. A real VPS loss may differ (DNS propagation, SSH access, cloud
  provider quirks).

## Recently closed

- **Uploads failed in the production stack** (closed v1.4.0, ADR-0039).
  No shared, writable upload volume existed, so every upload returned 500;
  CI now fails if upload → ingest → cited answer does not work end to end.
- **Cross-tenant retrieval with a blank owner and CSRF on the API**
  (closed v1.4.0, ADR-0040).
- **Retrieval only tested without a database** (closed v1.4.0). The
  `integration` job runs the suite on pgvector with the real migrations.

- **cosign verify at deploy time** (closed v1.2.0, ADR-0025). The
  deploy-time cosign gate in `scripts/deploy.sh` is now proven in CI by a
  dedicated unit test (`scripts/test_deploy_verify.sh`) that asserts all
  three branches: verify passes on a signed image, refuses on a tampered
  image, and skips cleanly on a local image.
- **Business-endpoint load tests** (closed v1.2.0). The k6 load test now
  exercises `POST /api/chat/` end-to-end (retrieve + LLM call) in
  addition to `/health/live/`. See `tests/load/chat-k6.js`.
- **Document chat (the docubot product)** (closed v1.2.0). The app is no
  longer a health-check stub: it ships document upload, RAG over
  pgvector, and a chat API with citations. See ADR-0036.
- **Disaster recovery** (closed 2026-12-02, ADR-0024). Total VPS loss
  simulation: destroy everything, restore from encrypted backup, verify
  data values and app health.
- **cosign verify gate** (closed 2026-12-01, ADR-0023). CI workflow
  verifies image signature and SBOM attestation on every push and daily.
- **Automated TLS** (closed 2026-11-14, ADR-0010). certbot renewal loop.
- **Log aggregation** (closed 2026-11-13, ADR-0009). Loki + promtail.
- **Canary checks** (closed 2026-11-12, ADR-0008). Post-switch probes
  with auto-rollback.
- **Off-host encryption** (closed 2026-11-11, ADR-0007). age encryption.
- **Backup freshness metric** (closed 2026-11-10, ADR-0006). textfile
  metric + BackupStale/BackupFailed alerts.
