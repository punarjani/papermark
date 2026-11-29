# PaperMark — Project Completion Tracker

Last updated: 2026-11-29 · Branch: `feature/phase-11-hardening`

Completion is counted only from **verified** deliverables (tests passing, behaviour
demonstrated). Files that exist but are not verified do not count.

## Overall completion

| Measure | Value |
|---|---|
| Phases verified complete (deployed and demonstrated) | 1 of 12 (Phase 0) |
| Phases implemented and verified locally (awaiting merge/deploy approval) | 11 (Phases 1–11; Phase 8 with deterministic providers, Phase 10 with a mocked Google) |
| Approximate overall completion | **All 12 phases implemented; 1 of 12 deployed.** Remaining work is approval-gated: review/merge of the stacked PRs, deployment, live verification, a real AI model run and a real Google connection (see the final report) |

Phase order is the approved plan in [docs/05-development-plan.md](05-development-plan.md).
The master brief's functional areas are mapped onto these phases; no phase was renamed,
merged or reordered.

## Mapping of the master brief to the approved phases

| Master brief area | Approved phase (docs/05) |
|---|---|
| 1 Authentication and user management | Phase 1 |
| 2 Examination and question paper management | Phase 2 |
| 3 Student submission and PDF management | Phase 3 |
| 4 Teacher assignment and allocation | Phase 4 (plus dashboards) |
| 5 Digital evaluation workspace (viewer, annotation) | Phase 5 |
| 5 Marking panel, 6 Validation and submission, 7 Admin review and approval | Phase 6 |
| 9 Evaluated PDF generation | Phase 7 (job queue + renderer) |
| 8 AI-assisted OCR and evaluation | Phase 8 |
| 9 Results export, 10 Dashboards, reporting and analytics | Phase 9 (dashboards start in Phase 4) |
| 11 Google Classroom and Forms | Phase 10 |
| 12 Security, performance and production readiness | Phase 11 |

## Phase completion matrix

| # | Phase | Expected functionality | Existing | Missing | Depends on | Acceptance criteria | Testing |
|---|---|---|---|---|---|---|---|
| 0 | Foundations | Repo, skeletons, CI, migration 0001, deployment | All, deployed and verified (phase-0 report) | — | — | `/health` deployed, SPA deployed, CI green | 25 backend, 9 frontend tests; `verify_deploy.sh` 30/30 |
| 1 | Auth, roles, teachers, audit base | JWKS JWT verification, `get_current_user`, role guards, `profiles`/`audit_logs`/`app_settings` + RLS (`0002`), bootstrap admin, teacher invite/list/edit/deactivate/CSV import, login/reset/refresh, role routing, shells | Enums, `app` helpers; supabase-js installed (unused) | Everything listed | Supabase Auth (invite-only), service key on backend for Admin API | Admin invites teacher; teacher logs in and sees only the teacher area | Token tampering, expiry, audience, issuer, role escalation, inactive user, RLS, frontend guards |
| 2 | Exams, structure, schemes | Exam CRUD + lifecycle, sections/questions/sub-questions, validated totals, versioned schemes, scheme document upload, editors | Enums only | Everything | Phase 1; storage for scheme docs (Phase 3 buckets) | Admin builds a valid exam structure; totals validated; structure locked after evaluation starts | Totals consistency, lock-after-evaluation, versioning |
| 3 | Submissions and storage | Private buckets + policies (`0004`), signed upload/download, finalize/validate, page geometry, duplicates, bulk upload UI | — | Everything | Phases 1–2; Supabase secret key on backend | Valid PDFs accepted; invalid rejected with reason; originals immutable | Disguised non-PDF, oversize, encrypted, corrupt, zero pages, immutability |
| 4 | Bundles, assignment, dashboards | Bundles, auto-split, assign/reassign/revoke, one-live-assignment, teacher and admin progress | — | Everything | Phase 3 | Teacher sees only own bundles; reassign revokes access | Cross-teacher 404 at API and RLS level |
| 5 | Viewer and annotation workspace | PDF.js virtualized viewer, Fabric tools, normalized coordinates, batch sync, IndexedDB queue, resume | — | Everything | Phase 4 | Annotations persist and realign at any zoom; offline queue syncs | Coordinate round-trip, sync idempotency, 409 conflict, Playwright drawing |
| 6 | Marks, evaluation workflow, review | Marks engine, marks panel, validate/submit/freeze, reopen, results, history, admin correction/approve/withhold/bulk approve | — | Everything | Phase 5 | Submitted valuation frozen; corrections separate with reason; approval explicit | Property-based marks engine, read-only after submit (API + trigger) |
| 7 | Evaluated PDF | Job queue + runner, PyMuPDF renderer, downloads, ZIP export | — | Everything | Phase 6 | Evaluated copy generated; original unchanged | Hash differs, original unchanged, pixel sampling |
| 8 | AI-assisted evaluation | Provider interfaces (Ollama, OpenAI-compatible), OCR pipeline, suggestions UI, settings | `ai` dependency group verified (PaddleOCR import) | Everything | Phases 6–7; local Ollama for dev | Suggestions shown; only teacher actions write marks | Mocked providers, schema rejection, no AI path writes marks, offline agreement set |
| 9 | Reports and analytics | Marks report CSV/XLSX, question analysis, teacher summary, AI agreement, charts | — | Everything | Phases 6–8 | Reports match database | Report correctness tests |
| 10 | Google Classroom and Forms | OAuth PKCE, encrypted tokens, Classroom/Forms import | — | Everything | Phase 3; institutional Google Workspace app | Import works against mocked APIs; real account only with approval | Mocked Google APIs, token encryption, idempotent import |
| 11 | Hardening | Settings UI, audit viewer, ASVS L2 review, rate limits, backup drill, Playwright suite, load test, final docs | Security headers, CORS, secret scan | Everything else | All phases | Security review passed; runbooks complete | Full E2E, load tests |

