# Phase 10 Report — Google Classroom and Google Forms

Date: 2026-11-29 · Branch: `feature/phase-10-google` (stacked on Phase 9) · Status:
**implemented and tested locally against a mocked Google; not merged, not deployed; no real
Google account connected (requires approval and an institutional OAuth client)**

Scope: docs/05 Phase 10. Decisions: [ADR 0009](../adr/0009-phase-10-google-decisions.md).

## Delivered

| Area | Result |
|---|---|
| Database (`0010`) | `google_integrations` (encrypted refresh token, column not readable by users), `google_oauth_states` (single use, 10 minutes, encrypted PKCE verifier), `exam_external_sources` (coursework or form + register mapping, last result); forced RLS, admin only |
| OAuth | Authorization code + PKCE (S256) + server-side state; least-privilege read scopes per product; scope check; AES-256-GCM token encryption with purpose binding; revoke at Google + discard |
| Classroom | courses (teacher = me), coursework, turned-in student submissions (paged), student profiles for email/name, Drive PDF download (MIME and size checked) |
| Forms | form questions (text / file upload), responses, register-number question, file-upload answers |
| Import job | `google_import`: same validation as manual uploads (`finalize`), idempotent by external reference, reports imported / already present / rejected / unmapped / conflicts / no file, transient Google errors retried, revoked access stops with a clear error |
| API | docs/03 §11 endpoints plus `GET /exams/{id}/external-sources` |
| Frontend | **Integrations** page (connect Classroom / Forms, outcome messages, disconnect with confirmation); **Import from Google** panel on the exam's scripts tab (choose connection, course and coursework with email or table mapping, or form with its register and file questions; import now; last result and details) |

Manual upload and evaluation do not depend on any of this: without Google configuration the
endpoints answer 503 `NOT_CONFIGURED` and the panels say so.

## Test results (local, 2026-11-29)

```
Backend:    359 passed · ruff, ruff format, mypy --strict clean
Frontend:   156 passed · tsc -b, oxlint clean · build OK · bundle secret scan clean
Playwright: 2 passed
```

| Group | Covered |
|---|---|
| Unit | AES-GCM round trip, fresh nonces, purpose binding, tamper and wrong-key detection, bad key; PKCE RFC 7636 vector; consent URL parameters and read-only scopes; form question kinds; register mapping |
| Integration (mocked Google) | state + PKCE verified at the token endpoint; refresh token stored encrypted, never in API output; state consumed; replayed / unknown state, denied consent and missing scopes refused; user role cannot read the token column; teachers 403; disconnect revokes at Google and blocks use. Classroom: browse, invalid coursework refused, import of 5 items → 2 imported (pages counted), disguised non-PDF and JPEG rejected by validation, 1 unmapped; re-import adds nothing. Forms: question-kind validation, import with trimmed register number, invalid register reported. Revoked access marks the connection in error and fails the job |
| Frontend | mapping table parsing; outcome messages, consent redirect, disconnect; Classroom source creation with table mapping; import result and re-import |

## External dependencies (not done)

- An institutional Google Cloud OAuth client (Internal Workspace app), `GOOGLE_CLIENT_ID`,
  `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `GOOGLE_POST_CONNECT_URL` and
  `TOKEN_ENCRYPTION_KEY` on Render. **Connecting a real Google account requires your approval.**
- Real Google API behaviour (quotas, Shared Drive files) is verified only against the mock.
