# Phase 1 Report — Authentication, roles, teacher management, audit base

Date: 2026-11-29 · Branch: `feature/phase-1-auth` · Status: **implemented and tested locally;
not merged, not deployed** (both require approval)

Scope: docs/05 Phase 1. Decisions that differ from the design documents are recorded in
[ADR 0001](../adr/0001-phase-1-authentication-decisions.md).

## Delivered

| Area | Result |
|---|---|
| Database (`0002`) | `profiles`, `audit_logs`, `app_settings`; RLS enabled **and forced** on all three; nothing granted to `anon`; minimal column-level grants to `authenticated`; policies: admin all, teacher own row only; trigger blocks non-admins from changing role, activation, email, department, employee code; `audit_logs` append-only (UPDATE/DELETE/TRUNCATE blocked, even for the owner) and written only via `app.write_audit()`, which takes the actor from the JWT for untrusted callers |
| Token verification | Supabase JWKS (ES256/RS256/EdDSA; cached; refetch on unknown `kid` rate-limited to once per 30 s); optional legacy HS256; `exp`, `iat`, `iss`, `aud=authenticated`, UUID `sub` and `role=authenticated` required; `alg: none` and algorithm confusion rejected |
| Backend auth | `get_current_user` loads the role from `profiles` on every request (never from token metadata); no profile or inactive → 403; user-scoped transactions run as `authenticated` with `request.jwt.claims`, so RLS applies to the API's own queries; `require_admin` / `require_teacher` guards |
| Endpoints | `GET/PATCH /me`; `GET/POST /teachers`, `GET/PATCH /teachers/{id}`, `POST /teachers/{id}:deactivate`, `:activate`, `:resend-invite`, `POST /teachers/import` (CSV, dry run by default) |
| Audit | Same-transaction audit rows for profile update, teacher invite/update/activate/deactivate/resend/import, bootstrap, and session start (first request after 8 h) with request id, IP and user agent |
| Bootstrap | `backend/scripts/create_admin.py`: invite-only, typed confirmation, refuses if an active admin exists, `--dry-run`, compensation on failure, audited |
| Frontend | Sign-in, forgot password, set password (invite and recovery links, expired-link message), session persistence and automatic refresh, API client that attaches the token and refreshes once on 401, role-based routing (`/admin/*`, `/teacher/*`), admin and teacher shells with role-specific menus, account page (name, phone, password), admin dashboard with live teacher counts and system status, teachers page (search, status filter, sort, pagination, invite, edit, deactivate/activate with confirmation, resend invite, CSV import with preview) |
| UI primitives | Accessible modal (focus trap, Escape, focus return), confirm dialog, toasts (`aria-live`), alerts, buttons, fields with error association, pagination, empty states |
| CI | Backend CI applies Supabase auth stand-ins to the disposable test database before tests; frontend CI builds with placeholder Supabase values |

## Test results (local, 2026-11-29)

Backend — disposable PostgreSQL (pgserver) with Supabase stand-ins
(`backend/tests/support/supabase_stubs.sql`):

```
143 passed in 19.86s
ruff check: All checks passed · ruff format: 49 files already formatted
mypy --strict (app, scripts, tests): no issues in 50 source files
```

| Group | Covered |
|---|---|
| Token verification (unit) | valid token; expired; wrong audience; wrong issuer; `role` anon / service_role; non-UUID `sub`; missing `exp`/`sub`/`iat`; unknown `kid`; foreign signing key; tampered payload (impersonation); `alg: none`; HS256 without a configured secret; HS256 with a configured secret; algorithm confusion; malformed tokens; JWKS caching; no JWKS hammering on random `kid`s |
| API authentication | missing / malformed headers (401 + `WWW-Authenticate`); expired, wrong audience, foreign key (401); valid login without profile (403); deactivated user (403); role taken from profile even when token metadata claims admin |
| Role guards | every admin endpoint × teacher (403, no Auth Admin call) and × anonymous (401) |
| `/me` | read; update name/phone with audit; rejection of `role`, `is_active`, `email`, `department`, empty name, invalid phone |
| Teachers | invite with normalisation, redirect URL and audit (actor, role, request id); duplicate email (no invite sent); duplicate employee code; compensation deletes the login when the profile insert fails; input validation; 503 `NOT_CONFIGURED` without the secret key; list filter/search/sort/pagination, admins excluded, unsupported sort, `LIKE` wildcards escaped; get/update with audit; admin profiles unreachable through teacher endpoints; deactivate blocks a still-valid token immediately and activate restores; failed ban reported while the database change stands; resend invite (unconfirmed → invite, confirmed → password reset; inactive refused); CSV dry run and real import with per-row results; CSV rejections (content type, header, unknown columns, empty, encoding, size); real-import cap |
| RLS (SQL as `authenticated` / `anon`) | teacher sees only own profile; admin sees all; teacher cannot change role / activation / department / employee code (trigger) or email / last login / id (no grant); teacher can rename self but not others; teacher cannot insert profiles; inactive admin loses admin rights in the database; `anon` has no access to any table; audit visibility admin-only; audit actor cannot be spoofed; audit insert/update/delete/truncate denied, owner stopped by triggers; anonymous and identity-less audit writes refused; settings admin-only; settings key format; `app` internals hidden |
| Migrations | upgrade → downgrade → upgrade round trip at head `0002`; `check_rls` passes and detects an unprotected table |
| Bootstrap | creates admin with audit and redirect; refuses when an admin exists; dry run changes nothing; input validation |

