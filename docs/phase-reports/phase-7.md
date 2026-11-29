# Phase 7 Report — Evaluated PDF generation

Date: 2026-11-29 · Branch: `feature/phase-7-evaluated-pdf` (stacked on Phase 6) · Status:
**implemented and tested locally; not merged, not deployed**

Scope: docs/05 Phase 7. Decisions: [ADR 0007](../adr/0007-phase-7-jobs-and-evaluated-pdf-decisions.md).

## Delivered

| Area | Result |
|---|---|
| Database (`0008`) | `jobs` (lease, attempts, back-off, dedupe of queued jobs, result), `ai_evaluations` (schema for Phase 8), FK `question_marks.ai_evaluation_id`; `app.enqueue_job()` with per-role rules; forced RLS, admin read-only |
| Queue and runner | `FOR UPDATE SKIP LOCKED` claim with a 10-minute lease (crashed workers' jobs are reclaimed), exponential back-off, permanent failures, database clock; in-process runner on `RUN_JOBS_IN_PROCESS=true` (already set in `render.yaml`) or `python -m app.jobs.runner` |
| Renderer | PyMuPDF: pen, pencil, highlighter (opacity), tick, cross, text comments, mark labels at normalized positions on every rotation; summary page(s) with sections, questions, NA / corrected / not counted, total, provisional or final status; metadata |
| Pipeline | Submit queues the first render (same transaction), approval queues the final render; outputs `evaluated-scripts/{exam}/{submission}/v{n}.pdf`, never overwritten; `final_total` set on approval; audit row per generation |
| API | `GET /jobs`, `GET /jobs/{id}`, `:retry`, `:cancel`, `POST /submissions/{id}/evaluated-pdf:regenerate`, `GET /submissions/{id}/evaluated-pdf-url` (audited signed URL), `GET /exams/{id}/evaluated-pdfs.zip` (approved only by default) |
| Frontend | Review page: open evaluated PDF, regenerate. Results tab: download approved PDFs as ZIP. **Background jobs** page (admin nav): status filter, errors, retry, cancel, auto-refresh |

## Test results (local, 2026-11-29)

```
Backend:    311 passed · ruff, ruff format, mypy --strict clean (embedded PostgreSQL)
Frontend:   145 passed · tsc -b, oxlint clean · build OK · bundle secret scan clean
Playwright: 1 passed (Edge)
```

| Group | Covered |
|---|---|
| Renderer (unit) | output hash differs from the original; **original bytes unchanged**; page count + summary; summary text; **pixel sampling of a stroke and a cross at rotations 0/90/180/270** plus a negative check at the mirrored position; translucent highlighter; searchable text and mark labels; annotations on missing pages ignored |
| Pipeline (integration) | submit queues one job created by the teacher; runner stores `v1`; original object hash unchanged; provisional summary; approval regenerates `v2` with "Final (approved)", `v1` kept, `final_total` set; admin signed URL; teachers 403 on downloads and jobs |
| Queue | retry with back-off, not due before `run_after`, failure after `max_attempts`, admin retry/cancel with state checks, expired lease reclaimed by another worker, permanent failure for a missing script, dedupe while queued |
| Security | teachers cannot queue other types or jobs for scripts they did not submit (`app.enqueue_job`), and cannot insert into `jobs` |
| Export | ZIP refused when nothing approved (default), contains the PDFs with `approved_only=false`; regenerate deduplicated |
| Frontend | jobs list, retry, cancel, filter; open evaluated PDF, regenerate; ZIP download |

## Defects found and fixed

| ID | Defect | Fix |
|---|---|---|
| D-7-1 | Intermittent "job not due" right after enqueue on Windows: application clock vs database `now()` | queue uses the database clock (`clock_timestamp()`) for due times, leases and back-off |

## Limitations

- ZIP export is synchronous (500 MB cap); a background export arrives with reports (Phase 9).
- Real Supabase Storage upload (`POST /object`) is exercised only against the fake storage until
  deployment approval.
