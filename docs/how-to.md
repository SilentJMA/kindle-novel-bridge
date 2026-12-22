# How-to: web UI & KOReader catalog

Everything here assumes the bridge is running and reachable at
`http://<server-ip>:8765` (see the [README](../README.md) for install).
Screenshots show the current UI.

## The web UI at a glance

Open `http://<server-ip>:8765/` in any browser on your LAN.

![Web UI — KOReader catalog URL with Copy, My Books, the Add a novel card with Search providers and Paste URL tabs, Downloads with status pills, Settings (collapsed)](images/ui-home.png)

The page is one scrolling view with a header bar and four cards:

1. **KOReader catalog bar** — shows the exact OPDS catalog URL for your server
   (`http://<server-ip>:8765/opds`) with a **Copy** button. Paste that into
   KOReader when you add the catalog.
2. **My books** — every finished EPUB, with the count in the card header. Each
   row has **EPUB** (download the file), **Edit details** and **Delete**, grouped
   on the right.
3. **Add a novel** — one card with two tabs: **Search providers** (title search
   across the lncrawl providers, with an optional provider picker) and
   **Paste URL** (queue a novel page URL without searching). The page opens on
   **Search providers**.
4. **Downloads** — every download, sorted active-first, with a status pill,
   inline controls (Stop, Resume, Restart, Delete), progress bars for running and
   paused downloads, a **Clear finished** button, and per-download logs.
   Auto-refreshes every 5 seconds.
5. **Settings** — a collapsed card at the bottom with the FlareSolverr
   connection and the full list of providers.

## My books

Every finished EPUB is listed with its title, author, size and add date.

- **EPUB** — download the file to your computer.
- **Edit details** — open a small form to change the **Title** and **Author**
  as they appear in the web UI and in the OPDS catalog, then **Save details**
  (or **Cancel**). Enter at least a title or an author.
- **Delete** — remove the book from the server. A confirmation dialog appears
  first; **Delete book** removes the EPUB and its saved title/author details.

Deleting a book is permanent. The KOReader catalog's **Delete books** section
(see below) removes the same files from the Kindle side.

## Searching providers

The full provider list in **Settings** has **244 English providers**; the
underlying lncrawl catalog holds 300+ sources in total, across languages. The
**Provider** dropdown lists the 35 that support title search; the rest are
paste-URL providers.

1. Open the **Add a novel** card and select the **Search providers** tab (it is
   selected by default).
2. Type a novel title (e.g. `martial world`) into **Novel title**.
3. Optionally pick a single provider from the **Provider** dropdown (only
   title-searchable sources are listed; leave **All providers** to search
   everything).
