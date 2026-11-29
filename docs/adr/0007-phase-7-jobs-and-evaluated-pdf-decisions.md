# ADR 0007 — Phase 7 job queue and evaluated-PDF decisions

Date: 2026-11-29 · Status: proposed (part of the Phase 7 pull request) · Phase: 7

## 1. Migration `0008` contains jobs and ai_evaluations

docs/02's plan names `0008_jobs_ai_evaluations`. Phase 7 needs the queue; the `ai_evaluations`
table is created in the same migration as planned (schema only, no code writes it until Phase 8),
together with the deferred foreign key `question_marks.ai_evaluation_id`.

## 2. Dedupe covers queued jobs only

docs/02 describes a partial unique `dedupe_key` over queued and running jobs. If a result is
approved while its PDF renders, the approval must queue a fresh render with the final marks; a
running job would block it. The unique index therefore covers `queued` only. Concurrent renders of
the same script are safe: each writes a new object `v{n}`, the submission row only advances when
its version is unchanged, and a retry re-reads the current state.

## 3. `app.enqueue_job()` queues work in the caller's transaction

Jobs must commit with the change that caused them (submit, approve, regenerate). Users have no
grants on `jobs`; the `SECURITY DEFINER` function applies per-role rules for user transactions:
administrators may queue the allowed types; teachers may queue only `generate_evaluated_pdf` for
a script whose valuation they submitted. Privileged service code (the worker) is trusted.

## 4. The database clock decides due times

`run_after` defaults to the database's `now()`; claiming and back-off use `clock_timestamp()` in
SQL, not the application clock (found as a flaky test on Windows, where the two clocks differ in
resolution).

## 5. Rendering model

PyMuPDF draws in unrotated page space, the same space the annotations are stored in, so strokes
map directly. Stamps and text are built in display space (upright, as in the browser) and mapped
back with the page's derotation matrix. Verified by sampling rendered pixels at every rotation.
The summary page lists sections, questions (NA, corrected, not counted) and the total, and is
marked Provisional (under review) or Final (approved). The original is downloaded, never written.

## 6. Versioned outputs, regenerated on approval

Each render is stored as `evaluated-scripts/{exam_id}/{submission_id}/v{n}.pdf` with
`x-upsert: false`; older versions stay. Submit queues the first render; approval queues a render
with the final marks and sets `submissions.final_total`.

## 7. ZIP export streams from a temporary file

The `evaluated-scripts` bucket accepts PDFs only, so the ZIP is built on request
(`GET /exams/{id}/evaluated-pdfs.zip`, approved only by default) in a temporary file, capped at
500 MB, and deleted after sending. Large institutions should export per exam or move to a
background export with a dedicated bucket (Phase 9 `report_export`).
