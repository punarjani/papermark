# Phase 0 Report — Foundations

Date: 2026-11-21 · Updated 2026-11-29 · Status: **Phase 0 complete**. Development
deployment live and verified (Render API + Cloudflare Pages frontend + Supabase dev); see
"Phase 0 completion status"

## Delivered

| Area | Result |
|---|---|
| Repository | Git (`main`), `.gitignore` blocking env files, keys, PDFs, spreadsheets, dumps; `.gitattributes`; `.editorconfig` |
| Backend | FastAPI app factory, pydantic-settings config with production validation, JSON logging, request IDs, security headers, CORS allow-list, uniform error envelope, `GET /api/v1/health`, `GET /api/v1/health/ready` |
| Database | Async SQLAlchemy engine (lazy, SSL), Alembic (async env, version table in private `app` schema), migration `0001` (20 enum types, `app.set_updated_at`, `app.forbid_mutation`), `scripts/check_rls.py` |
| Frontend | Vite 8 + React 19 + TS (strict) + Tailwind 4 + React Router + TanStack Query + Axios; env validation that rejects Supabase secret keys; API client with error-envelope parsing; layout, route error boundary; live System Status page |
| CI | `backend-ci`, `frontend-ci`, `repo-guard` (gitleaks + forbidden files), `ai-deps`, `migrate` (manual, per environment) |
| Deployment config | `render.yaml` (free plan = dev/pilot), `frontend/vercel.json`, `frontend/public/_headers` (Cloudflare Pages) |
| Docs | Architecture rev 2 with review decisions; schema rev 2 with valuation, moderation, discrepancies, final results, mark history; API rev 2 with review/approval endpoints; deployment rev 2; development setup guide |

## Dependency verification

- Python 3.12.13 installed through uv; `requires-python = ">=3.12,<3.13"`.
- `uv.lock` resolves 100 packages, including the optional `ai` group.
- **PaddleOCR:** `paddlepaddle 3.2.2` + `paddleocr 3.3.3` + `pymupdf 2.1` installed on Windows
  (Python 3.12, CPU). `import`, `paddle.utils.run_check()` ("PaddlePaddle works well on 1 CPU")
  and `from paddleocr import PaddleOCR` all passed. The lock has cp312 wheels for Linux x86_64,
  Windows and macOS arm64. Linux is checked by the `ai-deps` workflow.
- Not yet verified: running OCR on a real page (needs a model download) and the CUDA build.
  Both are Phase 8 work.

## Test results (local)

Backend (`uv run python -m pytest -q`, with disposable PostgreSQL 16 via `pgserver`):

```
25 passed in 15.09s
ruff check: All checks passed · ruff format: 23 files already formatted · mypy --strict: no issues in 21 files
```

Covered: health/readiness (not configured, unreachable without leaking credentials, ready);
security headers; HSTS only in deployed envs; request-ID generation, echo and sanitising;
404 envelope; 500 without leaking exception text; CORS allow/deny; docs hidden in production;
config validation (DB URL normalisation, secret masking, production CORS/SSL rules);
Alembic upgrade → downgrade → upgrade round trip; version table not in `public`; RLS guard
passes on the migrated schema and detects an unprotected table.

Frontend:

```
oxlint: 0 warnings · tsc -b: ok · vitest: 9 passed (2 files) · vite build: ok (134 kB gzip JS)
npm audit (prod): 0 vulnerabilities
```

Live smoke test: `uvicorn` against PostgreSQL → `/health` 200, `/health/ready` 200
`{"database":"ok"}`, OpenAPI served in development.

## Development deployment (2026-11-29)

### URLs

| Component | URL | Status |
|---|---|---|
| API (Render Web Service `papermark-api-dev`, Free, Singapore) | https://papermark-api-dev.onrender.com | live, verified |
| Frontend (Cloudflare Pages `papermark-dev`, Git-connected to `main`) | https://papermark-dev.pages.dev | live, verified |
| Database | Supabase dev project, `ap-southeast-1`, Supavisor session pooler (port 5432, SSL) | healthy, verified |

