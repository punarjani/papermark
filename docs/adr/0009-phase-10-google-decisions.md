# ADR 0009 — Phase 10 Google Classroom and Forms decisions

Date: 2026-11-29 · Status: proposed (part of the Phase 10 pull request) · Phase: 10

## 1. One connection per product, least-privilege scopes

An admin connects a Google account separately for Classroom or Forms. Each connection asks only
for that product's read scopes plus `drive.readonly` (to download the submitted files), `openid`
and `email`. Classroom additionally needs `classroom.rosters.readonly` and
`classroom.profile.emails` (not listed in docs/06 §11): without them the API returns only opaque
user ids, so scripts could not be matched to register numbers. All scopes are read-only. A
callback that comes back with fewer scopes than requested is refused.

## 2. AES-256-GCM, not Fernet

docs/02 says "AES-GCM (Fernet)"; Fernet is AES-128-CBC + HMAC. We use AES-256-GCM
(`cryptography`), key `TOKEN_ENCRYPTION_KEY` (32 bytes, base64url) from the environment, a
fresh nonce per encryption, and the purpose (`google-refresh:<id>`, `pkce:<state>`) bound as
associated data. The encrypted column is not granted to the `authenticated` role at all; only
the backend's privileged connection reads it.

## 3. Server-side state + PKCE, single use

`POST /integrations/google/oauth/start` stores the state and the encrypted PKCE verifier (S256)
for 10 minutes and returns the consent URL. The callback (no PaperMark session: Google's
redirect) consumes the state first, whatever happens next, then exchanges the code with the
verifier. Failures redirect the browser to the frontend with a short outcome code; no token or
error detail is placed in the URL.

## 4. Imports reuse the upload validation and are idempotent

The `google_import` job creates the submission row, places the file in quarantine and calls the
same `submissions.finalize` as manual uploads (magic bytes, size, encryption, page geometry,
SHA-256, rejection reasons), acting as the admin who requested the import under RLS. The
external reference (`classroom:<submissionId>` / `forms:<responseId>`) is unique per exam and
source, so re-running an import skips what exists and resumes interrupted items. Register
numbers: Classroom uses the part of the student's email before `@` or an uploaded email →
register table; Forms uses a chosen text question. Rows without a valid register number, with
an existing script for that register number, or without a PDF are reported, not guessed.

## 5. Revocation

Disconnect revokes the refresh token at Google, then discards it from the database (empty
value) and marks the connection revoked, even when Google cannot be reached (recorded). An
`invalid_grant` during import marks the connection `error` and fails the job permanently.
