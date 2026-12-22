# kindle-novel-bridge

[![tests](https://github.com/SilentJMA/kindle-novel-bridge/actions/workflows/tests.yml/badge.svg)](https://github.com/SilentJMA/kindle-novel-bridge/actions/workflows/tests.yml)
[![image](https://github.com/SilentJMA/kindle-novel-bridge/actions/workflows/publish-image.yml/badge.svg)](https://github.com/SilentJMA/kindle-novel-bridge/actions/workflows/publish-image.yml)
[![license: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)](LICENSE)

QuickNovel-style novel downloading, on your Kindle.

A small self-hosted server that wraps [lightnovel-crawler](https://github.com/lncrawl/lightnovel-crawler)
(300+ sources: Royal Road, Scribble Hub, WuxiaWorld, NovelBuddy, fenrirealm.com
and many more) behind an **OPDS catalog**. KOReader on a jailbroken Kindle
browses, searches and downloads novels directly over Wi-Fi — no phone, no PC
in the reading flow. A light-themed web UI on the same port lets you search
providers, queue downloads, manage your books and watch crawl logs from any
browser.

![Web UI — warm light theme: KOReader catalog URL with Copy, My Books with EPUB/Edit details/Delete, an Add a novel card with Search providers and Paste URL tabs, and Downloads with status pills and inline controls](docs/images/ui-home.png)

## Features

- **Browse 244 English providers from your Kindle** — the Settings list covers
  244 English sources (the lncrawl catalog has 300+ overall across languages);
  the Provider dropdown lists the 35 that support title search, and every
  provider accepts a pasted URL. KOReader's OPDS search hits this server,
  which queries a searchable lncrawl source and returns results.
- **Paste-a-URL queueing** — paste any supported novel page URL (web UI or
  KOReader catalog search) and the crawl is queued in the background.
- **OPDS catalog** — finished EPUBs appear under *All novels*; *Downloads in
  progress* shows live crawl status as plain words (running, done, failed).
- **Web UI** — a warm, single-page layout in four cards: *My books* (EPUB download, Edit details, Delete, aligned on the right), *Add a novel* (a two-tab card — **Search providers** and **Paste URL** — so both ways to add a book live together), *Downloads* (each row a status pill, title, timestamp and inline Stop/Resume/Restart/Delete, with only the relevant controls per status, plus per-download logs), and a *Settings* panel (FlareSolverr and the full provider list). Downloads are sorted active-first (running, queued, paused, failed, then done) with the newest first within each group, progress bars appear only on running and paused downloads, and a **Clear finished** button removes finished entries in one click. It auto-refreshes every 5 seconds.
- **Manage downloads** — stop a running crawl, resume a stopped one, restart a failed one, and delete paused, failed or finished entries. A running or queued download must be stopped before it can be deleted. **Clear finished** removes every finished entry at once; your EPUBs stay in *My books*.
- **Resume-on-interrupt** — if the server restarts or a crawl times out, the
  job is automatically re-queued with the crawler's `--resume` (chapter cache
  preserved), up to a configurable attempt cap.
- **Source health gating** — a source that just failed with a site error is
  cooled down for a while: new jobs against it fail fast with an explanation
  in the job log (try an alternate source), and interrupted jobs don't
  auto-resume against it.

## How it works

1. You search a title or paste a novel URL — from the Kindle (OPDS) or the web UI.
2. The server queues a background crawl. From the Kindle you instantly get a
   tiny "queued" EPUB as confirmation; the web UI shows a toast and the
   download appears under **Downloads**.
3. Minutes later (long novels can take an hour+) the finished EPUB appears in
   the catalog under **All novels** and in the web UI's **My books** — tap or
   click to download it into your KOReader library.

## Requirements

- A **Docker host** on your LAN (any Linux box, NAS, or home server; Unraid works too).
- A **jailbroken Kindle** (or any KOReader device) with **KOReader** installed,
  on the same Wi-Fi/LAN as the Docker host.
- The prebuilt image is public; no registry account or token is needed.

## Quick start (easy install)

1. **Pull and run** the prebuilt image:

   ```bash
   docker pull ghcr.io/silentjma/kindle-novel-bridge:latest

   docker run -d \
     --name novel-bridge \
     --restart unless-stopped \
     -p 8765:8765 \
     -v novel-bridge-data:/data \
     ghcr.io/silentjma/kindle-novel-bridge:latest
   ```

   Everything (EPUB library, job state, crawler cache) lives in the `/data`
   volume, so it survives container updates. The published image is
   `linux/amd64` only. On Docker Desktop (e.g. an Apple Silicon Mac), add
   `--platform linux/amd64` to the `docker pull`/`docker run` commands —
   emulation is built in. On a plain ARM Linux host (NAS, Pi), stock Docker
   **cannot** run an amd64 image (`exec format error`): either install QEMU
   user emulation with binfmt handlers first (crawling then runs emulated and
   slow), or build from source for arm64 (see below).

2. **Open the web UI** at `http://<server-ip>:8765/` — it shows your KOReader
   catalog URL with a copy button. (Find the server's IP with `hostname -I`
   on the Docker host, or in your router's client list; a DHCP reservation
   keeps it stable.)

3. **Add the catalog in KOReader** (details in [docs/how-to.md](docs/how-to.md)):
   on the Kindle open KOReader → **Search / OPDS catalog** → add
   `http://<server-ip>:8765/opds`.

> **Unraid note:** Unraid runs Docker, so the same `docker run` works via
> **Docker → Add Container** (or Compose Manager). Map host port `8765` to
> container port `8765` and a host path (e.g. `/mnt/user/appdata/novel-bridge`)
> to `/data`. See [docs/deploy.md](docs/deploy.md) for the full Unraid runbook.

## Expert install & operations

### Configuration (environment variables)

All variables are optional; defaults work out of the box. Verified against
`server.py`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `NBR_DATA` | `/data` | Library, job state and crawler cache location |
| `NBR_CRAWL_TIMEOUT` | `3600` | Max seconds per crawl job; on timeout the job is interrupted and auto-resumed (cache kept) |
| `NBR_MAX_RESUME_ATTEMPTS` | `3` | How many times an interrupted job is auto-re-queued with `--resume` before it fails |
| `NBR_SOURCE_COOLDOWN` | `3600` | Seconds a source stays "unhealthy" after a site-error failure — new jobs against it fail fast (see log) and interrupted jobs won't auto-resume against it |
| `NBR_RATE_LIMIT` | `0` (off) | Seconds to wait between requests to the source site (forwarded to `lncrawl --rate-limit`); set e.g. `0.4` for sources that rate-limit you (fenrirealm.com does) |
| `NBR_BASE_URL` | (request host) | Force absolute URLs in the OPDS feed, e.g. `http://192.168.1.50:8765` — needed behind a reverse proxy |

Example with throttling:

```bash
docker run -d --name novel-bridge --restart unless-stopped \
  -p 8765:8765 -v novel-bridge-data:/data \
  -e NBR_RATE_LIMIT=0.4 \
  ghcr.io/silentjma/kindle-novel-bridge:latest
```

### Update pipeline (GitHub Actions → ghcr → host)

The image is built and published **by GitHub Actions only**
(`.github/workflows/publish-image.yml`): every push to `main` (or a manual
workflow dispatch) builds the `linux/amd64` image and publishes it to the
package
`ghcr.io/silentjma/kindle-novel-bridge` with tags `latest` and `sha-<commit>`.
Images are never built or pushed from an operator machine.

To ship a change: push to `main`, wait for the Actions run to publish, then
pull the new image on the host.

### deploy.sh (pull-only, job-gated)

`deploy.sh` updates the container on the host **without ever building or
pushing images** — it only pulls a CI-published image. Because replacing the
container kills any crawl in progress, every deploy is gated on the bridge's
job state:

```bash
./deploy.sh --dry-run   # prints the gate decision (+ planned commands when proceeding), mutates nothing
./deploy.sh             # real deploy, only if the dry run said PROCEED
```

Heads-up before running it: the script ships with example defaults —
`SSH_TARGET=root@192.168.1.50` and
`DATA_VOLUME=/mnt/user/appdata/novel-bridge:/data` — and it needs `python3`
and `ssh` on the operator machine, plus `docker` and `curl` on the target
host. Set `SSH_TARGET`, `DATA_VOLUME`, `IMAGE`, `HOST_PORT` etc. for your
host; the example IP is not a real deployment target. It
also injects its own env defaults into the container (`NBR_DATA=/data`,
`NBR_RATE_LIMIT=0.4`, `NBR_CRAWL_TIMEOUT=3600`, `NBR_MAX_RESUME_ATTEMPTS=3`,
`NBR_SOURCE_COOLDOWN=3600`) — only the rate limit differs behaviorally from a
plain `docker run` (server default is off).

The gate works like this: if any job is `running`/`queued`, a `--dry-run`
refuses immediately (exit 3, zero mutations); a real run first waits a
bounded drain window (`MAX_DRAIN_MINUTES`, default 30) for the jobs to
finish, and refuses only if jobs are still active when the window expires.
Job state is re-checked immediately before the container is replaced. Full
details: [docs/deploy.md](docs/deploy.md).

### Building from source

The repository is public — clone it with Git or the GitHub CLI:

```bash
gh repo clone SilentJMA/kindle-novel-bridge
cd kindle-novel-bridge
docker build -t novel-bridge:local .
docker run -d --name novel-bridge --restart unless-stopped \
  -p 8765:8765 -v novel-bridge-data:/data novel-bridge:local
```

Or run without Docker (Python 3.12+, and `NBR_DATA` must point at a writable
directory — the `/data` default requires root):

```bash
pip install "lightnovel-crawler==4.14.0" "fastapi==0.168.3" "uvicorn==0.58.0"
NBR_DATA="$PWD/data" python -m uvicorn --host 0.0.0.0 --port 8765 server:app
```

(Versions pinned to match the Dockerfile — the search-result parsing is
sensitive to the lncrawl version. `--host 0.0.0.0` is required so the Kindle
can reach the server; `lncrawl` must be importable as `python -m lncrawl` by
the same interpreter.)

## Documentation

- [docs/how-to.md](docs/how-to.md) — using the web UI and the KOReader OPDS
  catalog: My books, the Add a novel card (Search providers and Paste URL tabs),
  Downloads (status pills, inline Stop/Resume/Restart/Delete, sorting, progress,
  Clear finished), Settings, and deleting books.
- [docs/deploy.md](docs/deploy.md) — Unraid deploy runbook, the job-gated
  `deploy.sh` procedure, and public-image pull instructions.

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md)
for the local setup, the 170-test suite, and the smoke checks. Security reports
belong in [SECURITY.md](SECURITY.md), not public issues.

## License

This project is licensed under **GPL-3.0-or-later**. The Docker image ships
[lightnovel-crawler](https://github.com/lncrawl/lightnovel-crawler), which is
GPL-3.0-or-later; the repository license keeps the combined distribution
compliant. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Security note

There is **no authentication** on the web UI or OPDS server — keep it on your
LAN only and do not port-forward `8765` to the internet.

Re-crawling the same novel downloads everything again (no incremental update
yet). For a "new chapters" refresh, queue the URL again and delete the old
book in **My books** (or in KOReader's **Delete books** section) once the new
EPUB is in place.