Repository `punarjani/papermark` (public), branch `main`, commit `ee30d09` deployed.

### Supabase dev project checks (read-only)

The project had paused after 7 idle days (hostname NXDOMAIN, pooler
`tenant/user … not found`). It was restored from the dashboard. No replacement project was
created. After the restore:

| Check | Result |
|---|---|
| DNS / Session Pooler connection with `backend/.env` | OK, PostgreSQL 17.12 |
| `python -m alembic current` | `0001 (head)` |
| Schemas / types | `app` schema with `alembic_version`, `set_updated_at`, `forbid_mutation`; 20 enum types in `public`; no `anon`/`authenticated`/`service_role` USAGE on `app` |
| RLS guard (`scripts.check_rls`) | `Checked 0 table(s) in public.`, exit 0 |
| Storage | 0 buckets, 0 storage policies (no public buckets) |
| Auth | 0 users; email provider enabled (only provider); confirmations required; **public sign-up disabled** (`disable_signup: true`, set in the dashboard) |
| Data API | enabled; exposed schemas `public` only (`app` and `graphql_public` rejected with `PGRST106`) |
| New-table exposure | default privileges on `public` give `anon`/`authenticated` no SELECT/INSERT/UPDATE/DELETE on new tables |

GitHub: Environment `development` holds secret `DATABASE_URL` (checked by name only). The
last `migrate` run on `ee30d09` succeeded (Current revision, Upgrade, RLS guard). It was not
re-run because the database is already at head. Latest `backend-ci`, `frontend-ci` and
`repo-guard` runs are green.

### Render: root cause of the failed deploys

Build succeeded; startup failed with

```
Invalid deployed configuration: DATABASE_URL is required; CORS_ORIGINS must list the frontend origin(s)
```

`render.yaml` declares `DATABASE_URL`, `CORS_ORIGINS` and the `SUPABASE_*` values as
`sync: false`, so Render does not take them from the Blueprint; they were left unset when
the Blueprint was applied. With `ENVIRONMENT=staging` the settings validator
(`app/config.py`, `_validate_deployed`) correctly refuses to start. The validation was not
changed.

Note: the first service (`srv-dc0vbjjl550s73csoorg`, deploy failed 2026-11-21) no longer
exists. The Blueprint now manages exactly one service, `srv-dc5untou01pc73ako7m0`.

### Render: configuration applied (via Render API, values not recorded)

| Variable | Value |
|---|---|
| `DATABASE_URL` | dev project **session pooler** URI from the local `backend/.env` (secret; host `aws-1-ap-southeast-1.pooler.supabase.com:5432`) |
| `CORS_ORIGINS` | `https://papermark-dev.pages.dev` (update if Pages assigns a different URL) |
| `SUPABASE_URL` | `https://<dev-project-ref>.supabase.co` |
| `SUPABASE_JWT_ISSUER` | `https://<dev-project-ref>.supabase.co/auth/v1` |
| `SUPABASE_JWKS_URL` | `https://<dev-project-ref>.supabase.co/auth/v1/.well-known/jwks.json` |
| `SUPABASE_SECRET_KEY` | blank (not used in Phase 0) |
| From `render.yaml` (unchanged) | `PYTHON_VERSION=3.12.13`, `ENVIRONMENT=staging`, `LOG_LEVEL=INFO`, `DATABASE_SSL=true`, `RUN_JOBS_IN_PROCESS=true`, `AI_PROVIDER=none` |

Before applying, the exact configuration was rehearsed locally in staging mode against the
dev database (startup, health, readiness, headers, CORS all as expected).

### Render: deployment result

Deploy `dep-dc5uta15efls7393jr3g` (manual, commit `ee30d09`): build → `live` in about one
minute. Startup log: `Application startup complete`, no configuration errors. Harmless
warning from uv: `VIRTUAL_ENV=… does not match the project environment path .venv and will
be ignored`.

