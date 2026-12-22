#!/usr/bin/env bash
# Deploy the novel-bridge container on the Unraid from a CI-published ghcr image.
#
# The host receives updates from GitHub Actions only.
# Images are built and published by GitHub Actions (.github/workflows/publish-image.yml)
# on every push to main; this script NEVER builds or pushes images from the operator
# machine — it only job-gates and pulls a CI-published image on the host.
set -euo pipefail

IMAGE="${IMAGE:-ghcr.io/silentjma/kindle-novel-bridge:latest}"
CONTAINER="${CONTAINER:-novel-bridge}"
SSH_TARGET="${SSH_TARGET:-root@192.168.1.50}"
HOST_PORT="${HOST_PORT:-8765}"
CONTAINER_PORT=8765
DATA_VOLUME="${DATA_VOLUME:-/mnt/user/appdata/novel-bridge:/data}"
NBR_RATE_LIMIT="${NBR_RATE_LIMIT:-0.4}"
NBR_DATA="${NBR_DATA:-/data}"
NBR_CRAWL_TIMEOUT="${NBR_CRAWL_TIMEOUT:-3600}"
NBR_MAX_RESUME_ATTEMPTS="${NBR_MAX_RESUME_ATTEMPTS:-3}"
NBR_SOURCE_COOLDOWN="${NBR_SOURCE_COOLDOWN:-3600}"
RESTART_POLICY="${RESTART_POLICY:-unless-stopped}"
MAX_DRAIN_MINUTES="${MAX_DRAIN_MINUTES:-30}"
case "$MAX_DRAIN_MINUTES" in
  ''|*[!0-9]*)
    echo "deploy.sh: MAX_DRAIN_MINUTES must be a non-negative integer (got '$MAX_DRAIN_MINUTES')." >&2
    exit 2
    ;;
esac
MAX_DRAIN_SECONDS="${MAX_DRAIN_SECONDS:-$((MAX_DRAIN_MINUTES * 60))}"
DRAIN_POLL_SECONDS="${DRAIN_POLL_SECONDS:-15}"
for var in MAX_DRAIN_SECONDS DRAIN_POLL_SECONDS; do
  case "${!var}" in
    ''|*[!0-9]*)
      echo "deploy.sh: $var must be a non-negative integer (got '${!var}')." >&2
      exit 2
      ;;
  esac
done
JOBS_URL="${JOBS_URL:-}"
JOBS_FILE="${JOBS_FILE:-}"

dry_run=0
case "${1:-}" in
  "") ;;
  --dry-run) dry_run=1 ;;
  *) echo "usage: deploy.sh [--dry-run]" >&2; exit 2 ;;
