# Deploy runbook — kindle-novel-bridge

Service: `novel-bridge` container on an Unraid host (`192.168.1.50` in these examples; replace it with your host, root SSH).
Image: `ghcr.io/silentjma/kindle-novel-bridge:latest` (linux/amd64, public package).
Host port `8765`, data volume `/mnt/user/appdata/novel-bridge:/data`.

Redeploys replace the container (`docker stop/rm/run`). Replacing the container
kills any crawl in progress, so `deploy.sh` gates every replace on the bridge's
job state. Never replace the container by hand — always through `deploy.sh`.

## Check job status first

```sh
curl -s http://192.168.1.50:8765/api/jobs | python3 -m json.tool
```

Active jobs have `"status": "running"` or `"queued"`. Terminal states are
`done`, `failed`, `interrupted`. If any job is running or queued, wait — do not
deploy.

## Safe deploy procedure

```sh
./deploy.sh --dry-run     # prints the gate decision + planned commands, mutates nothing
./deploy.sh               # real deploy, only if the dry run said PROCEED
```

What `deploy.sh` does, in order:

1. **Job gate (before any mutation).** Queries `GET /api/jobs` on the bridge
   (default: `ssh root@192.168.1.50` + `curl localhost:8765/api/jobs`).
   - Any `running`/`queued` job → **refuse**: exit 3, zero mutations, message
     lists the blocking jobs.
   - Jobs source unreadable or unparseable → **fail closed**: exit 4, zero
     mutations. An unknown job state never deploys.
2. **Bounded drain wait (real runs only).** If jobs are active, poll every
   `DRAIN_POLL_SECONDS` (default 15s) up to `MAX_DRAIN_MINUTES` (default 30).
   If the jobs finish inside the window, the deploy proceeds; when the window
   expires with jobs still active, it still refuses (exit 3). There is no
   infinite wait. Set `MAX_DRAIN_MINUTES=0` to refuse immediately.
   `--dry-run` never sleeps: it prints the refuse/proceed decision immediately.
3. **Image source — GitHub Actions only.**
   The image is built and published by `.github/workflows/publish-image.yml` on
   every push to `main` (linux/amd64, tags `latest` + `sha-<commit>`) to
   `ghcr.io/silentjma/kindle-novel-bridge`. `deploy.sh` NEVER builds or pushes
   from an operator machine — it only pulls a CI-published image on the host.
   To ship a change: push to `main`, wait for the Actions run to publish, then
   run `deploy.sh` (optionally with `IMAGE=...:sha-<commit>` to pin a tag).
4. **Final gate re-check.** Jobs are queried again immediately before the host
   replace, because a crawl may have been queued since the first gate. If any
   job is now active → refuse (exit 3): the container was **not** touched. If
   the job state cannot be read → fail closed (exit 4), container not touched.
5. **Replace on the host**, over one SSH session:
   `docker pull` → `docker stop` → `docker rm` → `docker run -d` with the same
   volume (`-v /mnt/user/appdata/novel-bridge:/data`), port (`-p 8765:8765`),
   env (`NBR_RATE_LIMIT=0.4`, `NBR_DATA=/data`, `NBR_CRAWL_TIMEOUT=3600`,
   `NBR_MAX_RESUME_ATTEMPTS=3`, `NBR_SOURCE_COOLDOWN=3600` — see the config
   table below), plus `--restart unless-stopped`.
   The pull runs **before** the stop: if the pull fails, the old container kept
   running and nothing was lost.

Exit codes: `0` deployed (or dry-run would proceed) · `2` usage error ·
`3` refused, jobs active · `4` refused, job state unknown (fail closed) ·
any other non-zero: an ssh/pull step failed (old container may still be
running — check with `docker ps` on the host before retrying).

### Configuration (environment variables)

| Var | Default | Purpose |
|---|---|---|
| `IMAGE` | `ghcr.io/silentjma/kindle-novel-bridge:latest` | CI-published image tag to deploy (pin `sha-<commit>` to deploy a specific build) |
| `MAX_DRAIN_MINUTES` | `30` | bounded drain wait; `0` refuses immediately |
| `MAX_DRAIN_SECONDS` | `MAX_DRAIN_MINUTES*60` | fine-grained override (used by tests) |
| `DRAIN_POLL_SECONDS` | `15` | poll interval during drain |
| `JOBS_FILE` | unset | read jobs JSON from a local file (testing, no network) |
| `JOBS_URL` | unset | fetch jobs JSON from this URL instead of SSH |
| `SSH_TARGET` | `root@192.168.1.50` | host to replace the container on |
| `HOST_PORT` | `8765` | published host port |
| `DATA_VOLUME` | `/mnt/user/appdata/novel-bridge:/data` | data mount |
| `NBR_RATE_LIMIT` | `0.4` | crawler rate limit (seconds between requests) passed to the container |
| `NBR_DATA` | `/data` | data directory inside the container |
| `NBR_CRAWL_TIMEOUT` | `3600` | per-crawl timeout in seconds passed to the container |
| `NBR_MAX_RESUME_ATTEMPTS` | `3` | per-job resume-attempt cap passed to the container |
| `NBR_SOURCE_COOLDOWN` | `3600` | broken-source cooldown in seconds passed to the container |
| `CONTAINER` | `novel-bridge` | container name |
| `RESTART_POLICY` | `unless-stopped` | docker restart policy |

