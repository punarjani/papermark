# Phase 4 Report — Bundles, assignment, dashboards

Date: 2026-11-29 · Branch: `feature/phase-4-bundles` (stacked on Phase 3) · Status:
**implemented and tested locally; not merged, not deployed**

Scope: docs/05 Phase 4. Decisions: [ADR 0004](../adr/0004-phase-4-allocation-decisions.md).

## Delivered

| Area | Result |
|---|---|
| Database (`0005`) | `bundles`, `bundle_submissions` (membership before a teacher is chosen; one bundle per script per valuation), `paper_assignments` (one live assignment per script/valuation/round; revoked rows kept with reason); trigger: only active teachers, a teacher never holds two live valuations of the same script; RLS helpers `teacher_can_access_submission`, `teacher_assigned_to_exam`; teacher read policies for bundles, assignments, submissions, pages, exams, sections, questions, active schemes; inactive teachers see nothing |
| API | `GET/POST /exams/{id}/bundles`, `POST /exams/{id}/bundles:auto-split` (by size → open bundles; by teachers → evenly split and assigned), `GET /bundles/{id}` (admin or owning teacher), `:assign`, `:reassign` (mandatory reason; unsubmitted assignments revoked and recreated for the new teacher), `POST/DELETE /bundles/{id}/submissions`, `GET /my/bundles`, `GET /my/assignments`, `GET /dashboard/teacher`, `GET /dashboard/admin`, `GET /exams/{id}/progress`, workload on `GET /teachers/{id}`, `assigned` filter on the submissions list. Shared read endpoints now serve assigned teachers (others 404); teachers never see student names |
| Frontend | Exam **Allocation** tab: scripts/unbundled/bundle counts, new bundle from unbundled scripts, auto-split (across teachers or by size, optional due date), bundle list with teacher, status, due date and progress, assign / reassign (reason required, current teacher excluded), bundle scripts dialog with removal of unstarted scripts, teacher workload cards. **Teacher dashboard**: to start / in progress / submitted / bundles, next due date, bundle cards with progress; **teacher bundle page** listing scripts by register number and status. **Admin dashboard**: exams by status, scripts by status, overall and per-teacher evaluation progress |

## Test results (local, 2026-11-29)

```
Backend:  247 passed · ruff, ruff format, mypy --strict clean
Frontend: 85 passed · tsc -b, oxlint (deny warnings) clean · build OK · bundle secret scan clean
```

| Group | Covered |
|---|---|
| Bundles API (14) | allocation needs a published exam; script checks (other exam, unknown, already bundled) with per-script details; duplicate bundle names; auto-split by size (names, sizes, nothing left → 409) and across two teachers (3/2 split, assigned); size and teachers together refused; assign gives access to exam, structure, active schemes, assigned script (without name) and its audited file URL — not to unassigned scripts or admin lists; only active teachers (admin, inactive, unknown refused); **cross-teacher isolation via API and directly in the database as the other teacher**; reassign (same teacher, missing reason refused; old teacher loses access, new gains it; revoked rows keep reason); add and remove scripts (access follows; freed script reusable); database constraints (second live assignment, same teacher twice, inactive teacher); **deactivated teacher loses database access**; dashboards, progress, workload; role guards on dashboards; `assigned` filter |
| Earlier suites | updated: unassigned teachers now get 404 (not 403) on the shared read endpoints |
| Frontend (6 new) | auto-split across teachers (validation, estimate, payload, confirmation); reassign excludes the current teacher and requires a reason; allocation disabled for drafts; teacher dashboard counts, progress text and bundle links; empty state; bundle page by register number without names |

## Limitations

- "Evaluate" actions arrive with the workspace (Phase 5); bundle status `in_progress` /
  `completed` and assignment `in_progress` / `submitted` are driven by evaluation sessions
  (Phases 5–6).
- Second valuation and moderation remain V2 (schema-ready).