## Phase status

| Phase | Status | Branch / PR |
|---|---|---|
| 0 | **Complete, deployed, verified** | merged (`93664c9`) |
| 1 | **Implemented and tested locally** (143 backend + 56 frontend tests). Live exit demo pending approval-gated deployment steps (see phase-1 report) | `feature/phase-1-auth` (PR) |
| 2 | **Implemented and tested locally** (197 backend + 71 frontend tests at this branch) | `feature/phase-2-exams` (stacked PR) |
| 3 | **Implemented and tested locally** (233 backend + 79 frontend tests at this branch); real Supabase Storage calls not yet exercised (needs secret key on a deployment) | `feature/phase-3-submissions` (stacked PR) |
| 4 | **Implemented and tested locally** (247 backend + 85 frontend tests at this branch) | `feature/phase-4-bundles` (stacked PR) |
| 5 | **Implemented and tested locally** (287 backend + 133 frontend tests, 1 Playwright drawing test in Edge) | `feature/phase-5-workspace` (stacked on Phase 4; PR to be opened) |
| 6 | **Implemented and tested locally** (300 backend incl. Hypothesis properties + 142 frontend tests) | `feature/phase-6-evaluation` (stacked on Phase 5; PR to be opened) |
| 7 | **Implemented and tested locally** (311 backend + 145 frontend tests; pixel-sampled renderer) | `feature/phase-7-evaluated-pdf` (stacked on Phase 6; PR to be opened) |
| 8 | **Implemented and tested locally with deterministic providers** (345 backend + 150 frontend tests); real-model agreement not measured (no Ollama / institution server) | `feature/phase-8-ai` (stacked on Phase 7; PR to be opened) |
| 9 | **Implemented and tested locally** (351 backend + 152 frontend tests, 2 Playwright) | `feature/phase-9-reports` (stacked on Phase 8; PR to be opened) |
| 10 | **Implemented and tested locally against a mocked Google** (359 backend + 156 frontend tests) | `feature/phase-10-google` (stacked on Phase 9; PR to be opened) |
| 11 | **Implemented and tested locally** (364 backend + 160 frontend tests, 2 Playwright under CSP, load test, restore drill) | `feature/phase-11-hardening` (stacked on Phase 10; PR to be opened) |

## Test results (latest verified)

