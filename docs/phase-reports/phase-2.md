# Phase 2 Report — Exams, structure, marking schemes

Date: 2026-11-29 · Branch: `feature/phase-2-exams` (stacked on `feature/phase-1-auth`) ·
Status: **implemented and tested locally; not merged, not deployed**

Scope: docs/05 Phase 2. Decisions: [ADR 0002](../adr/0002-phase-2-exam-structure-decisions.md).

## Delivered

| Area | Result |
|---|---|
| Database (`0003`) | `exams` (+ `duration_minutes`, `class_name`), `exam_sections`, `exam_questions`, `marking_schemes`; deferred constraint trigger: sub-question maxima equal the parent, same exam and section, depth ≤ 3; structure changes only in `draft`; archived exams read-only, only drafts deletable; one active scheme version per question; versions immutable, removable only with their question in draft; forced RLS, admin-only policies |
| Structure rules | Pure module `app/exams/structure.py`: invariants (block saving) and completeness — section sums including "answer any N" (best/first N), exam total — (block publishing) |
| API | `GET/POST /exams`, `GET/PATCH /exams/{id}` (structural fields locked after draft; archived/completed not editable), `:publish` (full validation, problems returned), `:unpublish`, `:start-evaluation`, `:archive`, `GET/PUT /exams/{id}/structure` (atomic replace; ids keep rows; rows can move between sections and parents; removed questions take their scheme versions with them in draft), `GET/POST /exams/{id}/questions/{qid}/marking-schemes`, `GET /exams/{id}/marking-schemes/active` |
| Marking schemes | Versioned, leaf questions only; model answer, rubric points (id, description, marks, keywords — must add up to the question maximum), alternative methods, evaluator notes |
| Audit | `exam.create`, `exam.update` (before/after), `exam.publish/unpublish/start_evaluation/archive`, `exam.structure_replace` (summary), `scheme.create` |
| Frontend | Exams list (search, status, academic year, sort, pagination); create/edit dialog with client validation (consecutive academic years, total multiple of step, pass ≤ total) and structural-field lock; exam page with status badge, status-dependent lifecycle actions with confirmation and publish-problem display; **question editor** (sections, questions, sub-questions to depth 3; reorder; "answer any N" with best/first rule; live decimal-safe totals and per-section capacity; inline errors; save blocked while invalid; discard; unsaved-changes warning; read-only after publishing); **marking-scheme editor** (per-question list with completion count, version history, new version prefilled from the active one, rubric total check) |

Brief → schema mapping: "Question 2(a) – 3 marks", "Section A – 20 marks" and "Answer any N"
are expressed by sub-questions, section maxima and `required_answers` with `best_n`/`first_n`.
"Subjects and classes" use `course_code`/`course_name` and the new `class_name`; master
tables are not in the approved schema (ADR 0002 §1).

## Test results (local, 2026-11-29)

```
Backend:  197 passed (no warnings) · ruff, ruff format, mypy --strict clean
Frontend: 71 passed · tsc -b, oxlint (deny warnings) clean · build OK · bundle secret scan clean
```

| Group | Covered |
|---|---|
| Structure rules (unit, 18) | valid paper; "answer any N" capacity; sub-question sums; mark range, decimals, step multiples (incl. quarter steps); case-insensitive duplicates; depth; `required_answers` range; labels/numbers/choice rule; section and total mismatch messages; empty paper; incomplete draft saves but is not publishable |
| Exams API (36) | creation incl. audit; validation (academic year format and consecutiveness, step multiple, pass marks, zero total, `double` valuation refused, blank title, duration, server-owned `status` refused); duplicate code (case-insensitive); list search/year/status/sort; teacher gets 403 on every exam endpoint; 404; structure round trip; incomplete structure saved, publish refused with both problems; invariant violations (422); ids preserved, question moved between section and parent; foreign ids rejected; removing a question removes its scheme versions; full lifecycle with exact audit sequence; structure and structural fields locked after publish; non-structural edit allowed; invalid transitions (409); archived read-only (API and database); marking-step change re-validates questions; scheme versions, active switch, leaf-only active list, `has_active_scheme`; scheme validation (parent question, rubric total, empty, duplicate rubric ids); cross-exam question 404 |
| Database guarantees | deferred tree trigger rejects a sum mismatch at commit and depth 4; structure trigger blocks edits after publish; scheme versions immutable; scheme deletion blocked after draft; teacher role sees zero rows in all four tables |
| Migrations | upgrade → downgrade → upgrade at head `0003`; RLS guard: 7 tables |
| Frontend | marks arithmetic (no float errors); structure checks mirror the server; payload building; immutable tree updates; list; create with validation then navigation to the question editor; publish refusal shows problems; status-dependent actions; editor live validation, save disabled while invalid, saved payload keeps ids; read-only after publish; scheme rubric total enforced before the API call and exact payload |

## Limitations and dependencies

- Teacher access to exams/structure/schemes: Phase 4 (migration 0005), with assignments.
- Scheme document upload: Phase 3 (private `scheme-documents` bucket, migration 0004).
- `:complete` and `under_review`: Phase 6 (needs evaluation sessions and results).
- Not demonstrated against the live deployment (Phase 1 deployment steps are pending approval).
