# Phase 11 Report — Hardening and production readiness

Date: 2026-11-29 · Branch: `feature/phase-11-hardening` (stacked on Phase 10) · Status:
**implemented and tested locally; not merged, not deployed**

Scope: docs/05 Phase 11.

## Delivered

| Area | Result |
|---|---|
| Settings UI | `GET/PATCH /settings` (allow-listed, validated keys: institution name, support email, retention years; AI keys read-only here, edited on AI settings); Settings page; changes audited |
| Audit log viewer | `GET /audit-logs` (actor, entity, exam, action prefix, date range; keyset pages), `GET /audit-logs/export` (CSV, formula-safe, audited); Audit log page (values rendered as text) |
| Rate limits | Per session (hashed bearer token) or IP: 120/min API, 30/min signed-URL issuance, 10/min AI requests, 10/min OAuth; 429 with `Retry-After`, CORS headers and request ID; `/health` exempt |
| CSP (S-0-1) | Content-Security-Policy generated at build from the deployment's API and Supabase origins into `_headers`, also served by `vite preview`; the Playwright suite runs under it and fails on any violation |
| Security review | [docs/09](../09-security-review.md): OWASP ASVS L2 chapter review with evidence and open actions |
| Dependency audit | `pip-audit`: no known vulnerabilities; `npm audit`: 0 |
| Backup / restore drill | Local drill (dump → restore → counts, revision, RLS check, audit immutability): passed; recorded in the runbook |
| Retention | `scripts/retention.py`: report by default; gated purge of stored PDFs (exam id + exact code, audited) |
| Runbook | [docs/08](../08-operations-runbook.md): health, deploy, configuration, backups, retention, incidents, load characteristics, access reviews |
| End-to-end workflow | `tests/integration/test_full_workflow.py`: the 15-step admin → teacher → admin workflow through the real API and database |
| Playwright | `e2e.yml` CI workflow (Chromium) for the browser suite (drawing; reports) under the CSP |
| Load test | `tests/load` (opt-in): 20 concurrent teachers autosaving; upload burst |
| Deployment docs | docs/07 environment table completed for Phases 7–11; README updated |

## Defects found and fixed

| ID | Defect | Fix |
|---|---|---|
| D-11-1 | `session.open` and `submission.reject` audit rows had no `exam_id`, so they were missing from per-exam audit views (found by the end-to-end test) | exam id recorded |
| D-11-2 | Audit viewer crashed on IP addresses (`IPv4Address` not a string) | coerced to text; covered by tests |

## Test results (local, 2026-11-29)

```
Backend:    364 passed, 2 skipped (opt-in load tests) · ruff, format, mypy --strict clean · uv lock --check OK
Frontend:   160 passed · tsc -b, oxlint clean · build OK · bundle secret scan clean · npm audit 0
Playwright: 2 passed under the production CSP, zero violations (Edge)
Load:       autosave 20 teachers × 10 rounds × 2 requests: p50 455 ms, p95 656 ms, 0 errors,
            no lost or duplicated writes; 40 uploads validated in 1.9 s (local, in-process)
Drill:      backup/restore — counts identical, revision 0010, check_rls OK, audit immutable
```

## Not done / needs approval

- Enforcing admin MFA (`aal2`) — Supabase TOTP must be enabled first (S-11-1).
- Backup drill against a Supabase staging project; production backups/PITR (paid plan).
- Independent penetration test (S-11-3).
- CI for the new `e2e.yml` and all branches: not yet observed (no access to GitHub checks from
  this machine; see the final report).
