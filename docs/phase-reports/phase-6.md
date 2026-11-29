# Phase 6 Report — Marks entry and evaluation workflow

Date: 2026-11-29 · Branch: `feature/phase-6-evaluation` (stacked on Phase 5) · Status:
**implemented and tested locally; not merged, not deployed**

Scope: docs/05 Phase 6. Decisions: [ADR 0006](../adr/0006-phase-6-evaluation-workflow-decisions.md).

## Delivered

| Area | Result |
|---|---|
| Marks engine | Pure engine extended with submission completeness (`submission_problems`); roll-up, best/first N and caps unchanged; property-based tests with Hypothesis |
| Database (`0007`) | `submission_results` (unique per script, status, method, totals, version, approval fields), `result_question_marks` (copied from the valuation; `admin_correction` requires a reason), `discrepancies` (V2 schema only). Triggers: a result requires a submitted valuation (insert and approve); approved results and their marks are read-only; result marks validated against maximum, step and leaf. `app.submit_session()` freezes the valuation, moves assignment → submitted, script → under review, bundle → completed when its last script is submitted, and creates or refreshes the result. `app.reopen_session()` (admins, reason required) unfreezes it. Fixed NULL-reason checks (0006 history constraint replaced). Forced RLS: results admin-only |
| API | `POST /sessions/{id}:validate`, `POST /sessions/{id}:submit` (`If-Match`; 422 `SUBMIT_INCOMPLETE` with per-question details), `POST /sessions/{id}:reopen`, `GET /exams/{id}/results` (status filter, counts), `GET /results/{id}` (teacher vs final marks, history, signed file URL, pages, annotations), `PUT /results/{id}/marks` (`If-Match`, reason per change), `:approve`, `:withhold`, `:reopen`, `POST /exams/{id}/results:approve-bulk` (`confirm: true`). Audit rows for submit, reopen, correct, approve, bulk approve, withhold, reopen result |
| Teacher UI | "Check and submit": saves pending changes, asks the API to validate, lists missing questions (click to focus), confirms the total, submits with the current version; the script becomes read-only. Reopened scripts show the administrator's reason |
| Admin UI | Exam **Results** tab: filters with counts, corrected flag, "with teacher" flag, bulk approval with confirmation. **Review page**: the evaluated script read-only (same viewer), teacher mark vs final mark per question, corrections with mandatory reasons, approve, withhold, reopen result, return valuation to teacher (reasons required), history |

## Test results (local, 2026-11-29)

```
Backend:    300 passed · ruff, ruff format, mypy --strict clean (embedded PostgreSQL)
            migration round trip 0007 → 0005 → head OK · check_rls: 19 tables, forced RLS
Frontend:   142 passed · tsc -b, oxlint clean · build OK · bundle secret scan clean
Playwright: 1 passed (Edge)
```

| Group | Covered |
|---|---|
| Engine properties (Hypothesis) | section totals within caps and equal to the counted questions' sum; best-N never drops a higher attempted question; overall capped; raising a mark never lowers the total (outside the first-N displacement case, tested explicitly); completeness problems exactly match the rules; fully decided valuations pass |
| Submit / freeze | validate lists missing questions; submit refused while incomplete and with a stale version; statuses of assignment, script, bundle; result created from teacher marks; audit; second submit refused; **submitted session read-only at API and database trigger level** |
| Isolation / roles | other teacher gets 404 on validate/submit; teachers get 403 on results and reopen; admins cannot submit; **teacher sees no results and cannot insert one under RLS** |
| Review | correction needs a reason (API and database), range and step checked, `If-Match` required and checked; teacher valuation unchanged; history and audit; approval freezes result (API and triggers); reopen of session refused while approved; reopen result; return to teacher and resubmission refreshes the result with history; withhold needs reason; bulk approval skips corrected and withheld; database refuses a result without a submitted valuation |
| Frontend | submit flushes first, lists problems, blocks unsaved, confirms and submits with version, shows server-side problems; results list, filters, bulk approval; review corrections require reason and valid range, approval blocked with unsaved corrections, return-to-teacher requires reason, approved is read-only |

## Defects found and fixed

| ID | Defect | Fix |
|---|---|---|
| D-6-1 | Database checks on correction reasons accepted NULL (`char_length(btrim(NULL)) > 0` is NULL) | `coalesce` in 0007; 0006 history constraint replaced; regression test |
| D-6-2 | Downgrading 0007 with data failed on re-upgrade (history rows kept ids of dropped result marks) | downgrade removes result-mark history explicitly |

## Limitations

- The evaluated-PDF job on submit arrives with the job queue (Phase 7).
- Exam lifecycle (`under_review`, `completed`) remains a manual admin transition.
- Second valuation, discrepancy detection and moderation: V2 (schema in place).
