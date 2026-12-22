import subprocess
from pathlib import Path

from conftest import make_job

JOB_ID = "abc123def456"


def test_startup_requeues_running_job_with_resume_flag(env):
    env.seed_jobs([make_job(status="running")])
    env.server.cleanup_stale_jobs()
    job = env.server.get_job(JOB_ID)
    assert job["status"] == "queued"
    assert job["resume_count"] == 1
    assert "interrupted" in job["log"]
    assert len(env.calls["threads"]) == 1
    thread = env.calls["threads"][0]
    assert thread["target"] is env.server.run_job
    assert thread["kwargs"].get("resume") is True


def test_startup_requeues_queued_job_with_resume_flag(env):
    env.seed_jobs([make_job(status="queued")])
    env.server.cleanup_stale_jobs()
    job = env.server.get_job(JOB_ID)
    assert job["status"] == "queued"
    assert job["resume_count"] == 1
    assert len(env.calls["threads"]) == 1
    assert env.calls["threads"][0]["kwargs"].get("resume") is True


def test_resume_of_already_interrupted_job_at_startup(env):
    env.seed_jobs([make_job(status="interrupted", log="previous crawl died")])
    env.server.cleanup_stale_jobs()
    job = env.server.get_job(JOB_ID)
    assert job["status"] == "queued"
    assert job["resume_count"] == 1
    assert len(env.calls["threads"]) == 1
    assert env.calls["threads"][0]["kwargs"].get("resume") is True


def test_resume_command_reuses_work_dir_and_home(env):
    job = make_job(status="queued", resume_count=1)
    env.seed_jobs([job])
    run_dir = env.data / "work" / job["id"]
    run_dir.mkdir(parents=True)
    cached = run_dir / "chapter-1.json"
    cached.write_text("cached chapter data")
    seen = {}

    def handler(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        seen["cwd"] = Path(kwargs["cwd"])
        seen["home"] = kwargs["env"]["HOME"]
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")

    env.calls["handler"] = handler
    env.server.run_job(job["id"], resume=True)
    assert "--resume" in seen["cmd"]
    assert seen["cwd"] == run_dir
    assert seen["home"] == str(run_dir)
    assert cached.read_text() == "cached chapter data"


def test_resume_attempt_is_logged_with_count(env):
    env.seed_jobs([make_job(status="running", resume_count=1)])
    env.server.cleanup_stale_jobs()
    job = env.server.get_job(JOB_ID)
    assert "attempt 2/3" in job["log"]
