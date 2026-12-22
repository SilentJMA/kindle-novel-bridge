#!/usr/bin/env python3
"""Regenerate the SOURCES table in server.py from lncrawl's source metadata.

    python3 scripts/generate_providers.py            rewrite server.py
    python3 scripts/generate_providers.py --check    exit 0 if server.py matches

Entry order follows `lncrawl sources list -o json` (English, enabled). Within one
source module (same file stem) the lexicographically smallest mirror URL carries
the bare stem as id; the remaining mirrors get -2, -3, ... so ids stay unique and
stable across regenerations.
"""

import ast
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_PY = REPO_ROOT / "server.py"


def lncrawl_sources() -> list:
    proc = subprocess.run(
        [sys.executable, "-m", "lncrawl", "sources", "list", "-o", "json"],
        capture_output=True, text=True, check=True,
    )
    return json.loads(proc.stdout)


def stem_of(source: dict) -> str:
    return source["file"].rsplit("/", 1)[-1][:-3]


def build_sources(items: list) -> list:
    enabled_en = [s for s in items
                  if s.get("language") == "en" and not s.get("disabled")]
    groups = {}
    for s in enabled_en:
        groups.setdefault(stem_of(s), []).append(s)
    id_of = {}
    for stem, members in groups.items():
        for rank, member in enumerate(sorted(members, key=lambda m: m["url"])):
            id_of[(stem, member["url"])] = (
                stem if rank == 0 else f"{stem}-{rank + 1}")
    sources = []
    for s in enabled_en:
        stem = stem_of(s)
        name = stem.replace("_", " ").replace("-", " ").title()
        if len(groups[stem]) > 1:
            name = f"{name} ({urlparse(s['url']).netloc})"
        sources.append({
            "id": id_of[(stem, s["url"])],
            "name": name,
            "url": s["url"],
            "searchable": bool(s.get("features", {}).get("Search")),
            "language": s["language"],
        })
    return sources


def render(sources: list) -> str:
    lines = ["SOURCES = ["]
    for s in sources:
        lines.append(f"    {s!r},")
    lines.append("]")
    return "\n".join(lines) + "\n"


def sources_span(text: str) -> tuple:
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "SOURCES"
                for t in node.targets):
            return node.lineno - 1, node.end_lineno
    raise SystemExit("no SOURCES assignment found in server.py")


def main() -> int:
    check = "--check" in sys.argv[1:]
    sources = build_sources(lncrawl_sources())
    block = render(sources)
    text = SERVER_PY.read_text()
    start, end = sources_span(text)
    lines = text.splitlines(keepends=True)
    current = "".join(lines[start:end])
    if check:
        if current == block:
            print(f"OK: server.py SOURCES matches lncrawl "
                  f"({len(sources)} English providers)")
            return 0
        print(f"DRIFT: server.py SOURCES differs from lncrawl output "
              f"({len(sources)} English providers expected); "
              f"run scripts/generate_providers.py to regenerate")
        return 1
    SERVER_PY.write_text("".join(lines[:start]) + block + "".join(lines[end:]))
    print(f"rewrote server.py SOURCES: {len(sources)} English providers")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