**Crawl-lifecycle knob passthrough rule (deterministic):** `deploy.sh` always
passes all five `NBR_*` knobs to the replaced container via `-e NAME=value`.
When a knob is set in the deploying environment, that value is passed; when it
is unset, the documented default from the table above is passed (the defaults
mirror the `server.py` image defaults, so an unset knob changes nothing
versus the image default). The `--dry-run` output shows the exact `-e` flags
that will be sent, so the deployed env is fully auditable before any mutation.
To change a knob you never edit `deploy.sh` or the container by hand — you set
the env var on the `deploy.sh` invocation (container replacement outside
`deploy.sh` is outside the approved mutation scope M2).

### Rescue deploy with an extended crawl timeout

Slow sources (fenrirealm throttles to ~70s/chapter under load) can exceed the
3600s default per-crawl timeout. Raise it at deploy time — no file edits:

```sh
NBR_CRAWL_TIMEOUT=14400 NBR_MAX_RESUME_ATTEMPTS=5 ./deploy.sh --dry-run
NBR_CRAWL_TIMEOUT=14400 NBR_MAX_RESUME_ATTEMPTS=5 ./deploy.sh
```

`NBR_CRAWL_TIMEOUT=14400` gives each crawl a 4-hour budget; the job gate,
drain wait, and refusal logic are unchanged.

## Resume behavior after a restart (relies on ticket 02)

A deploy restarts the bridge process. Operators rely on this contract:

- On startup, jobs left `running`/`queued` are marked `interrupted` and
  **automatically re-queued** — lncrawl resumes with `--resume` in the same work
  directory (cached chapters are reused, `HOME` pinned to the job dir).
- Resume attempts are capped per job by `NBR_MAX_RESUME_ATTEMPTS` (default 3,
  tracked as `resume_count`); beyond the cap the job goes to `failed` with a
  clear log entry. The cap is operator-configurable at deploy time
  (`NBR_MAX_RESUME_ATTEMPTS=5 ./deploy.sh`) — see the config table above.
- Work directories are **never deleted** on failure or timeout — only after
  `done` (EPUB moved to the library) or an explicit user delete. A restart
  therefore costs in-flight progress at most one chapter, not the whole cache.

So a deploy during idle time is safe, and even an unplanned restart does not
destroy crawl progress. The gate exists to avoid the interruption entirely.

## Rollback

Rollback = re-deploy a previous image tag. It goes through the same job gate:

```sh
IMAGE=ghcr.io/silentjma/kindle-novel-bridge:sha-<previous-commit> ./deploy.sh --dry-run
IMAGE=ghcr.io/silentjma/kindle-novel-bridge:sha-<previous-commit> ./deploy.sh
```

The host pulls the existing tag from the registry (every push to `main` also
publishes a `sha-<commit>` tag, so any previous main commit is deployable).
List available tags with `gh api` or in the ghcr package
page. If the previous tag is unknown, inspect what is currently running on the
host (`ssh root@192.168.1.50 'docker ps -a --filter name=novel-bridge'`) and
pick the prior image ID/tag from `docker images` there.

Rollback does not touch `/mnt/user/appdata/novel-bridge` — job state, work
dirs, and the library survive image swaps; only the code changes.

## Dockerfile pins

The image pins every package deliberately (hadolint DL3008/DL3013 clean):

- Base: `python:3.12-slim` pinned by digest (Debian 13 trixie, multi-arch index).
- apt: `fonts-dejavu-core=2.37-8`, `gcc=4:14.2.0-1`,
  `libzstd-dev=1.5.7+dfsg-1+deb13u1`, `python3-dev=3.13.5-1` (build deps
  `gcc`/`python3-dev` are purged after pip install, same pattern as before).
- pip: `lightnovel-crawler==4.14.0`, `fastapi==0.168.3`, `uvicorn==0.58.0`
  (versions match the previously deployed image).

To bump a pin: resolve the new candidate version inside the pinned base
(`docker run --rm python:3.12-slim@sha256:... apt-cache policy <pkg>` after
`apt-get update`), update the Dockerfile, rebuild, and re-run the checks below.
If the base digest is bumped, re-resolve all apt pins against the new snapshot.

## Verification

```sh
hadolint Dockerfile                                    # VG-06
shellcheck deploy.sh scripts/*.sh                      # VG-06
bash scripts/test-deploy-refusal.sh                   # VG-07 (mocked, no network/SSH)
docker build --platform linux/amd64 -t nbr-verify:ci . # VG-08
```

`scripts/test-deploy-refusal.sh` proves the gate with mocked jobs JSON and
stubbed `docker`/`ssh`/`curl` on `PATH`: active jobs → exit 3 with zero
mutation-tool invocations; drain expiry → still refuses; a job activated
during build/push → refused at the final gate with the host never contacted;
all-idle → proceeds; rollback path (IMAGE=<prev-sha-tag>) is gated too. Run it after
any `deploy.sh` edit.

Deploys to the host go through `deploy.sh`; never replace the container by hand.

## Public image and registry login

The image package is public, so pulling it needs no GitHub account or PAT:

```sh
docker pull ghcr.io/silentjma/kindle-novel-bridge:latest
```

If the host still has a ghcr credential, remove it:

```sh
docker logout ghcr.io
```

No user PAT is needed. If one is still stored in `/root/.docker/config.json`,
revoke it in GitHub and remove the entry.
