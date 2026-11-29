# ADR 0006 — Phase 6 evaluation workflow decisions

Date: 2026-11-29 · Status: proposed (part of the Phase 6 pull request) · Phase: 6

## 1. Completeness rule for "answer any N" sections

docs/01 §4.3 requires every non-optional question to have marks or "not attempted". In an
"answer any N" section unanswered questions are expected, so the rule is applied per question:
a question that was started (any sub-question marked) must be finished; untouched questions need
nothing. Outside choice sections every non-optional leaf needs marks or "not attempted".
Implemented once in `app/marks/engine.py::submission_problems` and used by `:validate` and
`:submit`; the frontend only displays the API's answer.

## 2. Totals passed into `app.submit_session()`

The choice-rule arithmetic lives in the Python engine (property-tested). The backend recomputes
totals from the stored marks in the same transaction and passes them to
`app.submit_session(session, total, section_totals)`. The function is reachable only through
the backend (the `app` schema is not exposed by the Data API) and checks ownership, live
assignment and state itself.

## 3. Resubmission after reopen refreshes the existing result

A result row is unique per submission. When an administrator returns a valuation to the teacher
(`:reopen`, reason required) and the teacher submits again, the existing `pending_review` result
follows the new valuation: every changed mark — including a superseded admin correction — is
recorded in `question_mark_history` with reason "valuation resubmitted". The review dialog warns
about this. An approved result must be reopened before its valuation can be returned.

## 4. Approval requires a submitted valuation (service + trigger)

`results.approve` refuses unless the source session is `submitted`; the `submission_results`
trigger enforces the same rule for inserts and for any update to `approved`, and blocks every
change of an approved row except reopening it. `result_question_marks` refuse writes while their
result is approved.

## 5. NULL reasons

`check (... char_length(btrim(reason)) > 0)` accepts NULL (the expression is NULL, not false).
Migration 0007 replaces the 0006 history constraint with a `coalesce` version and uses the same
form for correction and withhold reasons. Covered by a database test.

## 6. Review page reuses the workspace

The admin review page renders the same PDF.js/Fabric viewer in read-only mode, with the review
panel (teacher mark, final mark, correction reason, actions, history) in place of the marks
panel. `GET /results/{id}` therefore also returns the signed file URL (audited), pages and
annotations.

## 7. Bulk approval

`POST /exams/{id}/results:approve-bulk` requires `{"confirm": true}` and approves only pending
results without corrections whose valuation is submitted; every approval gets its own audit row.
