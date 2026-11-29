# ADR 0003 — Phase 3 submission and storage decisions

Date: 2026-11-29 · Status: proposed (part of the Phase 3 pull request) · Phase: 3

## 1. `submissions.upload_path` (added column)

Each upload goes to a fresh quarantine object `quarantine/<submission>/<nonce>.pdf`, recorded in
`upload_path` until finalisation. This lets a rejected or abandoned upload be replaced under the
same register number (`uploading`/`rejected` rows are reusable) without overwriting any object,
and lets `finalize` know exactly which object to validate. It is cleared once the file is
accepted or rejected.

## 2. Signed upload URL validity is 2 hours, not 10 minutes

docs/06 §5 asks for 10-minute upload URLs. Supabase Storage fixes signed upload URLs at
2 hours. Risk is limited: each URL is bound to one quarantine path, uploads use
`x-upsert: false`, and nothing in quarantine is used until the backend has validated it and
moved it to `originals/`. Download URLs keep the 5-minute validity (configurable,
`SIGNED_DOWNLOAD_SECONDS`).

## 3. PyMuPDF is a runtime dependency of the API

docs/01 §5.1 validates uploads with PyMuPDF inside `finalize`. PyMuPDF therefore moved from
the `ai` dependency group to the main dependencies. The heavy OCR packages (PaddlePaddle,
PaddleOCR) stay in the `ai` group and are still never installed on the web service. Validation
opens the document and reads page geometry only (no rendering), off the event loop.

## 4. Duplicates are flagged, not rejected

`original_sha256` is indexed and every list/detail response carries `duplicate_of` (other
submissions with the same hash, in any exam). The same file for two register numbers is
suspicious but may be a legitimate correction; the administrator decides.

## 5. Uploads allowed while the exam is `draft`, `published` or `evaluating`

Scripts can be collected while the paper is still being finalised. Uploading to `under_review`,
`completed` or `archived` exams is refused.

## 6. Deleting a submission keeps its original

`DELETE /submissions/{id}` (only for scripts never assigned) removes the database row and any
quarantine object. A validated original stays in private storage, as docs/03 §5 specifies
("original object kept per retention policy"); removal of originals belongs to the manual,
audited retention script (Phase 11).

## 7. Scheme documents

`POST /exams/{id}/scheme-documents/upload-url` returns a signed upload URL for
`scheme-documents/<exam>/<random>.pdf`. The file is validated (real PDF, size, not encrypted,
≤ 500 pages) when a scheme version references it through `document_path`; the path must belong
to the same exam. Downloads use audited 5-minute URLs.

## 8. Rate limiting deferred

docs/06 §7 lists a 30/min limit for signed-URL issuance. Rate limiting for all endpoints is
part of Phase 11 (rate-limit tuning) so it is designed once, consistently.
