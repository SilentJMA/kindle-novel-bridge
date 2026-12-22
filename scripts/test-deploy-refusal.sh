#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY="$REPO_ROOT/deploy.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

passed=0
failed=0

ok() { passed=$((passed + 1)); printf 'ok   - %s\n' "$1"; }
bad() { failed=$((failed + 1)); printf 'FAIL - %s\n' "$1"; }

expect_exit() {
  if [ "$2" -eq "$3" ]; then
    ok "$1: exit $3"
  else
    bad "$1: expected exit $2, got $3"
  fi
}

expect_output() {
  case "$2" in
    *"$3"*) ok "$1" ;;
    *) bad "$1: output missing '$3'" ;;
  esac
}

expect_no_mutations() {
  if [ -s "$WORK/calls.log" ]; then
    bad "$1: mutation tools were invoked:"
    sed 's/^/       /' "$WORK/calls.log"
  else
    ok "$1: zero mutations (docker/ssh/curl never invoked)"
  fi
}

expect_call() {
  if grep -qF "$2" "$WORK/calls.log" 2>/dev/null; then
    ok "$1"
  else
    bad "$1: no logged call matching '$2'"
  fi
}

expect_absent() {
  case "$2" in
    *"$3"*) bad "$1: output unexpectedly contains '$3'" ;;
    *) ok "$1" ;;
  esac
}

expect_no_call() {
  if grep -qF "$2" "$WORK/calls.log" 2>/dev/null; then
    bad "$1: unexpected call matching '$2'"
  else
    ok "$1"
  fi
}

cat > "$WORK/running.json" <<'JSON'
{"jobs": [
  {"id": "efddc1985962", "url": "https://fenrirealm.example/absolute-regression", "title": "Absolute Regression", "status": "running", "log": "chapter 47 cached"},
  {"id": "aa11bb22cc33", "url": "https://example.org/queued-book", "title": "Queued Book", "status": "queued", "log": ""},
  {"id": "dd44ee55ff66", "url": "https://example.org/done-book", "title": "Done Book", "status": "done", "log": ""}
]}
JSON

cat > "$WORK/idle.json" <<'JSON'
{"jobs": [
  {"id": "dd44ee55ff66", "url": "https://example.org/done-book", "title": "Done Book", "status": "done", "log": ""},
  {"id": "0123456789ab", "url": "https://example.org/failed-book", "title": "Failed Book", "status": "failed", "log": "source 404"},
  {"id": "cdef01234567", "url": "https://example.org/interrupted-book", "title": "Interrupted Book", "status": "interrupted", "log": "restart"}
]}
JSON

mkdir -p "$WORK/bin"
: > "$WORK/calls.log"
for tool in docker curl; do
  printf "#!/usr/bin/env bash\necho \"%s \$*\" >> \"%s/calls.log\"\n" "$tool" "$WORK" > "$WORK/bin/$tool"
  chmod +x "$WORK/bin/$tool"
done
printf "#!/usr/bin/env bash\necho \"ssh \$*\" >> \"%s/calls.log\"\ncat >> \"%s/calls.log\"\n" "$WORK" "$WORK" > "$WORK/bin/ssh"
chmod +x "$WORK/bin/ssh"

reset_calls() { : > "$WORK/calls.log"; }

reset_calls
if out="$(env PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/running.json" MAX_DRAIN_SECONDS=0 bash "$DEPLOY" 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "running+queued jobs, real mode" 3 "$rc"
expect_output "refusal names the running job" "$out" "efddc1985962"
expect_output "refusal names the queued job" "$out" "aa11bb22cc33"
expect_output "refusal message is clear" "$out" "REFUSING"
expect_no_mutations "running+queued jobs, real mode"

reset_calls
if out="$(env PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/running.json" bash "$DEPLOY" --dry-run 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "running+queued jobs, --dry-run" 3 "$rc"
expect_output "dry-run refusal states the decision" "$out" "DRY RUN decision: REFUSE"
expect_no_mutations "running+queued jobs, --dry-run"

