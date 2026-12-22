#!/usr/bin/env bash
# FVG-09 web UI smoke — boots server.py locally against a throwaway NBR_DATA
# directory and asserts the settings page, sources list, progress bar and job
# control markup are served, and that the settings/jobs/sources APIs respond.
# All traffic stays on 127.0.0.1; the FlareSolverr test target is a closed
# localhost port, so no external system is contacted.
set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_BASE="$(python3 -c 'import tempfile;print(tempfile.mkdtemp(prefix="nbr-smoke-"))')"
DATA_DIR="$TMP_BASE/data"
JOB_ID="abc123def456"

cleanup() {
  [ -n "${SERVER_PID:-}" ] && kill "$SERVER_PID" 2>/dev/null
  rm -rf "$TMP_BASE"
}
trap cleanup EXIT

fail() { echo "FAIL: $*"; exit 1; }
pass() { echo "ok: $*"; }

mkdir -p "$DATA_DIR/work/$JOB_ID/.lncrawl/novels/smokenovel/chapters"
for n in 1 2 3; do : > "$DATA_DIR/work/$JOB_ID/.lncrawl/novels/smokenovel/chapters/ch$n.zst"; done
cat > "$DATA_DIR/jobs.json" <<JSON
{"jobs":[{"id":"$JOB_ID","url":"https://example.com/novel/smoke","title":"Smoke Novel","novel_id":"","status":"failed","created":1700000000.0,"finished":1700000100.0,"log":"smoke seed","resume_count":0,"source":"","fail_reason":"crawler_error"}]}
JSON

PORT="$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')"
FS_PORT="$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')"
BASE="http://127.0.0.1:$PORT"

cd "$REPO_ROOT" || exit 1
NBR_DATA="$DATA_DIR" PYTHONDONTWRITEBYTECODE=1 \
  python3 -m uvicorn --app-dir "$REPO_ROOT" server:app --host 127.0.0.1 --port "$PORT" \
  >"$TMP_BASE/server.log" 2>&1 &
SERVER_PID=$!

ready=0
for _ in $(seq 1 60); do
  if curl -sf -o /dev/null "$BASE/api/settings" 2>/dev/null; then ready=1; break; fi
  sleep 0.25
done
if [ "$ready" != 1 ]; then
  echo "server failed to boot; last log lines:"
  tail -20 "$TMP_BASE/server.log"
  exit 1
fi
pass "server booted on $BASE with tmp NBR_DATA"

http() { curl -s -o "$TMP_BASE/body" -w "%{http_code}" --max-time 20 "$@"; }

[ "$(http "$BASE/")" = 200 ] || fail "GET / did not return 200"
for marker in 'id="fs-enabled"' 'id="fs-host"' 'id="fs-port"' 'id="fs-save"' 'id="fs-test"' 'id="fs-status"' 'id="src-filter"' 'id="sources"' 'id="confirm-dialog"' 'id="jobs"'; do
  grep -q "$marker" "$TMP_BASE/body" || fail "markup missing in served /: $marker"
done
pass "GET / 200 with settings page, sources list and delete-confirm dialog markup"

[ "$(http "$BASE/ui/style.css")" = 200 ] || fail "GET /ui/style.css not 200"
grep -q 'progress' "$TMP_BASE/body" || fail "progress bar styles missing in style.css"
[ "$(http "$BASE/ui/app.js")" = 200 ] || fail "GET /ui/app.js not 200"
for marker in '<progress' 'data-control="' '/api/settings/flaresolverr/test' '/api/jobs/'; do
  grep -q -- "$marker" "$TMP_BASE/body" || fail "markup missing in served app.js: $marker"
done
grep -qF "data-control=\"'+esc(c)+'\" data-id=\"'+esc(j.id)+'\">" "$TMP_BASE/body" \
  || fail "served app.js does not render job control buttons from the job payload"
for control in pause resume restart delete; do
  grep -q "const CONTROL_LABEL={[^}]*$control:'" "$TMP_BASE/body" \
    || fail "served app.js does not label the $control control"
done
pass "GET /ui/style.css + /ui/app.js 200 with progress bar and rendered job control markup"

[ "$(http "$BASE/api/settings")" = 200 ] || fail "GET /api/settings not 200"
grep -q '"flaresolverr"' "$TMP_BASE/body" || fail "GET /api/settings missing flaresolverr key"
grep -Eq '"enabled":[[:space:]]*false' "$TMP_BASE/body" || fail "FlareSolverr should default to disabled"
pass "GET /api/settings 200, flaresolverr present and disabled by default"

[ "$(http -X POST -H 'Content-Type: application/json' -d '{"flaresolverr":{"enabled":true,"host":"127.0.0.1","port":'"$FS_PORT"'}}' "$BASE/api/settings")" = 200 ] \
  || fail "POST /api/settings not 200"
grep -Eq '"enabled":[[:space:]]*true' "$TMP_BASE/body" || fail "POST /api/settings did not persist enabled=true"
grep -q '"host":"127.0.0.1"' "$TMP_BASE/body" || fail "POST /api/settings did not persist host"
pass "POST /api/settings round-trip persists enabled/host/port"

[ "$(http -X POST "$BASE/api/settings/flaresolverr/test")" = 200 ] || fail "POST /api/settings/flaresolverr/test not 200"
grep -Eq '"status":[[:space:]]*"error:' "$TMP_BASE/body" \
  || fail "test against a closed localhost port should report an error status"
pass "POST /api/settings/flaresolverr/test 200 with bounded error status (closed localhost port, nothing external contacted)"

[ "$(http "$BASE/api/jobs")" = 200 ] || fail "GET /api/jobs not 200"
grep -Eq '"chapters_done":[[:space:]]*3' "$TMP_BASE/body" || fail "seeded job progress chapters_done != 3"
grep -Eq '"chapters_total":[[:space:]]*null' "$TMP_BASE/body" || fail "seeded job chapters_total should be null"
grep -q '"restart"' "$TMP_BASE/body" || fail "failed job should offer the restart control"
grep -q '"delete"' "$TMP_BASE/body" || fail "failed job should offer the delete control"
pass "GET /api/jobs 200 with chapter progress (3 done, total null) and restart/delete controls"

[ "$(http -X POST "$BASE/api/jobs/doesnotexist/pause")" = 404 ] || fail "pause on unknown job should return 404"
pass "POST /api/jobs/<unknown>/pause returns 404"

[ "$(http -X POST "$BASE/api/jobs/$JOB_ID/delete")" = 200 ] || fail "delete on failed job not 200"
[ "$(http "$BASE/api/jobs")" = 200 ] || fail "GET /api/jobs after delete not 200"
if grep -q "$JOB_ID" "$TMP_BASE/body"; then fail "deleted job still present in /api/jobs"; fi
pass "POST /api/jobs/<failed>/delete removes the job (tmp data only)"

[ "$(http "$BASE/api/sources")" = 200 ] || fail "GET /api/sources not 200"
python3 - "$TMP_BASE/body" <<'PY' || fail "sources payload shape wrong"
import json, sys
d = json.load(open(sys.argv[1]))
srcs = d.get("sources") or []
assert len(srcs) == 244, f"expected 244 sources, got {len(srcs)}"
assert sum(1 for s in srcs if s.get("searchable")) == 35, "expected 35 searchable sources"
need = {"id", "name", "url", "searchable", "language", "unhealthy"}
assert all(need <= set(s) for s in srcs), "source entries missing required fields"
PY
pass "GET /api/sources 200 with 244 providers (35 searchable, unhealthy flag present)"

echo "PASS: web UI smoke — settings page, sources list, progress bar, job controls"
exit 0
