# ADR 0002 — Phase 2 exam and structure decisions

Date: 2026-11-29 · Status: proposed (part of the Phase 2 pull request) · Phase: 2

## 1. Two added exam columns

`exams.duration_minutes` (1–1440, optional) and `exams.class_name` (≤ 100 characters,
optional), requested by the master brief ("examination duration", "classes"). The subject is
already modelled by `course_code` / `course_name` (docs/02 §4.2).

**Not added:** separate *subject* and *class* master tables. They are not in the approved
schema and no approved workflow uses them (submissions carry `register_number`, not a class
roster). If the institution needs managed subject/class lists, that is a schema change for
review.

## 2. Saving vs publishing a structure

`PUT /exams/{id}/structure` rejects (422) only **invariant** violations that the database also
enforces: positive two-decimal marks that are multiples of the exam's marking step, unique
section labels and question numbers, depth ≤ 3, sub-question maxima summing exactly to their
parent, valid "answer any N" settings.

Completeness (every section has questions; each section's maximum equals its questions — all
of them, or the N highest-valued when "answer any N"; sections add up to the exam total) is
reported as `problems` and **blocks publishing**, not saving, so an administrator can build a
paper incrementally. `:publish` re-checks everything and returns the problems (409).

## 3. `POST /exams/{id}:unpublish`

Not in docs/03. `published → draft`, allowed only from `published` (never after evaluation
starts), so a structure mistake found after publishing can be corrected. Audited like every
transition.

## 4. Lifecycle steps deferred

`:complete` ("requires all sessions submitted") is implemented with evaluation sessions in
Phase 6, where the precondition can be checked. `evaluating → under_review` belongs to the
review workflow (Phase 6).

## 5. Marking-scheme rules

- Schemes attach to **leaf** questions only (the ones that receive marks); a question with
  sub-questions gets its schemes on the sub-questions.
- When a rubric is given, its points must add up exactly to the question's maximum, so AI
  step analysis and teachers work from a complete breakdown.
- At least one of model answer, rubric or evaluator notes is required.
- Versions are immutable in the database (trigger); only `is_active` changes. A version can
  be deleted only together with its question while the exam is a draft.

## 6. Access deferred to later migrations

- Teacher read access to exams, structure and active schemes needs assignments; it is added
  with the `paper_assignments` table (migration 0005, Phase 4). Until then all exam
  endpoints are admin-only and RLS gives teachers no rows.
- Scheme **document** upload (`/exams/{id}/scheme-documents/upload-url`) needs the private
  `scheme-documents` bucket and the storage client, which arrive with migration 0004 in
  Phase 3. `marking_schemes.document_path` already exists.
