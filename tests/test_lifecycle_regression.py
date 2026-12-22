import subprocess
import time
from pathlib import Path

from conftest import make_job

JOB_ID = "abc123def456"
NOVELBUDDY_URL = "https://novelbuddy.com/absolute-regression/"


def test_requeued_resume_crawl_reuses_work_dir_end_to_end(env):
    job = make_job(status="running")
    env.seed_jobs([job])
    run_dir = env.data / "work" / job["id"]
    run_dir.mkdir(parents=True)
    cached = run_dir / "chapter-1.json"
    cached.write_text("cached chapter data")
    env.server.cleanup_stale_jobs()
    assert len(env.calls["threads"]) == 1
    thread = env.calls["threads"][0]
    assert thread["kwargs"].get("resume") is True

    seen = {}

    def handler(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        seen["cwd"] = Path(kwargs["cwd"])
        seen["home"] = kwargs["env"]["HOME"]
        seen["cache_during_run"] = cached.read_text()
        (Path(kwargs["cwd"]) / "absolute-regression.epub").write_bytes(b"PK\x03\x04 fake")
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    env.calls["handler"] = handler
    thread["target"](*thread["args"], **thread["kwargs"])

    assert "--resume" in seen["cmd"]
    assert seen["cwd"] == run_dir
    assert seen["home"] == str(run_dir)
    assert seen["cache_during_run"] == "cached chapter data"
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "done"
    assert (env.data / "library" / "absolute-regression.epub").is_file()
    assert not run_dir.exists()


def test_timeout_requeue_under_cap_survives_restart_with_cache_intact(env):
    job = make_job(status="queued")
    env.seed_jobs([job])
    run_dir = env.data / "work" / job["id"]
    run_dir.mkdir(parents=True)
    cached = run_dir / "chapter-1.json"
    cached.write_text("cached chapter data")

    def handler(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    env.calls["handler"] = handler
    env.server.run_job(job["id"])
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "queued"
    assert saved["resume_count"] == 1
    assert len(env.calls["threads"]) == 1
    assert env.calls["threads"][0]["kwargs"].get("resume") is True
    assert str(run_dir) in saved["log"]
    assert cached.read_text() == "cached chapter data"

    env.calls["threads"].clear()
    env.server.cleanup_stale_jobs()
    again = env.server.get_job(job["id"])
    assert again["status"] == "queued"
    assert again["resume_count"] == 2
    assert len(env.calls["threads"]) == 1
    assert env.calls["threads"][0]["kwargs"].get("resume") is True
    assert run_dir.is_dir()
    assert cached.read_text() == "cached chapter data"


def test_timeout_under_cap_requeues_resume_in_same_work_dir_cache_intact(env):
    job = make_job(status="queued")
    env.seed_jobs([job])
    run_dir = env.data / "work" / job["id"]
    run_dir.mkdir(parents=True)
    cached = run_dir / "chapter-1.json"
    cached.write_text("cached chapter data")

    def timeout_handler(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    env.calls["handler"] = timeout_handler
    env.server.run_job(job["id"])
    assert len(env.calls["threads"]) == 1
    thread = env.calls["threads"][0]
    assert thread["target"] is env.server.run_job
    assert thread["kwargs"].get("resume") is True

    seen = {}

    def resume_handler(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        seen["cwd"] = Path(kwargs["cwd"])
        seen["home"] = kwargs["env"]["HOME"]
        seen["cache_during_run"] = cached.read_text()
        (Path(kwargs["cwd"]) / "absolute-regression.epub").write_bytes(b"PK\x03\x04 fake")
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    env.calls["handler"] = resume_handler
    thread["target"](*thread["args"], **thread["kwargs"])

    assert "--resume" in seen["cmd"]
    assert seen["cwd"] == run_dir
    assert seen["home"] == str(run_dir)
    assert seen["cache_during_run"] == "cached chapter data"
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "done"
    assert (env.data / "library" / "absolute-regression.epub").is_file()


def test_timeout_at_cap_fails_cache_kept_no_requeue(env):
    job = make_job(status="queued", resume_count=3)
    env.seed_jobs([job])
    run_dir = env.data / "work" / job["id"]
    run_dir.mkdir(parents=True)
    cached = run_dir / "chapter-1.json"
    cached.write_text("cached chapter data")

    def handler(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    env.calls["handler"] = handler
    env.server.run_job(job["id"])
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "failed"
    assert saved["fail_reason"] == "timeout"
    assert "cap" in saved["log"].lower()
    assert str(run_dir) in saved["log"]
    assert env.calls["threads"] == []
    assert run_dir.is_dir()
    assert cached.read_text() == "cached chapter data"


def test_terminal_timeout_log_makes_no_false_automatic_resume_claim(env):
    job = make_job(status="queued", resume_count=3)
    env.seed_jobs([job])
    run_dir = env.data / "work" / job["id"]
    run_dir.mkdir(parents=True)

    def handler(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    env.calls["handler"] = handler
    env.server.run_job(job["id"])
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "failed"
    log = saved["log"].lower()
    assert "resumes automatically" not in log
    assert "next server start" not in log
    assert "automatically" not in log
    assert "resume_count" in saved["log"]
    assert str(run_dir) in saved["log"]


def test_capped_job_never_requeued_across_restarts(env):
    env.seed_jobs([make_job(status="running", resume_count=3)])
    run_dir = env.data / "work" / JOB_ID
    run_dir.mkdir(parents=True)
    cached = run_dir / "chapter-1.json"
    cached.write_text("cached chapter data")
    for _ in range(3):
        env.server.cleanup_stale_jobs()
        saved = env.server.get_job(JOB_ID)
        assert saved["status"] == "failed"
        assert "cap" in saved["log"].lower()
    assert env.calls["threads"] == []
    assert cached.read_text() == "cached chapter data"


def test_source_health_recovers_after_successful_crawl(env):
    env.seed_jobs([
        make_job(url=NOVELBUDDY_URL, status="failed",
                 fail_reason="source_error", finished=time.time()),
        make_job(job_id="fff999bbb", url=NOVELBUDDY_URL, status="done",
                 finished=time.time()),
    ])
    job = env.server.add_job(NOVELBUDDY_URL)
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "queued"
    assert len(env.calls["threads"]) == 1