reset_calls
if out="$(env PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/idle.json" bash "$DEPLOY" --dry-run 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "all-idle jobs, --dry-run" 0 "$rc"
expect_absent "dry-run performs no local build (GitHub-only rule)" "$out" "docker build"
expect_absent "dry-run performs no local push (GitHub-only rule)" "$out" "docker push"
expect_output "dry-run notes the CI-built image" "$out" "GitHub Actions"
expect_output "dry-run prints the ssh replace step" "$out" "ssh root@192.168.1.50"
expect_output "dry-run prints the volume mount" "$out" "/mnt/user/appdata/novel-bridge:/data"
expect_no_mutations "all-idle jobs, --dry-run"

reset_calls
cp "$WORK/running.json" "$WORK/jobs.json"
( sleep 2; cp "$WORK/idle.json" "$WORK/jobs.json.new"; mv "$WORK/jobs.json.new" "$WORK/jobs.json" ) &
swap_pid=$!
if out="$(env PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/jobs.json" MAX_DRAIN_SECONDS=20 DRAIN_POLL_SECONDS=1 bash "$DEPLOY" 2>&1)"; then rc=0; else rc=$?; fi
wait "$swap_pid" 2>/dev/null || true
expect_exit "jobs drain during wait, real mode" 0 "$rc"
expect_no_call "drained deploy performs no local build (GitHub-only rule)" "docker build"
expect_no_call "drained deploy performs no local push (GitHub-only rule)" "docker push"
expect_call "drained deploy replaces the container over ssh" "ssh root@192.168.1.50"

reset_calls
if out="$(env PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/running.json" MAX_DRAIN_SECONDS=3 DRAIN_POLL_SECONDS=1 bash "$DEPLOY" 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "drain window expires with jobs still active" 3 "$rc"
expect_output "expiry refusal message is clear" "$out" "REFUSING"
expect_no_mutations "drain window expires with jobs still active"

reset_calls
if out="$(env PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/does-not-exist.json" MAX_DRAIN_SECONDS=0 bash "$DEPLOY" 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "unreadable jobs source fails closed" 4 "$rc"
expect_output "fail-closed message is clear" "$out" "cannot determine job status"
expect_no_mutations "unreadable jobs source fails closed"

reset_calls
if out="$(env PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/running.json" MAX_DRAIN_SECONDS=0 IMAGE=ghcr.io/silentjma/kindle-novel-bridge:prev bash "$DEPLOY" 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "rollback with active jobs refuses" 3 "$rc"
expect_no_mutations "rollback with active jobs"

reset_calls
if out="$(env PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/idle.json" IMAGE=ghcr.io/silentjma/kindle-novel-bridge:prev bash "$DEPLOY" --dry-run 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "rollback dry-run, all-idle jobs" 0 "$rc"
expect_output "rollback dry-run pulls the previous tag on the host" "$out" "docker pull ghcr.io/silentjma/kindle-novel-bridge:prev"
expect_absent "rollback dry-run skips the local build" "$out" "docker build"
expect_absent "rollback dry-run skips the push" "$out" "docker push"
expect_no_mutations "rollback dry-run, all-idle jobs"

reset_calls
mkdir -p "$WORK/bin-final"
# Stateful curl stub: first jobs read returns idle, second returns running —
# deterministically exercises the final gate re-check between gate and replace.
cat > "$WORK/bin-final/curl" <<EOF
#!/usr/bin/env bash
echo "curl \$*" >> "$WORK/calls.log"
count_file="$WORK/curl-count"
n=\$(cat "\$count_file" 2>/dev/null || echo 0)
n=\$((n + 1))
echo "\$n" > "\$count_file"
if [ "\$n" -eq 1 ]; then cat "$WORK/idle.json"; else cat "$WORK/running.json"; fi
EOF
chmod +x "$WORK/bin-final/curl"
printf "#!/usr/bin/env bash\necho \"ssh \$*\" >> \"%s/calls.log\"\ncat >> \"%s/calls.log\"\n" "$WORK" "$WORK" > "$WORK/bin-final/ssh"
chmod +x "$WORK/bin-final/ssh"
: > "$WORK/curl-count"
if out="$(env PATH="$WORK/bin-final:$PATH" JOBS_URL="http://mock/jobs" MAX_DRAIN_SECONDS=0 bash "$DEPLOY" 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "job activated before replace refuses at final gate" 3 "$rc"
expect_output "final-gate refusal is clear" "$out" "container was NOT replaced"
expect_no_call "final gate performs no local build (GitHub-only rule)" "docker build"
expect_no_call "final gate performs no local push (GitHub-only rule)" "docker push"
expect_no_call "final gate never touched the host" "ssh root@192.168.1.50"