| Suite | Result | Where |
|---|---|---|
| Backend (Phase 0 baseline) | 25 passed | local disposable PostgreSQL, 2026-11-29 |
| Backend (Phase 1) | 143 passed; ruff, format, mypy --strict clean | local disposable PostgreSQL + Supabase stand-ins, 2026-11-29 |
| Frontend (Phase 1) | 56 passed; tsc, oxlint clean; build ok; bundle secret scan clean; npm audit 0 | local, 2026-11-29 |
| Browser smoke (Phase 1) | Guards, auth pages, 404 render correctly | headless Edge, built bundle, 2026-11-29 |
| CI (PR #1, Phase 1) | backend-ci, frontend-ci, repo-guard, ai-deps green after fixing an ignored `models/` package | GitHub Actions, 2026-11-29 |
| Backend (Phase 2) | 197 passed, no warnings; ruff, format, mypy --strict clean | local, 2026-11-29 |
| Frontend (Phase 2) | 71 passed; tsc, oxlint clean; build OK; bundle scan clean | local, 2026-11-29 |
| CI (PR #2, Phase 2) | backend-ci, frontend-ci, repo-guard green | GitHub Actions, 2026-11-29 |
| Backend (Phase 3) | 233 passed; ruff, format, mypy --strict clean | local, 2026-11-29 |
| Frontend (Phase 3) | 79 passed; tsc, oxlint clean; build OK; bundle scan clean | local, 2026-11-29 |
| CI (PR #3, Phase 3) | backend-ci, frontend-ci, repo-guard, ai-deps green | GitHub Actions, 2026-11-29 |
| Backend (Phase 4) | 247 passed; ruff, format, mypy --strict clean | local, 2026-11-29 |
| Frontend (Phase 4) | 85 passed; tsc, oxlint clean; build OK; bundle scan clean | local, 2026-11-29 |
| Backend (Phase 5) | 287 passed; ruff, format, mypy --strict clean | local embedded PostgreSQL, 2026-11-29 |
| Frontend (Phase 5) | 133 passed; tsc, oxlint clean; build OK; bundle scan clean | local, 2026-11-29 |
| Playwright (Phase 5) | drawing test passed (real PDF.js + Fabric, API mocked) | local Microsoft Edge, 2026-11-29 |
| Backend (Phase 6) | 300 passed; ruff, format, mypy --strict clean; migration round trip; check_rls 19 tables | local embedded PostgreSQL, 2026-11-29 |
| Frontend (Phase 6) | 142 passed; tsc, oxlint clean; build OK; bundle scan clean | local, 2026-11-29 |
| Backend (Phase 7) | 311 passed; ruff, format, mypy --strict clean | local embedded PostgreSQL, 2026-11-29 |
| Frontend (Phase 7) | 145 passed; tsc, oxlint clean; build OK; bundle scan clean; Playwright 1 passed | local, 2026-11-29 |
| Backend (Phase 8) | 345 passed; ruff, format, mypy --strict clean | local embedded PostgreSQL, 2026-11-29 |
| Frontend (Phase 8) | 150 passed; tsc, oxlint clean; build OK; bundle scan clean; Playwright 1 passed | local, 2026-11-29 |
| Backend (Phase 11) | 364 passed, 2 opt-in load tests; ruff, format, mypy --strict clean; pip-audit clean | local embedded PostgreSQL, 2026-11-29 |
| Frontend (Phase 11) | 160 passed; build OK; npm audit 0; Playwright 2 passed under CSP | local Edge, 2026-11-29 |
| End-to-end workflow (15 steps) | passed through the real API and database | local, 2026-11-29 |
| AI agreement (real model) | **Not run** — needs Ollama or the institution server | — |
| Backend (Phase 9) | 351 passed; ruff, format, mypy --strict clean | local embedded PostgreSQL, 2026-11-29 |
| Frontend (Phase 9) | 152 passed; tsc, oxlint clean; build OK; Playwright 2 passed | local, 2026-11-29 |
| Backend (Phase 10) | 359 passed; ruff, format, mypy --strict clean | local embedded PostgreSQL, 2026-11-29 |
| Frontend (Phase 10) | 156 passed; tsc, oxlint clean; build OK; Playwright 2 passed | local, 2026-11-29 |

## Known defects

| ID | Defect | Status |
|---|---|---|
| D-1-1 | `.gitignore` rule `models/` hid `backend/app/db/models` from git; CI failed on PR #1 | **Fixed** (`7290623`), rule narrowed to model-weight folders |
| D-5-1 | IndexedDB queue test hung under fake timers (`setImmediate` faked) | **Fixed** (Phase 5) |
| D-5-2 | Strokes offset after the PDF finished loading (layout shift under Fabric's cached offset) | **Fixed** (Phase 5), Playwright regression test |
| D-6-1 | Reason checks accepted NULL (0006 history, 0007 corrections) | **Fixed** (0007, regression test) |
| D-6-2 | 0007 downgrade with data broke re-upgrade | **Fixed** |
| D-7-1 | Job "not due" right after enqueue on Windows (application vs database clock) | **Fixed** (database clock) |
| D-11-1 | `session.open` / `submission.reject` audit rows lacked `exam_id` | **Fixed** (Phase 11, found by the end-to-end test) |
| D-11-2 | Audit viewer failed on IP address values | **Fixed** (Phase 11) |
| D-0-1 | Stray Cloudflare Workers project `papermark` builds on every push and fails (`Workers Builds: papermark`) | Open — account owner to delete or disconnect it (Phase 0 report) |

## Security findings

| ID | Finding | Status |
|---|---|---|
| S-0-1 | Frontend has no `Content-Security-Policy` header | **Fixed** (Phase 11): build-generated CSP; browser suite runs under it with zero violations |
| S-11-1 | Admin MFA not enforced | Open — enable Supabase TOTP, then require `aal2` (before production) |
| S-11-2 | Rate limits are per API instance | Accepted for single-instance; shared store at scale-out |
| S-11-3 | No independent penetration test | Open — before real student data |
| S-1-1 | `SECURITY DEFINER` functions saw `current_user = postgres`, disabling the profile guard and audit anti-spoofing in the first draft | **Fixed before commit** (`app.caller_is_untrusted()`); covered by RLS tests |
| S-1-2 | Supabase password minimum length is the default; client requires ≥ 10 | Open — dashboard setting (account owner) |
| S-0-2 | Supabase Data API exposes `public` (docs/06 recommends removing it); protected by forced RLS and minimal grants | Accepted for development; remove before production (docs/09) |

## External dependencies and required approvals

| Item | Needed for | Status |
|---|---|---|
| `SUPABASE_SECRET_KEY` and `AUTH_REDIRECT_URL` on Render (backend only) | Phase 1 invites, Phase 3 storage | Not set (approval gate: changes the running deployment) |
| `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY` on Cloudflare Pages | Phase 1 login — **must be set before the Phase 1 merge** or the new frontend refuses to start | Not set |
| Real first admin account | Phase 1 exit demo on the live deployment | Approval required |
| Institutional SMTP for Supabase Auth | Reliable invite / reset emails | Not configured (built-in sender is rate-limited) |
| Institution GPU / Ollama host | Phase 8 production AI | Not available; local Ollama for development |
| Google Workspace internal OAuth app, `GOOGLE_*`, `TOKEN_ENCRYPTION_KEY` | Phase 10 | Not available; connecting a real account requires approval |
| Ollama (local) or institution AI server | Phase 8 real-model agreement measurement | Not available on this machine |
| GitHub CLI / API access from this machine | Opening PRs and reading CI results | `gh` not installed; credential use for the API was blocked — PRs to be opened by the owner |
| Paid tiers (Supabase Pro, Render Starter+) | Any real student data | Not purchased (approval required) |

## Deployment status

Development deployment live at `main` (`93664c9`): API https://papermark-api-dev.onrender.com,
frontend https://papermark-dev.pages.dev. Feature branches are not deployed.

## Next actions

1. Open the stacked PRs for Phases 5–11 (branches pushed; see the final report for the order and
   bases). Phases 1–4 PRs already exist.
2. Review and merge in order (1 → 11), retargeting each PR to `main` after its parent merges.
3. Before merging Phase 1: set `VITE_SUPABASE_*` on Cloudflare Pages; then the deployment
   steps in each phase report (secrets on Render, migrations 0002–0010 via the `migrate`
   workflow, first admin account) — each needs your approval.
4. Live verification on the deployed environment (health, sign-in, full workflow with
   synthetic data).
5. Real-model AI agreement run (Ollama or institution server); Google connection with an
   institutional OAuth client — both approval-gated.
6. Production readiness: admin MFA, remove `public` from the Data API, paid plans, backups,
   penetration test.