esac
if [ $# -gt 1 ]; then
  echo "usage: deploy.sh [--dry-run]" >&2
  exit 2
fi

for tool in python3 ssh; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "deploy.sh: required tool '$tool' not found — refusing to deploy (fail closed)." >&2
    exit 4
  fi
done
if [ -n "$JOBS_URL" ] && ! command -v curl >/dev/null 2>&1; then
  echo "deploy.sh: JOBS_URL is set but curl was not found — refusing to deploy (fail closed)." >&2
  exit 4
fi

fetch_jobs() {
  if [ -n "$JOBS_FILE" ]; then
    cat "$JOBS_FILE"
  elif [ -n "$JOBS_URL" ]; then
    curl -fsS "$JOBS_URL"
  else
    ssh "$SSH_TARGET" bash -s <<<"curl -fsS localhost:${HOST_PORT}/api/jobs"
  fi
}

list_active_jobs() {
  fetch_jobs | python3 -c '
import json, sys
raw = sys.stdin.read()
try:
    data = json.loads(raw)
except ValueError:
    sys.exit("deploy.sh: jobs payload is not valid JSON")
jobs = data.get("jobs") if isinstance(data, dict) else data
if not isinstance(jobs, list):
    sys.exit("deploy.sh: unexpected jobs payload shape (expected {\"jobs\": [...]})")
for job in jobs:
    if isinstance(job, dict) and job.get("status") in ("running", "queued"):
        print("%s [%s] %s" % (job.get("id", "?"), job.get("status"), str(job.get("title", ""))[:80]))
'
}

remote_replace="docker pull ${IMAGE} && { docker stop ${CONTAINER} || true; } && { docker rm ${CONTAINER} || true; } && docker run -d --name ${CONTAINER} --restart ${RESTART_POLICY} -v ${DATA_VOLUME} -p ${HOST_PORT}:${CONTAINER_PORT} -e NBR_RATE_LIMIT=${NBR_RATE_LIMIT} -e NBR_DATA=${NBR_DATA} -e NBR_CRAWL_TIMEOUT=${NBR_CRAWL_TIMEOUT} -e NBR_MAX_RESUME_ATTEMPTS=${NBR_MAX_RESUME_ATTEMPTS} -e NBR_SOURCE_COOLDOWN=${NBR_SOURCE_COOLDOWN} ${IMAGE}"

if ! active="$(list_active_jobs)"; then
  echo "deploy.sh: cannot determine job status from /api/jobs — refusing to deploy (fail closed). Zero mutations performed." >&2
  exit 4
fi

if [ -n "$active" ]; then
  echo "deploy.sh: active crawl jobs detected — replacing ${CONTAINER} now would kill them:"
  echo "$active"
  if [ "$dry_run" -eq 1 ]; then
    echo "deploy.sh: DRY RUN decision: REFUSE (exit 3). A real run would wait up to ${MAX_DRAIN_SECONDS}s (MAX_DRAIN_MINUTES=${MAX_DRAIN_MINUTES}) for these jobs to finish, then still refuse."
    exit 3
  fi
  if [ "$MAX_DRAIN_SECONDS" -gt 0 ]; then
    echo "deploy.sh: waiting up to ${MAX_DRAIN_SECONDS}s for jobs to drain (MAX_DRAIN_MINUTES=${MAX_DRAIN_MINUTES}, poll every ${DRAIN_POLL_SECONDS}s)..."
    deadline=$(( $(date +%s) + MAX_DRAIN_SECONDS ))
    while [ "$(date +%s)" -lt "$deadline" ]; do
      sleep "$DRAIN_POLL_SECONDS"
      if ! active="$(list_active_jobs)"; then
        echo "deploy.sh: lost job status during drain wait — refusing to deploy (fail closed). Zero mutations performed." >&2
        exit 4
      fi
      if [ -z "$active" ]; then
        break
      fi
    done
  fi
fi

if [ -n "$active" ]; then
  echo "deploy.sh: REFUSING to deploy: jobs still running/queued (drain wait exhausted or disabled). Zero mutations performed." >&2
  echo "deploy.sh: check status with: curl http://${SSH_TARGET#*@}:${HOST_PORT}/api/jobs — re-run deploy.sh when all jobs are done/failed/interrupted." >&2
  exit 3
fi

echo "deploy.sh: job gate PASS — no running/queued jobs."

if [ "$dry_run" -eq 1 ]; then
  echo "deploy.sh: DRY RUN — planned commands (nothing executed):"
  echo "  (image ${IMAGE} is built and published by GitHub Actions on push to main;"
  echo "   this script only pulls it on the host — no local build/push per standing rule)"
  echo "  ssh ${SSH_TARGET} '${remote_replace}'"
  echo "deploy.sh: DRY RUN decision: PROCEED (exit 0)."
  exit 0
fi

if ! active="$(list_active_jobs)"; then
  echo "deploy.sh: cannot re-verify job status before the container replace — refusing (fail closed). The container was NOT touched." >&2
  exit 4
fi
if [ -n "$active" ]; then
  echo "deploy.sh: REFUSING at the final gate: jobs became active while deploying. The container was NOT replaced:" >&2
  echo "$active" >&2
  exit 3
fi

echo "deploy.sh: replacing container ${CONTAINER} on ${SSH_TARGET}..."
ssh "$SSH_TARGET" bash -s <<<"$remote_replace"
echo "deploy.sh: deploy complete. Verify with: curl http://${SSH_TARGET#*@}:${HOST_PORT}/api/jobs"
