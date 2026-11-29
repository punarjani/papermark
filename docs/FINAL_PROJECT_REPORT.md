# PaperMark — Final project report (2026-11-29)

**Status:** all 12 approved phases (0–11) are implemented and tested locally. Only Phase 0 is
merged and deployed. Nothing from Phases 1–11 is merged, deployed or live-verified; CI results
for the pushed branches have not been observed from this machine.

| Phase | Status | Branch |
|---|---|---|
| 0 | deployed, verified | `main` |
| 1–4 | implemented, tested locally, PRs open | `feature/phase-1-auth` … `feature/phase-4-bundles` |
| 5–11 | implemented, tested locally, branches pushed, **PRs not yet opened** | `feature/phase-5-workspace` … `feature/phase-11-hardening` (each stacked on the previous) |

Evidence: backend 364 tests (+2 opt-in load), frontend 160, Playwright 2 (under the production
CSP), the 15-step end-to-end workflow test, a local backup/restore drill, pip-audit and npm
audit clean. Migrations 0006–0010 added. Details: phase reports 5–11, ADRs 0005–0009,
[tracker](PROJECT_COMPLETION_TRACKER.md), [security review](09-security-review.md),
[runbook](08-operations-runbook.md).

Known limits and pending approvals: no real AI model run (no Ollama/institution server); Google
tested only against a mock; admin MFA, Supabase Data API `public` exposure, paid plans, backups
and a penetration test are open before production; merges, deployments, migrations on shared
environments, the first admin account and any real Google/AI/student data need your approval.

Run locally: see README (backend `uv run python -m uvicorn app.main:app`, frontend
`npm run dev`; tests as listed there).
