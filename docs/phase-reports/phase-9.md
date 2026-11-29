# Phase 9 Report — Reports and analytics

Date: 2026-11-29 · Branch: `feature/phase-9-reports` (stacked on Phase 8) · Status:
**implemented and tested locally; not merged, not deployed**

Scope: docs/05 Phase 9 (docs/03 §10).

## Delivered

| Area | Result |
|---|---|
| Marks report | `GET /exams/{id}/reports/marks?format=json|csv|xlsx&approved_only=` — one row per script: register number, student name, status, evaluator, every question (NA shown), section totals, total. Values are the stored result marks (final after approval, including corrections). CSV with BOM for Excel; formula-injection characters neutralized in CSV and XLSX; exports audited |
| Question analysis | answered / not attempted / unmarked, mean, median, standard deviation, mean %, full and zero counts, 5-band distribution |
| Summary | counts, approved, mean, median, range, pass rate (exam pass mark), 10-band score distribution, section means |
| Teacher summary | assigned, in progress, submitted, mean and median minutes per script (open → submit), mean total the teacher gave (before corrections), scripts and marks corrected, AI accepted / modified / rejected |
| AI agreement | suggestions, failed, decisions, accept rate, AI vs **final** mark: mean absolute difference, exact and within-one-step rates, per question |
| Frontend | Exam **Reports** tab: stat tiles, score-distribution and per-question charts (single-series columns, hover/focus tooltips, table view), question, teacher and AI tables, CSV/Excel downloads, approved-only filter. Admin dashboard: scripts-per-stage chart in workflow order |

Charts follow the dataviz method: one hue (palette blue `#257de0`) for magnitude, rounded data
ends on the baseline, recessive grid, tooltip on every column, table view, single series so no
legend. Rendered in Edge and checked visually.

## Test results (local, 2026-11-29)

```
Backend:    351 passed · ruff, ruff format, mypy --strict clean
Frontend:   152 passed · tsc -b, oxlint clean · build OK · bundle secret scan clean
Playwright: 2 passed (drawing; reports rendering with tooltip)
```

| Group | Covered |
|---|---|
| Unit | table layout and order, NA cells, CSV/XLSX formula-injection safety, XLSX readable; question statistics and bands; summary and pass rate; distribution bins |
| Integration | marks report totals equal the database result totals (including an approved correction); CSV approved-only; XLSX rows; export audit rows; question analysis values; summary all vs approved; teacher summary (assigned, submitted, corrections, teacher-given mean); AI agreement against final marks with modified and rejected suggestions; teachers 403 on every report; unknown exam 404 |
| Frontend | reports tab tiles, charts, tables, downloads, filter; chart tooltip and table view |

## Limitations

- Reports are computed on request; very large exams may need caching or the `report_export`
  job (not needed at pilot scale).
- `POST /exams/{id}/evaluated-pdfs:export` (job + signed URL) is served synchronously by
  `GET /exams/{id}/evaluated-pdfs.zip` (ADR 0007 §7).
