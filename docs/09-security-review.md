# 09 — Security review (OWASP ASVS 4.0.3, Level 2)

Date: 2026-11-29 · Scope: backend API, database (RLS, triggers), frontend SPA, background jobs,
integrations, as on `feature/phase-11-hardening`. Method: requirement-by-requirement review of
the ASVS L2 chapters against the code, with evidence from automated tests. This is a
self-review by the development team, **not** an independent penetration test (recommended
before production with real student data).

Legend: **Met** (implemented and tested) · **Partly** (gap noted) · **Open** (action needed) ·
**N/A**.

## V1 Architecture

| Item | Status | Evidence |
|---|---|---|
| Threat model, trust boundaries, data classification | Met | docs/06 §1, docs/01 |
| Authorization enforced server-side in three layers (route, service, RLS/triggers) | Met | docs/06 §3; authorization tests per phase (teacher isolation at API and database level) |
| No secrets in the frontend bundle | Met | `npm run check:bundle` in CI; publishable key only |
| Components with known vulnerabilities | Met | `pip-audit`: no known vulnerabilities; `npm audit`: 0 (2026-11-29) |

## V2 Authentication / V3 Session management

| Item | Status | Evidence |
|---|---|---|
| Delegated to Supabase Auth; invite-only (public sign-up disabled) | Met | Phase 1; docs/07 §6 |
| JWT verified (signature via JWKS, issuer, audience, expiry); inactive users blocked | Met | Phase 1 tests (tampering, expiry, audience, role escalation, inactive) |
| Password policy ≥ 10 characters (client) | Partly | Supabase dashboard minimum still default (S-1-2, owner action) |
| MFA for administrators | **Open** | Supabase TOTP to be enabled and enforced (`aal2`) before production (docs/07 §6 item 5) |
| Session refresh / sign-out; tokens not in URLs or logs | Met | Phase 1; logs record paths only |

## V4 Access control

| Item | Status | Evidence |
|---|---|---|
| Deny by default; role guards on every route | Met | `AdminUser` / `TeacherUser` dependencies; 403 tests per phase |
| Object-level checks (IDOR): teachers see only live assignments (404 otherwise) | Met | RLS + service checks; tests in Phases 4–8 |
| Submitted valuations and approved results immutable | Met | DB triggers + API 409; tests Phase 6 |
| AI cannot write marks | Met | static code test + integration count test (Phase 8) |
| Admin actions audited, audit append-only | Met | trigger + grants; test that admins cannot delete audit rows |

## V5 Validation, sanitization and encoding

| Item | Status | Evidence |
|---|---|---|
| Strict input schemas (Pydantic, `extra=forbid`, length and range limits) | Met | all request models |
| PDF upload validation (magic bytes, size, encryption, page count) | Met | Phase 3 tests (disguised, oversize, encrypted, corrupt, zero pages); same path for Google imports |
| Output encoding: React text rendering; no `dangerouslySetInnerHTML` | Met | audit viewer test renders HTML-looking values as text |
| CSV/XLSX formula injection | Met | `_safe_cell`; unit test |
| AI output treated as untrusted (schema-validated, length-limited, plain text) | Met | Phase 8 schema tests |

## V6 Stored cryptography

| Item | Status | Evidence |
|---|---|---|
| Google refresh tokens: AES-256-GCM, key from env, purpose-bound, never returned | Met | unit + integration tests; column not readable by the user role |
| Key management and rotation | Partly | rotation = new key + reconnect accounts (runbook); no key versioning beyond `v1` prefix |

## V7 Error handling and logging

| Item | Status | Evidence |
|---|---|---|
| Uniform error envelope, no stack traces to clients, request IDs | Met | `app/core/errors.py`; 429 also carries request ID |
| Security events logged (audit) | Met | docs/06 §9; Phase 11 audit viewer |

## V8 Data protection

| Item | Status | Evidence |
|---|---|---|
| Private buckets; 5-minute signed URLs; downloads audited | Met | Phases 3, 7 |
| `Cache-Control: no-store` on API responses and exports | Met | middleware; export headers |
| Minimal data to AI providers; hosted processing needs recorded approval | Met | Phase 8 tests |
| Retention | Partly | report + gated purge script; scheduling is an institutional decision |

## V9 Communications

| Item | Status | Evidence |
|---|---|---|
| TLS everywhere (Render, Cloudflare, Supabase); HSTS in staging/production | Met | middleware; `_headers` |
| Database connections with TLS | Met | `DATABASE_SSL=true` enforced outside development |

## V10 Malicious code / V12 Files and resources

| Item | Status | Evidence |
|---|---|---|
| Originals immutable; evaluated PDFs are new objects (`x-upsert: false`) | Met | hash tests Phases 3, 7, full workflow |
| Upload size and page caps; Drive downloads size- and MIME-checked | Met | Phases 3, 10 |
| PDF.js: XFA disabled, document never written back | Met | Phase 5 |

## V13 API / V14 Configuration

| Item | Status | Evidence |
|---|---|---|
| Rate limiting (120/min per session, 30/min signed URLs, 10/min AI, 10/min OAuth) | Met (single instance) | Phase 11 tests; multi-instance needs a shared store (runbook) |
| CORS allow-list, no credentials | Met | `CORS_ORIGINS`; 429s include CORS headers |
| Security headers on API and SPA; **CSP on the SPA** (S-0-1) | Met | build-generated `_headers`; Playwright suite runs under the CSP with a zero-violation check |
| OAuth: authorization code + PKCE (S256) + single-use server-side state | Met | Phase 10 tests (replay, unknown state, denied, missing scopes) |
| Dependency pinning and lockfiles; CI checks | Met | `uv.lock` (`uv lock --check`), `package-lock.json`, `npm ci` |
| Supabase Data API exposes `public` (S-0-2) | Partly | forced RLS + minimal grants; remove `public` from exposed schemas before production |

## Findings and actions

| ID | Finding | Severity | Action | Owner |
|---|---|---|---|---|
| S-0-1 | SPA had no CSP | Medium | **Fixed** (Phase 11) | — |
| S-11-1 | Admin MFA not enforced | High for production | Enable Supabase TOTP, then require `aal2` for admin routes | Account owner + dev |
| S-1-2 | Supabase password minimum default | Low | Set ≥ 10 in dashboard | Account owner |
| S-0-2 | `public` exposed by Data API | Low (RLS forced) | Remove from exposed schemas | Account owner |
| S-11-2 | Rate limits per instance | Low | Shared store (e.g. Redis) when running several API instances | Dev, at scale-out |
| S-11-3 | No independent penetration test | Medium | Commission before real student data | Institution |
