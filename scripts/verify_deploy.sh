#!/usr/bin/env bash
# Post-deployment verification for the PaperMark development deployment.
# Implements the checklist in docs/07-deployment-architecture.md section 7, Step 7.
#
# Usage: scripts/verify_deploy.sh <api-origin> <frontend-origin>
#   e.g. scripts/verify_deploy.sh https://papermark-api-dev.onrender.com https://papermark-dev.pages.dev
#
# Read-only: sends GET and OPTIONS requests only. Needs bash, curl, python3 (or python), node.
# Exit code 0 only when every check passes.
set -uo pipefail

API="${1:?usage: verify_deploy.sh <api-origin> <frontend-origin>}"
WEB="${2:?usage: verify_deploy.sh <api-origin> <frontend-origin>}"
API="${API%/}"
WEB="${WEB%/}"
BAD_ORIGIN="https://evil.example"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Pick an interpreter that runs (Windows may have a non-working python3 Store alias).
PY=""
for c in python3 python; do
  if "$c" -c "" >/dev/null 2>&1; then PY="$c"; break; fi
done
[ -n "$PY" ] || { echo "python3 or python is required" >&2; exit 2; }
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

PASS=0
FAIL=0
ok()   { echo "PASS  $1"; PASS=$((PASS + 1)); }
bad()  { echo "FAIL  $1"; FAIL=$((FAIL + 1)); }
check() { if [ "$2" = "0" ]; then ok "$1"; else bad "$1${3:+ ($3)}"; fi; }

# GET with headers saved; up to 120 s to survive a Render Free cold start.
fetch() { # url name [extra curl args...]
  local url="$1" name="$2"; shift 2
  curl -s -m 120 -D "$TMP/$name.h" -o "$TMP/$name.b" -w '%{http_code}' "$@" "$url"
}
hdr() { grep -i "^$2:" "$TMP/$1.h" | head -1 | cut -d: -f2- | tr -d '\r' | sed 's/^ *//'; }
# Body is piped on stdin so a native Windows Python works with Git Bash temp paths.
json() { "$PY" -c "import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$2" <"$TMP/$1.b" 2>/dev/null; }

echo "API:      $API"
echo "Frontend: $WEB"
echo

# --- Backend ---------------------------------------------------------------
echo "Waking API (Render Free may take up to a minute)..."
# A cold start can answer 502/503 from the proxy before the app is up: retry a few times.
for attempt in 1 2 3 4; do
  code=$(fetch "$API/api/v1/health" health)
  [ "$code" = 200 ] && break
  echo "  health attempt $attempt: HTTP $code"
  [ "$attempt" -lt 4 ] && sleep 15
done
check "GET /api/v1/health returns 200" "$([ "$code" = 200 ] && echo 0)" "got $code"
check "health body status=ok" "$([ "$(json health "d['status']")" = ok ] && echo 0)"
check "X-Request-ID header present" "$([ -n "$(hdr health x-request-id)" ] && echo 0)"
check "X-Content-Type-Options: nosniff" "$([ "$(hdr health x-content-type-options)" = nosniff ] && echo 0)"
check "HSTS header present on API" "$(hdr health strict-transport-security | grep -q max-age && echo 0)"

code=$(fetch "$API/api/v1/health/ready" ready)
check "GET /api/v1/health/ready returns 200" "$([ "$code" = 200 ] && echo 0)" "got $code"
check "readiness database=ok" "$([ "$(json ready "d['checks']['database']")" = ok ] && echo 0)" \
  "got $(json ready "d.get('checks')")"

code=$(fetch "$API/api/v1/docs" docs)
check "API docs hidden (/api/v1/docs 404)" "$([ "$code" = 404 ] && echo 0)" "got $code"
code=$(fetch "$API/api/v1/openapi.json" openapi)
check "OpenAPI schema hidden (/api/v1/openapi.json 404)" "$([ "$code" = 404 ] && echo 0)" "got $code"

code=$(fetch "$API/api/v1/does-not-exist" nope)
check "unknown route returns 404" "$([ "$code" = 404 ] && echo 0)" "got $code"
check "error envelope has code, message, request_id" \
  "$([ "$(json nope "all(k in d['error'] for k in ('code','message','details','request_id'))")" = True ] && echo 0)"

# --- CORS ------------------------------------------------------------------
preflight() { # origin name
  fetch "$API/api/v1/health" "$2" -X OPTIONS -H "Origin: $1" -H "Access-Control-Request-Method: GET" >/dev/null
}
preflight "$WEB" cors_ok
check "CORS allows $WEB" "$([ "$(hdr cors_ok access-control-allow-origin)" = "$WEB" ] && echo 0)" \
  "allow-origin='$(hdr cors_ok access-control-allow-origin)'"