### Verification (`scripts/verify_deploy.sh`, backend section)

```
PASS  GET /api/v1/health returns 200            {"status":"ok","service":"papermark-api","version":"0.1.0"}
PASS  health body status=ok
PASS  X-Request-ID header present
PASS  X-Content-Type-Options: nosniff
PASS  HSTS header present on API                max-age=63072000; includeSubDomains
PASS  GET /api/v1/health/ready returns 200      {"status":"ready","checks":{"database":"ok"}}
PASS  readiness database=ok
PASS  API docs hidden (/api/v1/docs 404)
PASS  OpenAPI schema hidden (/api/v1/openapi.json 404)
PASS  unknown route returns 404
PASS  error envelope has code, message, request_id
PASS  CORS allows https://papermark-dev.pages.dev
PASS  CORS rejects https://evil.example
```

Also present on the API: `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`.

### Frontend–backend integration (2026-11-29)

The Cloudflare Pages project `papermark-dev` was created from the dashboard with the Git
integration (production branch `main`, root `frontend`, build `npm run build`, output
`dist`). The integration is confirmed by the `Cloudflare Pages` check run
(`cloudflare-workers-and-pages` app, success) on `main`. Its settings were not read through
the Cloudflare API (no API token on this machine); the build output was verified instead.

CORS: the backend uses Starlette `CORSMiddleware` with an explicit allow-list from
`CORS_ORIGINS`, `allow_credentials=False` (bearer tokens, not cookies), methods
GET/POST/PUT/PATCH/DELETE/OPTIONS, request headers `Authorization`, `Content-Type`,
`If-Match`, `Idempotency-Key`, `X-Request-ID`, exposed headers `X-Request-ID`, `ETag`. On the
Render service `CORS_ORIGINS` is exactly `https://papermark-dev.pages.dev` (single origin, no
wildcard), which matches the live Pages URL. **No configuration change and no redeploy were
needed.**

Frontend API configuration: `src/lib/env.ts` reads `VITE_API_BASE_URL` (build-time, absolute
URL required); `src/lib/api.ts` creates the Axios client with that base URL, `Accept:
application/json` and a 90 s timeout for Render cold starts. The deployed bundle contains
`https://papermark-api-dev.onrender.com/api/v1`. `VITE_SUPABASE_URL` and
`VITE_SUPABASE_PUBLISHABLE_KEY` are not set on Pages (optional in Phase 0, required in
Phase 1); the bundle contains no Supabase URL or key.

Browser path: the System Status page sends plain `GET` requests with only `Accept`, which are
CORS simple requests (no preflight). Verified on the live API:

| Request | Result |
|---|---|
| GET `/health`, `/health/ready`, `/does-not-exist` with `Origin: https://papermark-dev.pages.dev` | `Access-Control-Allow-Origin: https://papermark-dev.pages.dev`, `Access-Control-Expose-Headers: X-Request-ID, ETag`, `Vary: Origin` (also on the 404) |
| Same requests from `https://evil.example` | no `Access-Control-Allow-Origin` |
| Same requests from a Pages preview origin (`<hash>.papermark-dev.pages.dev`) | no `Access-Control-Allow-Origin` (by design) |
| Preflight from the Pages origin with `authorization, content-type, x-request-id` | 200, origin allowed, max-age 600 |
| Preflight from `https://evil.example` | 400 `Disallowed CORS origin` |
| Live page rendered in headless Microsoft Edge (`--dump-dom`) | "System status · API **Online (v0.1.0)** · Database **Connected**" |

### Full verification (`scripts/verify_deploy.sh https://papermark-api-dev.onrender.com https://papermark-dev.pages.dev`)

```
Result: 30 passed, 0 failed
```