Frontend:

```
vitest: 56 passed (8 files) · tsc -b: ok · oxlint --deny-warnings: 0 warnings
vite build: ok — main chunk 160 kB gzip; signed-in pages lazy-loaded
check-bundle-secrets: no Supabase secret key material · npm audit (prod): 0 vulnerabilities
```

| Group | Covered |
|---|---|
| Environment | Supabase URL and publishable key required; secret keys refused (new-style and legacy service_role JWT); http only for localhost |
| API client | token attached; no header when signed out; one refresh + retry on 401; sign-out after a second 401 or failed refresh; no refresh on 403 |
| Route guards | signed-out → login with return path; loading state; teacher refused from admin area; admin allowed; `/` routes by role; no-account / deactivated message with sign-out; retry on transient errors |
| Login | required fields; error display; return to requested page; external / protocol-relative redirect targets ignored (open-redirect protection); refused account; expired session notice |
| Passwords and links | length and composition policy; mismatch; expired invite link message |
| Teachers page | list with status badges; empty state; debounced search; client validation before API; invite success; server field errors mapped to inputs; deactivate only after confirmation; failed login-service sync shown; API error display |

Browser smoke test (built bundle, headless Microsoft Edge, no session): `/admin`,
`/admin/teachers` and `/teacher` show the sign-in page; `/forgot-password` and
`/auth/set-password` render; an expired invite link shows the expiry message; unknown paths
show "Page not found".

## Security review (Phase 1 scope)

| Item | Result |
|---|---|
| Role escalation via API body | Blocked: `extra="forbid"` schemas; `/me` accepts only name and phone |
| Role escalation via Data API / SQL | Blocked: column grants + guard trigger + forced RLS (tests) |
| Roles from token metadata | Ignored; role read from `profiles` each request (test) |
| Cross-user profile access | Teacher endpoints are admin-only; RLS limits teachers to their own row; admin profiles not reachable through `/teachers/{id}` |
| Stale access after deactivation | Next request 403 (database flag) plus Supabase ban to stop refresh |
| Audit integrity | Append-only at grant, policy and trigger level; actor from JWT; no direct insert grant |
| Secrets | Supabase secret key only in the backend environment; frontend refuses secret keys; bundle scan clean; nothing secret logged (auth admin errors logged by status and message only) |
| Open redirect after login | Only same-app paths accepted (test) |
| Account enumeration | Forgot-password shows the same message whether or not the address exists |
| Bug found and fixed | `SECURITY DEFINER` functions saw `current_user = postgres`, so the escalation guard and audit anti-spoofing were inactive in the first draft. Found by the RLS tests; fixed with `app.caller_is_untrusted()` before any commit (ADR 0001 §2) |

Open (tracked): frontend Content-Security-Policy (S-0-1, needs per-environment origins in
`_headers`, planned for Phase 11 with a build-time generated header file); Supabase password
minimum length should be raised to ≥ 10 in the dashboard to match the client policy.

## Exit criterion and what is not yet demonstrated

**Exit (docs/05): "admin invites teacher; teacher logs in and sees only the teacher area."**

Demonstrated locally with automated tests against a disposable database and a fake Auth
Admin API. **Not yet demonstrated end-to-end on the live development deployment**, because
that needs the approval-gated steps below (secret key on Render, first real admin account,
real invitation email).

## Deployment steps (each requires approval) — in this order

1. **Cloudflare Pages** (Production env vars) — *before merging*, otherwise the new frontend
   refuses to start: `VITE_SUPABASE_URL=https://<ref>.supabase.co`,
   `VITE_SUPABASE_PUBLISHABLE_KEY=<publishable key>`.
2. **Render** env vars: `SUPABASE_SECRET_KEY` (secret key, backend only),
   `AUTH_REDIRECT_URL=https://papermark-dev.pages.dev/auth/set-password`.
3. **Merge** the PR into `main` (Render and Pages deploy automatically after checks pass).
4. **GitHub Actions → migrate → development** to apply `0002` (also runs the RLS guard).
5. **Bootstrap the first admin** (real account): `uv run python -m scripts.create_admin
   --email <admin email> --full-name "<name>"` from a trusted machine with the development
   `.env` (dry run first).
6. Verify: admin signs in, invites a synthetic teacher, teacher accepts the invite, signs in
   and sees only the teacher area; `scripts/verify_deploy.sh` still passes.

Recommended alongside: institutional SMTP for Supabase Auth (the built-in sender allows only a
few emails per hour, which will limit invitations); password minimum length ≥ 10.

## Limitations

- Teacher workload summary on `GET /teachers/{id}` arrives with assignments in Phase 4.
- MFA (TOTP) for admins is planned for Phase 11 (docs/06 §2).
- The admin dashboard shows teacher statistics only; exam, script and evaluation statistics are
  added as those modules land (no placeholder numbers are shown).
