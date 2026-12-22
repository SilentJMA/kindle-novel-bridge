import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def wait_until(predicate, timeout=10.0, interval=0.05):
    deadline = time.monotonic() + timeout
    while True:
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return False
        select.select([], [], [], interval)


def process_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def seed_cache_at(data_dir, job_id, count, novel_id="novel1"):
    run_dir = Path(data_dir) / "work" / job_id
    chapters = run_dir / ".lncrawl" / "novels" / novel_id / "chapters"
    chapters.mkdir(parents=True, exist_ok=True)
    for serial in range(1, count + 1):
        (chapters / f"{serial:06d}.zst").write_bytes(b"zst-chapter")
    return run_dir


def seed_chapter_cache(env, job_id, count, novel_id="novel1"):
    return seed_cache_at(env.data, job_id, count, novel_id)


def seed_jobs_at(data_dir, jobs):
    (Path(data_dir) / "jobs.json").write_text(json.dumps({"jobs": jobs}))


def count_zst(run_dir):
    return len(list(Path(run_dir).rglob("*.zst")))


def reload_server():
    sys.modules.pop("server", None)
    import server
    return server


@pytest.fixture
def plain_server(tmp_path, monkeypatch):
    monkeypatch.setenv("NBR_DATA", str(tmp_path))
    sys.modules.pop("server", None)
    import server as module
    return module


def lncrawl_en_sources():
    proc = subprocess.run(
        [sys.executable, "-m", "lncrawl", "sources", "list", "-o", "json"],
        capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, proc.stderr[-500:]
    entries = json.loads(proc.stdout)
    return [s for s in entries
            if s.get("language") == "en" and not s.get("disabled")]


def refuse_connections(monkeypatch):
    import importlib
    socket_module = importlib.import_module("socket")
    calls = []

    def fake_create_connection(address, timeout=None, *args, **kwargs):
        calls.append({"address": address, "timeout": timeout})
        raise ConnectionRefusedError("refused by test double")

    monkeypatch.setattr(socket_module, "create_connection",
                        fake_create_connection)
    return calls