The 13 backend checks above, plus: preflight allows `Authorization`/`Content-Type`/
`X-Request-ID`; CORS header on the actual GET and on a 404 response; `X-Request-ID` exposed;
no CORS header on an actual GET from `https://evil.example`; Pages preview origin rejected;
frontend `/` 200 with app shell; `X-Content-Type-Options`, `X-Frame-Options`,
`Referrer-Policy`, `Strict-Transport-Security` from `frontend/public/_headers`; SPA deep link
200; bundle contains the Render API URL; no localhost API URL; no Supabase secret key
material (`check-bundle-secrets.mjs`).

`scripts/verify_deploy.sh` is new in this update. It implements the checklist in
docs/07 §7 Step 7 plus the browser-path CORS checks, sends only GET/OPTIONS requests,
retries the health check for Render cold starts, and downloads lazy-loaded chunks before
scanning the bundle.

### Render Free limitations (development only)

- Sleeps after ~15 min idle; the next request waits for a cold start (up to about a minute).
- 512 MB RAM, single instance, no background workers, no pre-deploy command (migrations run
  through the `migrate` workflow), monthly free instance-hour quota.
- Supabase Free alongside it: pauses after 7 idle days (this happened once, see above), no
  backups, 500 MB database, 1 GB storage.

### Supabase Authentication verification (2026-11-29)

No Supabase access token is available on this machine, so the Management API (which returns
`site_url` and `uri_allow_list`) was not used. Evidence comes from the public Auth endpoints
with the publishable key. No user was created and no email was sent.

**URL configuration.** `GET /auth/v1/verify?type=signup&token=<deliberately invalid>`
always fails, and Auth then redirects (303) to `redirect_to` if it is allowed, otherwise to
the Site URL:

| `redirect_to` | Redirected to |
|---|---|
| (none) | `https://papermark-dev.pages.dev#error=access_denied&error_code=otp_expired…` |
| `https://papermark-dev.pages.dev/auth/callback` | `https://papermark-dev.pages.dev/auth/callback` |
| `https://papermark-dev.pages.dev/a/b/c?x=1` | `https://papermark-dev.pages.dev/a/b/c?x=1` |
| `https://evil.example/steal` | Site URL (rejected) |
| `https://abc123.papermark-dev.pages.dev/x` (Pages preview) | Site URL (rejected) |
| `http://localhost:5173/x` | Site URL (rejected) |

- Site URL = `https://papermark-dev.pages.dev`: **verified** (saved; it is the fallback).
- Deep links on the production origin are accepted; foreign, preview and localhost origins are
  rejected: **verified**.
- The saved redirect entry `https://papermark-dev.pages.dev/**`: **confirmed by the project
  owner in the dashboard** (Authentication → URL Configuration, after reload). It cannot be
  proven from outside: Supabase Auth also accepts any `redirect_to` on the same host as the
  Site URL, so the results above would be identical without the entry. API alternative
  (requires a Supabase access token): `GET /v1/projects/<ref>/config/auth` →
  `uri_allow_list`.

**Security settings** (`GET /auth/v1/settings`):

| Setting | Value |
|---|---|
| Public sign-up | disabled (`disable_signup: true`) |
| Email provider | enabled |
| Email confirmation | required (`mailer_autoconfirm: false`) |
| Phone provider / phone auto-confirm | disabled / false |
| Anonymous sign-ins | disabled |
| OAuth providers (Google, GitHub, Azure, Apple, …, 24 checked) | all disabled |
| SAML SSO / passkeys | disabled / disabled |
| Users | 0 (`auth.users`, read-only count earlier today) |

Nothing was weakened. MFA (TOTP) and institutional SMTP remain Phase 1/11 items
(docs/07 §6).

### Frontend Supabase integration status

- **Authentication is not implemented in Phase 0** (by design, docs/07 §6.1).
  `@supabase/supabase-js` is a dependency but is not imported anywhere in `src/`. The
  deployed bundle contains no Supabase client code (`GoTrueClient`: 0 occurrences).
