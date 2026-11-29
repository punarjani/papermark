# 08 — Operations runbook

Audience: the institution's administrator and the developer on call. Commands use the
repository layout; secrets are entered in the Render / Cloudflare / Supabase dashboards, never
in chat, tickets or the repository.

## 1. Health

| Check | How | Healthy |
|---|---|---|
| API | `GET https://<api>/api/v1/health` and `/api/v1/health/ready` | `ok`; ready shows database `ok` |
| Deployment smoke | `scripts/verify_deploy.sh <api> <frontend>` | all checks pass |
| Jobs | Admin → Background jobs | nothing `failed`; queue drains |
| AI | Admin → AI settings | reachable, not paused (or AI intentionally off) |
| Google | Admin → Integrations | connections `active` |

## 2. Deploying a change (approval required)

1. PR green in CI (backend-ci, frontend-ci, e2e, repo-guard).
2. Merge after approval. Render (Blueprint) and Cloudflare Pages deploy `main`.
3. Migrations: run the `migrate` workflow for the environment (GitHub Environment secret
   `DATABASE_URL`), **after** taking a backup (§4) for staging/production.
4. Verify §1. Roll back by redeploying the previous Render deploy and Pages build; database
   rollback = restore (§4) — migrations are forward-only in shared environments.

## 3. Configuration changes

Environment variables: docs/07 §5. Rules: secrets only in the platform dashboards; changing
`TOKEN_ENCRYPTION_KEY` makes stored Google tokens unreadable — reconnect each Google account
afterwards (Admin → Integrations). `RATE_LIMIT_PER_MINUTE` must not be `0` outside local tests.
Changing `VITE_*` values requires a new frontend build (the CSP is generated from them).

## 4. Backups and restore

- Production: Supabase Pro daily backups (enable PITR if the institution needs < 24 h RPO).
  Storage objects are not in database backups: enable bucket backup/replication or periodic
  export of `answer-scripts` and `evaluated-scripts`.
- Manual logical backup (any environment):
  `pg_dump -Fc "$DATABASE_URL" -f papermark-$(date +%F).dump` (store encrypted, access-limited).
- Restore into a **new** database: `pg_restore --no-owner -d <new-db-url> papermark-….dump`,
  then `uv run python -m alembic current` (expect head) and `uv run python -m scripts.check_rls`.

**Drill (2026-11-29, local disposable PostgreSQL, synthetic data):** dump 0.70 MB in < 5 s;
restored into a fresh database; row counts identical for submissions (254), sessions (109),
marks (171), annotations (2042), results (35), audit logs (2070), jobs (45); revision `0010`;
`check_rls` passed (24 tables); audit trigger still refuses deletes. A drill against the Supabase
staging project is pending (needs approval and a staging project).

## 5. Retention

`uv run python -m scripts.retention` lists archived exams older than the retention period
(Settings → retention, default 7 years). Purging stored PDFs is destructive and needs
institutional approval: `--purge-files --exam <id> --confirm <exam code>`. Marks, results and
the audit trail are kept.

## 6. Incidents

| Symptom | Likely cause | Action |
|---|---|---|
| "AI suggestions unavailable" | AI server down / circuit paused | Check AI settings; jobs retry with back-off; teachers keep marking manually |
| Evaluated PDF missing | job failed | Background jobs → error → Retry; or Regenerate on the review page |
| Google import fails "reconnect" | token revoked/expired at Google | Integrations → Disconnect → Connect again |
| Teachers see 429 | rate limit (120/min per session) | Normal autosave uses ~30/min; investigate scripts/bots; limits are per instance |
| Teacher sees "Saved elsewhere" | two tabs/devices on one script | Keep one tab; "Discard my unsaved changes and load the latest" |
| Upload rejected | invalid/encrypted/oversize PDF | Reason shown per file; re-export the PDF |
| Suspected data exposure | — | Revoke sessions (Supabase), rotate keys, export audit log for the period, notify per institutional policy |

## 7. Load characteristics (local measurement, 2026-11-29)

In-process API + local PostgreSQL on a developer laptop (no network): 20 teachers saving
concurrently (annotations + marks, 400 requests): p50 455 ms, p95 656 ms, max 1.1 s, ~42 req/s,
no lost or duplicated writes. 40 uploads finalized (validated, moved) in 1.9 s. Render Free
(512 MB, shared CPU, sleeps when idle) is for development/pilot only (docs/05 decision 5);
re-measure on the production plan before institution-wide use
(`LOAD_TEST=1 uv run python -m pytest tests/load -s`).

## 8. Access reviews

Quarterly: Admin → Teachers (deactivate leavers), Integrations (revoke unused), AI settings
(allow-list, approval record), audit export of admin actions.
