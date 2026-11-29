# ADR 0004 — Phase 4 allocation decisions

Date: 2026-11-29 · Status: proposed (part of the Phase 4 pull request) · Phase: 4

## 1. `bundle_submissions` (added table)

docs/02 stores a script's bundle only on `paper_assignments`, whose `teacher_id` is NOT NULL,
yet docs/03 creates bundles with scripts before a teacher is chosen. Membership therefore has
its own table: `bundle_submissions (bundle_id, submission_id, valuation_type)`, unique per
`(submission_id, valuation_type)` so a script is in at most one bundle per valuation and V2
second valuation can reuse the model. Assignments are created from it when the bundle is
assigned.

## 2. Allocation only for published or evaluating exams

Bundles are created and assigned only when the exam is `published` or `evaluating`, so
teachers never receive a paper whose structure can still change.

## 3. Teachers see register numbers, not student names

Bundle details and submission details omit `student_name` (and `uploaded_by`) for teachers.
Evaluation needs only the register number and the script; this minimises personal data shown
to evaluators. Administrators see everything.

## 4. Unassigned objects return 404 for teachers

`GET /exams/{id}`, `/exams/{id}/structure`, `/exams/{id}/marking-schemes/active`,
`/submissions/{id}`, `/submissions/{id}/file-url` and `/bundles/{id}` are shared by both roles.
A teacher without a live assignment gets 404 (docs/03: no existence leak). RLS enforces the
same rule in the database, and inactive teachers lose database access immediately.

## 5. Reassignment and removal

Reassigning revokes only `assigned`/`in_progress` assignments (with the mandatory reason) and
recreates them for the new teacher; `submitted` valuations stay with their author. A script
can be removed from a bundle only while its evaluation has not started.
