# ADR 0001 — Phase 1 authentication implementation decisions

Date: 2026-11-29 · Status: proposed (part of the Phase 1 pull request) · Phase: 1

Small, deliberate differences between the approved design documents and the Phase 1
implementation. None changes the architecture: Supabase Auth for identity, FastAPI as the
only data path, roles in `profiles`, RLS as the last line of defence.

## 1. Profile creation: backend inserts the profile after the Admin API invite

**Docs (02 §4.1):** "A trigger on `auth.users` insert creates the profile only when the
backend invite flow has pre-registered it."

**Implemented:** the backend calls the Auth Admin API `invite`, receives the new user id and
inserts the `profiles` row (with an audit row) itself. If that insert fails, the new auth
user is deleted again (compensation). No trigger is installed on `auth.users`.

**Why:** `profiles.id` references `auth.users(id)`, so a profile cannot be "pre-registered"
before the auth user exists; a pre-registration table plus a trigger on a Supabase-owned
table adds moving parts for the same result. Safety is unchanged: public sign-up is
disabled, and a login without a profile gets 403 from every endpoint.

## 2. RLS helper named `app.current_user_role()`, plus `app.caller_is_untrusted()`

**Docs (02 §5):** `app.current_role()`.

**Implemented:** `app.current_user_role()` (`current_role` is a reserved SQL keyword) and a
new helper `app.caller_is_untrusted()`.

**Why the new helper:** inside a `SECURITY DEFINER` function `current_user` is the function
owner, so a check like `current_user = 'authenticated'` never matches. A test caught this
before release. The caller is identified by the `role` setting (`SET LOCAL ROLE`, used by
both the backend and Supabase's Data API) and the login role instead.

## 3. Frontend uses `@supabase/auth-js` instead of the full `@supabase/supabase-js`

**Docs (01 §3):** `@supabase/supabase-js` with the publishable key, used solely for sign-in,
refresh and password reset.

**Implemented:** `@supabase/auth-js` (the same package supabase-js uses internally, same
version), with supabase-js's storage key.

**Why:** the browser must not query tables, so the PostgREST, Realtime and Storage clients
were dead weight: the main bundle drops from 193 kB to 160 kB gzipped. Behaviour and
security model are identical.

## 4. Role read on every request (no 60 s cache)

**Docs (06 §2):** "Role is read from `profiles.role` on each request (short in-process cache
≤ 60 s)."

**Implemented:** no cache; one primary-key lookup per request.

**Why:** deactivation and role changes take effect on the very next request, and the lookup
is cheap. A cache can be added later if measurements justify it.

## 5. Bootstrap script location

**Docs (04):** `scripts/create_admin.py` at the repository root.

**Implemented:** `backend/scripts/create_admin.py`, run as `uv run python -m
scripts.create_admin` (like `scripts.check_rls`), because it reuses the backend's settings,
models and audit writer.

## 6. Expected auth failures returned as values in the frontend auth client

`authClient.signIn`, `updatePassword` and `requestPasswordReset` return a user-facing error
message (or `null`) instead of throwing. Expected failures (wrong password, rate limit) are
not exceptional, and UI handlers become simpler.

## 7. CSV import limits

Validation (dry run) accepts up to 500 rows; a real import invites at most 100 teachers per
request. Each invite sends an email through Supabase Auth; this keeps one request inside the
client's 90 s timeout and the mail provider's rate limits. Larger imports are split into
several files.