4. Click **Search** (or press Enter). Searching can take up to ~90 seconds
   (the server's search timeout).
5. Each result shows the title and source host with a **Queue** button — click
   it to queue the crawl. A toast confirms "Queued — watch Downloads below".

Providers without title search are not in the dropdown; use the paste-URL flow
for those (they are still listed under **Settings** and in the Kindle catalog).

## Add a novel by URL (Paste URL tab)

Use the **Paste URL** tab of the **Add a novel** card for sources that don't
support title search (Royal Road, Scribble Hub, WuxiaWorld, fenrirealm.com, …)
or when you already have the exact novel page open.

![Add a novel card — Paste URL tab: Novel page URL, optional Title, Queue download](images/ui-paste-url.png)

1. Open the **Add a novel** card and select the **Paste URL** tab.
2. Paste the full novel page URL (e.g.
   `https://www.royalroad.com/fiction/…`) into **Novel page URL**.
3. Optionally enter a **Title**; leave it empty to use the page title.
4. Click **Queue download** (or press Enter).

The download appears under **Downloads** right away, first as `queued`, then
`running`. You can also queue straight from a provider search result above.

The same flow works **from the Kindle**: in the KOReader catalog, paste the
novel URL into the catalog *Search* field — the bridge detects the URL and
queues that exact source page.

## Downloads

The **Downloads** card lists recent downloads sorted active-first: `running`,
then `queued`, `paused`, `failed` (and `interrupted`), then `done`, with the
newest first inside each group. Each row shows a status pill, the title, the
create time and the controls for that status inline on the right, with progress
below. Progress bars appear only on `running` (a moving indeterminate bar while
the chapter count is still unknown, then a determinate bar) and on `paused` (a
muted static bar). `queued`, `failed`, `done` and `interrupted` rows have no
progress bar. Expand **Log** for the crawler output.

When at least one finished download exists, a **Clear finished** button appears
in the card header. Click it, confirm once, and every `done` entry is removed
from the list; the books themselves stay in **My books**.

The statuses are plain words:

| Status | Meaning |
| --- | --- |
| `queued` | Waiting to start |
| `running` | Crawl in progress |
| `paused` | Stopped by you; the chapter cache is kept |
| `done` | EPUB finished — now in My books |
| `failed` | Crawl failed (open the log for the reason) — including instantly, when the source is in cooldown after recent site-error failures (`NBR_SOURCE_COOLDOWN`); the log names alternate sources to try |
| `interrupted` | Server restarted or crawl timed out; auto-resume is attempted |

Controls depend on the status:

- **Stop** — pauses a `running` download. The crawler is terminated; cached
  chapters are kept.
- **Resume** — continues a `paused` download with the crawler's resume mode.
  The number of resumes is capped by `NBR_MAX_RESUME_ATTEMPTS`.
- **Restart** — retries a `failed` (or `interrupted`) download, re-queuing it
  under the same id with the chapter cache intact.
- **Delete** — removes a `paused`, `failed`, `interrupted` or `done` entry,
  after a confirmation dialog.

A `done` entry shows a finished label: "Finished — book saved to My books", or
"Finished — book removed from My books" once the EPUB is deleted from **My
books**. Deleting a `done` entry only removes it from the Downloads list (and
its cache); it never deletes the book.

Delete scope: a `running` or `queued` download cannot be deleted — click
**Stop** first, then **Delete**. Deleting a non-finished download also removes
its cached chapters and cannot be undone.

Expand **Log** to read the crawler output for that download. Long novels can
take an hour or more; the crawl timeout defaults to 1 hour
(`NBR_CRAWL_TIMEOUT`). If a crawl is interrupted (restart/timeout), the bridge
automatically re-queues it with the crawler's resume mode, up to
`NBR_MAX_RESUME_ATTEMPTS` attempts — the chapter cache is preserved between
attempts. Exception: if the source is currently in cooldown after recent
site-error failures (`NBR_SOURCE_COOLDOWN`), the download is not resumed — and
new downloads against that source fail fast with a log message naming
alternate sources.

## Settings

Open the **Settings** card from the bottom of the page.

- **FlareSolverr** — enable it, set the **Host** and **Port** of a running
  FlareSolverr instance, then **Save settings**. **Test connection** checks it
  within a bounded wait (~10 s) and shows `ok` or an error status. FlareSolverr
  solves anti-bot checks for protected sources.
- **Sources — all providers** — the full provider list (name and host) with a
  filter box, plus a count of how many providers are searchable. Providers
  marked `unhealthy` recently failed with a site error. **Search** on a
  searchable provider fills the provider picker and jumps back to the search
  form.

## KOReader OPDS setup (on the Kindle)

1. Find the server's IP address: run `hostname -I` on the Docker host, or check
   your router's client list. A fixed/DHCP-reserved IP (e.g. `192.168.1.50`)
   is recommended so the catalog URL keeps working. The web UI shows the full
   catalog URL with a **Copy** button — handy for typing it on the Kindle.
2. On the Kindle, open **KOReader** and go to the search menu (magnifier icon)
   → **OPDS catalog** (on some versions: top menu → **Search / OPDS catalog**).
   Menu names vary between KOReader versions.
3. Add a new catalog with the URL `http://<server-ip>:8765/opds`.
4. Browse the catalog:
   - **All novels** — everything already downloaded. Tap a book to download
     the EPUB into your KOReader library.
   - **Search** (magnifier in the catalog) — type a title; results from the
     providers come back. Tap a result to queue the download — you get a tiny
     queued EPUB as instant confirmation.
   - **Paste a novel URL as the search query** to queue that exact source page.
   - **Sources** — browse the 244 English providers (300+ lncrawl sources overall); searchable
     providers offer their own search, the others ask you to paste a novel URL.
   - **Downloads** — live crawl status as plain words (see the statuses above).
   - **Delete books** — tap a book to remove it from the server.

The browse labels come from the OPDS feed the server publishes; in the current
build the status section is titled "Downloads in progress" and the provider
list "Sources (browse providers)". Both are the same sections described above.

## Notes & limits

- **No authentication** — keep the server on your LAN only; do not
  port-forward `8765`.
- **No incremental updates** — re-queueing the same novel downloads everything
  again; delete the old book in My books (or on the Kindle) after the new EPUB
  arrives.
- **Rate-limited sources** — if a source blocks or throttles you, set
  `NBR_RATE_LIMIT` (e.g. `0.4`) to slow the crawler down; see the README's
  configuration table.
