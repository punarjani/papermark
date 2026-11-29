# Phase 3 Report — Submissions and private storage

Date: 2026-11-29 · Branch: `feature/phase-3-submissions` (stacked on Phase 2) · Status:
**implemented and tested locally; not merged, not deployed**

Scope: docs/05 Phase 3. Decisions: [ADR 0003](../adr/0003-phase-3-submission-storage-decisions.md).

## Delivered

| Area | Result |
|---|---|
| Database (`0004`) | `submissions` (+ `upload_path`), `submission_pages`; original reference (path, SHA-256, size, page count) immutable once set; a `ready` (or later) submission must reference a file; a submission cannot move between exams; private PDF-only buckets `answer-scripts`, `evaluated-scripts`, `scheme-documents` (public forced `false`, 50 MB object cap); no storage policies, so browsers only reach objects through signed URLs; forced RLS, admin-only until assignments |
| Storage client | Server-side Supabase Storage (secret key): signed upload URL (quarantine path, no upsert), 5-minute signed download URL, size-capped streaming download, move, remove; 503 `NOT_CONFIGURED` without the key |
| Validation | PyMuPDF: real size (not the declared one), `%PDF-` magic bytes, parseable, not encrypted, 1–200 pages (configurable), unrotated page geometry + rotation, SHA-256 |
| API | `POST /exams/{id}/submissions/upload-urls` (≤ 100 files; per-file errors for duplicate register numbers, non-PDF names, size; rejected scripts re-uploadable), `POST /submissions/{id}:finalize` (resumable after a partial failure; rejects with a reason and deletes the quarantine object), `GET /exams/{id}/submissions` (status counts, search, status filter, sort, pagination, duplicate flags), `GET /submissions/{id}` (with pages), `GET /submissions/{id}/file-url` (audited), `PATCH`, `DELETE` (never-assigned only; original retained). Scheme documents: upload URL, validated attachment to a scheme version, audited download URL |
| Frontend | "Answer scripts" tab: status counts, search, filter, pagination, rejection reasons, duplicate warnings, open original (signed URL), edit details, remove with confirmation; **bulk upload dialog** (drag and drop, register number from file name, editable names, client checks for extension, size, `%PDF-` and duplicate register numbers, direct-to-storage upload with progress, 3 in parallel, batches of 100, server validation result per file). Scheme editor: attach an optional PDF scheme document; open it from the version history |

## Test results (local, 2026-11-29)

```
Backend:  233 passed · ruff, ruff format, mypy --strict clean · uv lock --check OK
Frontend: 79 passed · tsc -b, oxlint (deny warnings) clean · build OK · bundle secret scan clean
```

| Group | Covered |
|---|---|
| PDF validation (unit, 10) | geometry and hash; rotation against unrotated size; empty; disguised PNG; text renamed to .pdf; corrupt; encrypted (AES-256); zero pages; oversize; page limit |
| Submissions API (26) | upload → finalize → ready with pages, original moved, quarantine gone, audit; disguised/corrupt/encrypted/zero-page rejected with reasons and quarantine removed; real size beats declared size; finalize without upload; per-item slot errors; request validation (empty, unsafe register numbers incl. `../etc`, size 0, > 100 files); rejected script re-uploaded under the same id; no uploads to archived exams; list counts, search, status filter, duplicate flags; audited 5-minute download URL; edit (duplicate register refused) and delete (original retained); **immutability of the original reference in the database**; ready-without-file refused by the database; resumable finalize; storage not configured → 503; teacher 403 on every endpoint and no URL issued; buckets private and PDF-only; scheme document flow (missing upload refused, valid PDF attached, audited URL); scheme document from another exam, path traversal and non-PDF refused |
| Frontend | register number from file names; magic-byte check; size formatting; concurrency limiter order and peak; scripts list with reasons and duplicate warning; open original via signed URL; full upload flow with per-file ready/rejected results and request payload; duplicate register numbers block the upload until fixed |

## Not verified (needs the approval-gated deployment)

- Real Supabase Storage calls (signed upload/download URLs, move, remove) — implemented against
  the documented Storage REST API and tested with an in-memory fake. They need
  `SUPABASE_SECRET_KEY` on the backend and will be verified on the development deployment.
- Migration `0004` inserts the buckets into `storage.buckets`; the privileges for that were
  confirmed read-only on the development project (`postgres` has INSERT/UPDATE).

## Limitations

- Teacher access to assigned scripts: Phase 4 (migration 0005).
- Rate limiting of URL issuance: Phase 11 (ADR 0003 §8).
- OCR fields in `submission_pages` are filled in Phase 8.
