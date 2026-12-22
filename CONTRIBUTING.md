# Contributing

Thanks for helping improve Novel Bridge. The project is a small, self-hosted
FastAPI service with a vanilla HTML/CSS/JS UI; keep changes focused and
preserve the existing behavior and confirmations.

## Local setup

Requirements: Python 3.12+, Docker (optional), and Node.js only if you want to
syntax-check the client script.

```bash
git clone https://github.com/SilentJMA/kindle-novel-bridge.git
cd kindle-novel-bridge
python3 -m venv .venv
. .venv/bin/activate
pip install "lightnovel-crawler==4.14.0" "typer==0.29.5" \
  "fastapi==0.168.3" "uvicorn==0.58.0" pytest httpx
python -m pytest tests/ -q
```

Expected: **170 passed** on the current `main`.

Run the app locally with throwaway data:

```bash
NBR_DATA="$PWD/data" python -m uvicorn --host 127.0.0.1 --port 8765 server:app
```

Open `http://127.0.0.1:8765/`. The OPDS catalog is `/opds`.

UI checks:

```bash
node --check ui/app.js
bash scripts/smoke-web-ui.sh
```

## Pull requests

- Keep each pull request focused; include tests for behavior changes.
- Update `README.md` or `docs/` and screenshots when the UI changes.
- Do not include real credentials, personal library files, LAN addresses,
  deployment hostnames, or private paths.
- Do not vendor a new framework or a large dependency for a small UI change.
- Match the existing style: plain language, self-explanatory names, no
  narration comments.
- Run the full suite and the UI smoke before opening the pull request.
- By contributing, you agree that your contribution is licensed under
  GPL-3.0-or-later.

## Security

Do not report vulnerabilities in a public issue. See [SECURITY.md](SECURITY.md).

## License

The project is GPL-3.0-or-later. See [LICENSE](LICENSE) and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