reset_calls
if out="$(env PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/running.json" MAX_DRAIN_SECONDS=0 NBR_CRAWL_TIMEOUT=14400 NBR_MAX_RESUME_ATTEMPTS=5 NBR_SOURCE_COOLDOWN=120 bash "$DEPLOY" 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "crawl knobs set do not bypass the job gate" 3 "$rc"
expect_no_mutations "crawl knobs set do not bypass the job gate"

reset_calls
if out="$(env PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/idle.json" NBR_CRAWL_TIMEOUT=14400 NBR_MAX_RESUME_ATTEMPTS=5 NBR_SOURCE_COOLDOWN=120 bash "$DEPLOY" --dry-run 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "dry-run with crawl knobs set" 0 "$rc"
expect_output "dry-run passes NBR_CRAWL_TIMEOUT through" "$out" "-e NBR_CRAWL_TIMEOUT=14400"
expect_output "dry-run passes NBR_MAX_RESUME_ATTEMPTS through" "$out" "-e NBR_MAX_RESUME_ATTEMPTS=5"
expect_output "dry-run passes NBR_SOURCE_COOLDOWN through" "$out" "-e NBR_SOURCE_COOLDOWN=120"
expect_no_mutations "dry-run with crawl knobs set"

reset_calls
if out="$(env -u NBR_CRAWL_TIMEOUT -u NBR_MAX_RESUME_ATTEMPTS -u NBR_SOURCE_COOLDOWN PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/idle.json" bash "$DEPLOY" --dry-run 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "dry-run with crawl knobs unset" 0 "$rc"
expect_output "unset NBR_CRAWL_TIMEOUT passes documented default" "$out" "-e NBR_CRAWL_TIMEOUT=3600"
expect_output "unset NBR_MAX_RESUME_ATTEMPTS passes documented default" "$out" "-e NBR_MAX_RESUME_ATTEMPTS=3"
expect_output "unset NBR_SOURCE_COOLDOWN passes documented default" "$out" "-e NBR_SOURCE_COOLDOWN=3600"
expect_no_mutations "dry-run with crawl knobs unset"

reset_calls
if out="$(env -u NBR_RATE_LIMIT -u NBR_DATA PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/idle.json" NBR_CRAWL_TIMEOUT=14400 NBR_MAX_RESUME_ATTEMPTS=5 NBR_SOURCE_COOLDOWN=120 bash "$DEPLOY" 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "real deploy with crawl knobs set proceeds" 0 "$rc"
expect_call "recorded replace command passes NBR_CRAWL_TIMEOUT" "-e NBR_CRAWL_TIMEOUT=14400"
expect_call "recorded replace command passes NBR_MAX_RESUME_ATTEMPTS" "-e NBR_MAX_RESUME_ATTEMPTS=5"
expect_call "recorded replace command passes NBR_SOURCE_COOLDOWN" "-e NBR_SOURCE_COOLDOWN=120"
expect_call "recorded replace command keeps NBR_RATE_LIMIT" "-e NBR_RATE_LIMIT=0.4"
expect_call "recorded replace command keeps NBR_DATA" "-e NBR_DATA=/data"

reset_calls
if out="$(env -u NBR_CRAWL_TIMEOUT -u NBR_MAX_RESUME_ATTEMPTS -u NBR_SOURCE_COOLDOWN -u NBR_RATE_LIMIT -u NBR_DATA PATH="$WORK/bin:$PATH" JOBS_FILE="$WORK/idle.json" bash "$DEPLOY" 2>&1)"; then rc=0; else rc=$?; fi
expect_exit "real deploy with crawl knobs unset proceeds" 0 "$rc"
expect_call "recorded replace command passes default NBR_CRAWL_TIMEOUT" "-e NBR_CRAWL_TIMEOUT=3600"
expect_call "recorded replace command passes default NBR_MAX_RESUME_ATTEMPTS" "-e NBR_MAX_RESUME_ATTEMPTS=3"
expect_call "recorded replace command passes default NBR_SOURCE_COOLDOWN" "-e NBR_SOURCE_COOLDOWN=3600"

printf '\n%d passed, %d failed\n' "$passed" "$failed"
[ "$failed" -eq 0 ]
