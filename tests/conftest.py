import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def make_job(job_id="abc123def456",
             url="https://fenrirealm.com/novel/absolute-regression",
             status="queued", **overrides):
    job = {
        "id": job_id,
        "url": url,
        "title": "Absolute Regression",
        "novel_id": "",
        "status": status,
        "created": 1000.0,
        "finished": None,
        "log": "",
        "resume_count": 0,
    }
    job.update(overrides)
    return job


@pytest.fixture
def make_env(tmp_path, monkeypatch):
    def _make(**env_vars):
        monkeypatch.setenv("NBR_DATA", str(tmp_path))
        for key, value in env_vars.items():
            monkeypatch.setenv(key, value)
        sys.modules.pop("server", None)
        import server as module

        calls = {"cmds": [], "threads": [], "handler": None}

        class FakeThread:
            def __init__(self, target=None, args=(), kwargs=None, daemon=None):
                calls["threads"].append({
                    "target": target,
                    "args": tuple(args),
                    "kwargs": dict(kwargs or {}),
                })

            def start(self):
                pass

        def fake_run(cmd, **kwargs):
            calls["cmds"].append({"cmd": list(cmd), **kwargs})
            if calls["handler"] is not None:
                return calls["handler"](cmd, **kwargs)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        monkeypatch.setattr(module.subprocess, "run", fake_run)
        thread_owner = module if hasattr(module, "Thread") else module.threading
        monkeypatch.setattr(thread_owner, "Thread", FakeThread)

        def seed_jobs(jobs):
            (tmp_path / "jobs.json").write_text(json.dumps({"jobs": jobs}))

        return SimpleNamespace(server=module, calls=calls, data=tmp_path,
                               seed_jobs=seed_jobs)

    return _make


@pytest.fixture
def env(make_env):
    return make_env()
