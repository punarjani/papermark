# ADR 0005 — Phase 5 workspace decisions

Date: 2026-11-29 · Status: proposed (part of the Phase 5 pull request) · Phase: 5

## 0. Fabric captures input; the normalized model is the source of truth

Fabric.js draws and captures gestures. Each finished gesture becomes an annotation in normalized
coordinates (undoable command, queued for sync), and the page layer is redrawn from the model.
Fabric object state is never saved, so zoom, rotation and reloads always use the stored geometry.

## 1. Migration `0006` contains sessions, marks, history and annotations

docs/02's migration plan names `0006_sessions_marks_annotations_history`; docs/05 mentions
`question_mark_history` under Phase 6. The migration follows docs/02 (one coherent schema for
the workspace). Foreign keys to `result_question_marks` and `ai_evaluations` are added when those
tables exist (0007/0008); the columns and checks are already in place.

## 2. Marks panel ships with the workspace; submission rules stay in Phase 6

At the owner's request the question-wise marks panel is part of Phase 5: marks are saved through
`PUT /sessions/{id}/marks`, validated (leaf question of the session's exam, 0 ≤ marks ≤ maximum,
multiple of the marking step, not both marked and "not attempted") and totals are computed by the
backend engine (`app/marks/engine.py`: sub-question roll-up, "answer any N" best/first, caps).
Phase 6 adds `:validate`, `:submit`, freezing, reopening, results and the property-based tests.

## 3. Status changes through `app.open_session()`

Opening a script moves the assignment, the script and the bundle to "in progress". Teachers have
no write grants on those tables; a `SECURITY DEFINER` function does it after checking that the
caller holds the live assignment. It is the only such path.

## 4. Idempotent batches

Every annotation or mark batch carries `If-Match: <version>` and a client `batch_id`. A stale
version returns 409 `VERSION_CONFLICT` (with the current version), except when the batch is the one
last applied — a retry after a lost response — which returns 200 with the current version.
Annotation ids are client UUIDs; an id used by another session is refused.

## 5. Reassigned teachers lose the session

The teacher RLS policy on `evaluation_sessions` requires a live assignment, so a reassigned
teacher can no longer read their old session (marks and annotations follow, because their
policies read sessions). The work stays in the database for administrators and audit.

## 6. Row locks after the writability check

`SELECT … FOR UPDATE` is filtered by the update policy (writable sessions only), so services read
the session, return 409 for a submitted session, and only then lock it.

## 7. The PDF is downloaded once

The workspace fetches the original through the 5-minute signed URL into memory and gives PDF.js the
bytes, so no range request can fail after the URL expires and the file is never written back.

## 8. Playwright drawing test runs locally, not yet in CI

docs/05 asks for a Playwright drawing test. It uses the locally installed Microsoft Edge
(`channel: "msedge"`) against the built app with the API mocked at the network layer. Running it in
CI needs browser installation in the workflow, planned with the full end-to-end suite (`e2e.yml`,
Phase 11).