- Expected variables (`src/lib/env.ts`): `VITE_API_BASE_URL` (**required**; the app throws
  at startup without it), `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`
  (**optional** in Phase 0, required in Phase 1). `env.ts` refuses a key containing
  `sb_secret_` or a `service_role` JWT.
- Cloudflare Pages: the Supabase variables are **not set**. The Pages settings could not be
  read (no Cloudflare token), but `env.ts` references both variables, so Vite would embed
  them if they were set; the deployed bundle contains 0 `*.supabase.co` URLs and 0
  `sb_publishable_` keys. This is expected for Phase 0.
- Secret scan of the deployed bundle: 0 `sb_secret_` keys, 0 JWT-shaped strings,
  `check-bundle-secrets.mjs` clean.

### Live integration re-check (2026-11-29, after the Auth URL change)

`scripts/verify_deploy.sh https://papermark-api-dev.onrender.com https://papermark-dev.pages.dev`:
**30 passed, 0 failed** (same checks as above).

## Phase 0 completion status

| Area | Status |
|---|---|
| Repository, CI (`backend-ci`, `frontend-ci`, `repo-guard`, `migrate`), Cloudflare Pages check | green |
| Supabase dev database (migration `0001`, RLS guard, no public buckets, Data API `public` only) | verified |
| Supabase Auth security (sign-up off, email only, confirmation required) | verified |
| Supabase Site URL | verified |
| Supabase redirect entry `/**` | confirmed in the dashboard by the project owner |
| Render API `papermark-api-dev` (staging validation, health, readiness, CORS, headers) | verified |
| Cloudflare Pages `papermark-dev` (Git-connected, headers, SPA fallback, API URL, no secrets) | verified |
| Frontend ↔ API ↔ database (live System Status page) | verified: API Online, Database Connected |
| Authentication in the app | not in scope for Phase 0 (Phase 1) |

## Remaining items and limitations

1. **Render Blueprint status** shows `error` from its last sync (2026-11-29 09:11, state
   `error`, deploy `update_failed`), which ran before the environment variables were set.
   The service it manages is live and unaffected. Render syncs a Blueprint automatically
   only when `render.yaml` changes, so the documentation push (`93664c9`) did not re-sync it.
   It clears on the next manual sync (Render → Blueprints → `papermark` → Manual Sync) or the
   next `render.yaml` change. `sync: false` values are not overwritten by a sync.
2. **Unexpected Cloudflare Workers project.** Commit `93664c9` also received a
   `Workers Builds: papermark` check (success) from a Cloudflare **Workers** project
   connected to this repository, in addition to the Pages project `papermark-dev`. It is
   not part of the architecture. Review it in the Cloudflare dashboard (Workers & Pages) and
   delete it or disconnect its Git integration if it was created by mistake.
3. **Not verified through the Cloudflare API:** Pages build settings and `NODE_VERSION`
   (no Cloudflare token). The successful build and the bundle contents show the settings
   that matter are correct.
4. Free-tier limits (development only): Render sleeps after ~15 min idle (cold start up to
   about a minute); Supabase Free pauses after 7 idle days (happened once during this phase)
   and has no backups.
5. **Recommendation for Phase 1** (no change made): add a `Content-Security-Policy` to
   `frontend/public/_headers` with `connect-src` limited to the API and Supabase origins;
   set `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` on Pages when sign-in is
   implemented.

## Remaining production requirements (not Phase 0)

Separate staging and production Supabase projects; Supabase Pro (backups) before any real
student data; Render Starter+ with the worker service and `preDeployCommand`; institutional
SMTP; MFA for admins; required reviewers on the `production` GitHub Environment.

## Known local environment issues

- Windows Smart App Control blocks `pytest.exe` and SQLAlchemy's Cython DLL. Workaround is
  documented in docs/development-setup.md. CI and production are not affected.
- Docker is not used.

## Not in Phase 0 (by design)

Authentication, tables beyond enums, storage buckets, and every business feature start in
Phase 1+. The System Status page is a real API integration, not a mockup. It is replaced by
the login screen in Phase 1.