preflight "$BAD_ORIGIN" cors_bad
check "CORS rejects $BAD_ORIGIN" "$([ -z "$(hdr cors_bad access-control-allow-origin)" ] && echo 0)" \
  "allow-origin='$(hdr cors_bad access-control-allow-origin)'"
# Preflight for the headers later phases send (bearer token, JSON body, request ID).
fetch "$API/api/v1/health" cors_hdrs -X OPTIONS -H "Origin: $WEB" -H "Access-Control-Request-Method: POST" \
  -H "Access-Control-Request-Headers: authorization,content-type,x-request-id" >/dev/null
check "CORS preflight allows Authorization/Content-Type/X-Request-ID" \
  "$([ "$(hdr cors_hdrs access-control-allow-origin)" = "$WEB" ] && echo 0)"
# The browser's GET with only Accept is a simple request (no preflight): the real response
# must carry the header, including error responses.
fetch "$API/api/v1/health/ready" cors_get -H "Origin: $WEB" -H "Accept: application/json" >/dev/null
check "CORS header on actual GET response" "$([ "$(hdr cors_get access-control-allow-origin)" = "$WEB" ] && echo 0)"
check "X-Request-ID exposed to the browser" "$(hdr cors_get access-control-expose-headers | grep -qi x-request-id && echo 0)"
fetch "$API/api/v1/does-not-exist" cors_err -H "Origin: $WEB" >/dev/null
check "CORS header on error (404) response" "$([ "$(hdr cors_err access-control-allow-origin)" = "$WEB" ] && echo 0)"
fetch "$API/api/v1/health" cors_bad_get -H "Origin: $BAD_ORIGIN" >/dev/null
check "no CORS header on actual GET from $BAD_ORIGIN" "$([ -z "$(hdr cors_bad_get access-control-allow-origin)" ] && echo 0)"
# Cloudflare Pages preview URLs (<hash>.<project>.pages.dev) are intentionally not allowed.
case "$WEB" in
  https://*.pages.dev)
    PREVIEW="https://0000preview.${WEB#https://}"
    preflight "$PREVIEW" cors_preview
    check "CORS rejects Pages preview origin" "$([ -z "$(hdr cors_preview access-control-allow-origin)" ] && echo 0)"
    ;;
esac

# --- Frontend --------------------------------------------------------------
code=$(fetch "$WEB/" web)
check "frontend / returns 200" "$([ "$code" = 200 ] && echo 0)" "got $code"
check "frontend serves the app shell" "$(grep -q 'id="root"' "$TMP/web.b" && echo 0)"
for h in x-content-type-options x-frame-options referrer-policy strict-transport-security; do
  check "frontend header $h" "$([ -n "$(hdr web "$h")" ] && echo 0)"
done
code=$(fetch "$WEB/system-status/deep/link-check" deep)
check "SPA deep link returns 200 app shell" \
  "$([ "$code" = 200 ] && grep -q 'id="root"' "$TMP/deep.b" && echo 0)" "got $code"

# Download every JS/CSS asset referenced by index.html, plus lazy chunks referenced from
# those files (repeated until no new asset appears), and scan them all.
mkdir -p "$TMP/dist/assets"
cp "$TMP/web.b" "$TMP/dist/index.html"
n=0
while :; do
  new=0
  for a in $(grep -rhoE 'assets/[A-Za-z0-9_.-]+\.(js|mjs|css)' "$TMP/dist" | sort -u); do
    [ -f "$TMP/dist/$a" ] && continue
    if curl -sf -m 60 -o "$TMP/dist/$a" "$WEB/$a"; then n=$((n + 1)); new=1; fi
  done
  [ "$new" = 0 ] && break
done
check "downloaded $n bundle asset(s)" "$([ "$n" -gt 0 ] && echo 0)"
check "bundle contains API URL $API/api/v1" "$(grep -rqF "$API/api/v1" "$TMP/dist" && echo 0)"
# Libraries embed a bare `http://localhost` as a URL base, so only a localhost API URL fails.
check "bundle has no localhost API URL" \
  "$(grep -rqE 'http://(localhost|127\.0\.0\.1)(:[0-9]+)?/api' "$TMP/dist" || echo 0)"
node "$REPO_ROOT/frontend/scripts/check-bundle-secrets.mjs" "$TMP/dist" >"$TMP/scan.out" 2>&1
rc=$?
check "no Supabase secret key material in bundle" "$rc" "$(tail -1 "$TMP/scan.out")"

echo
echo "Result: $PASS passed, $FAIL failed"
echo "Manual: open $WEB and confirm System Status shows API Online and Database Connected."
[ "$FAIL" = 0 ]
