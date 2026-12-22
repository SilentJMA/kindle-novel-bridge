import subprocess
from pathlib import Path

from conftest import make_job


def _seed_with_cache(env, status="queued"):
    job = make_job(status=status)
    env.seed_jobs([job])
    run_dir = env.data / "work" / job["id"]
    run_dir.mkdir(parents=True)
    cached = run_dir / "chapter-1.json"
    cached.write_text("cached chapter data")
    return job, run_dir, cached


def test_failed_job_preserves_chapter_cache(env):
    job, run_dir, cached = _seed_with_cache(env)
    env.calls["handler"] = lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 1, stdout="", stderr="crawler exploded")
    env.server.run_job(job["id"])
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "failed"
    assert run_dir.is_dir()
    assert cached.read_text() == "cached chapter data"


def test_timeout_preserves_chapter_cache(env):
    job, run_dir, cached = _seed_with_cache(env)

    def handler(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))

    env.calls["handler"] = handler
    env.server.run_job(job["id"])
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "queued"
    assert saved["resume_count"] == 1
    assert "timed out" in saved["log"]
    assert run_dir.is_dir()
    assert cached.read_text() == "cached chapter data"


def test_crash_preserves_chapter_cache(env):
    job, run_dir, cached = _seed_with_cache(env)

    def handler(cmd, **kw):
        raise RuntimeError("crawler crashed")

    env.calls["handler"] = handler
    env.server.run_job(job["id"])
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "failed"
    assert run_dir.is_dir()
    assert cached.read_text() == "cached chapter data"


def test_done_clears_cache_only_after_epub_move(env):
    job, run_dir, cached = _seed_with_cache(env)

    def handler(cmd, **kw):
        (Path(kw["cwd"]) / "absolute-regression.epub").write_bytes(b"PK\x03\x04 fake")
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    env.calls["handler"] = handler
    env.server.run_job(job["id"])
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "done"
    assert (env.data / "library" / "absolute-regression.epub").is_file()
    assert not run_dir.exists()
