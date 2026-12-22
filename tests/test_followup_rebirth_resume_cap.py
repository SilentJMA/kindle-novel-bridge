import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import make_job
from followup_support import count_zst, seed_chapter_cache

JOB_ID = "abc123def456"
PRODUCTION_JOB_ID = "efddc1985962"
FENRIREALM_URL = "https://fenrirealm.com/novel/absolute-regression"


def test_failed_status_stays_terminal_despite_validated_rebirth(env):
    env.seed_jobs([make_job(status="failed")])
    with pytest.raises(ValueError):
        env.server.update_job(JOB_ID, status="queued")
    assert "queued" not in env.server.JOB_TRANSITIONS["failed"]
    assert env.server.get_job(JOB_ID)["status"] == "failed"

    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{JOB_ID}/restart")
    assert response.status_code == 200
    assert env.server.get_job(JOB_ID)["status"] in ("queued", "running")


def test_restart_rebirth_preserves_record_fields_and_cache(env):
    env.seed_jobs([make_job(job_id=PRODUCTION_JOB_ID, status="failed",
                            fail_reason="source_error",
                            title="Absolute Regression",
                            url=FENRIREALM_URL,
                            log="previous crawl log")])
    run_dir = seed_chapter_cache(env, PRODUCTION_JOB_ID, 47)
    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{PRODUCTION_JOB_ID}/restart")
    assert response.status_code == 200

    job = env.server.get_job(PRODUCTION_JOB_ID)
    assert job["id"] == PRODUCTION_JOB_ID
    assert job["title"] == "Absolute Regression"
    assert job["url"] == FENRIREALM_URL
    assert "previous crawl log" in job["log"]
    assert job["status"] in ("queued", "running")
    assert job["resume_count"] == 1
    assert run_dir.is_dir()
    assert count_zst(run_dir) == 47

    assert len(env.calls["threads"]) == 1
    thread = env.calls["threads"][0]
    assert thread["target"] is env.server.run_job
    assert thread["kwargs"].get("resume") is True

    seen = {}

    def handler(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        seen["cwd"] = Path(kwargs["cwd"])
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")

    env.calls["handler"] = handler
    thread["target"](*thread["args"], **thread["kwargs"])
    assert "--resume" in seen["cmd"]
    assert seen["cwd"] == run_dir


def test_resume_requeue_at_cap_rejected_409(env):
    env.seed_jobs([make_job(status="paused", resume_count=3)])
    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{JOB_ID}/resume")
    assert response.status_code == 409
    job = env.server.get_job(JOB_ID)
    assert job["status"] == "paused"
    assert job["resume_count"] == 3
    assert env.calls["threads"] == []


def test_resume_requeue_below_cap_increments_count(env):
    env.seed_jobs([make_job(status="paused", resume_count=1)])
    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{JOB_ID}/resume")
    assert response.status_code == 200
    job = env.server.get_job(JOB_ID)
    assert job["status"] in ("queued", "running")
    assert job["resume_count"] == 2
    assert len(env.calls["threads"]) == 1
    assert env.calls["threads"][0]["kwargs"].get("resume") is True


def test_resume_requeue_cap_env_override(make_env):
    env = make_env(NBR_MAX_RESUME_ATTEMPTS="1")
    env.seed_jobs([make_job(status="paused", resume_count=1)])
    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{JOB_ID}/resume")
    assert response.status_code == 409
    assert env.server.get_job(JOB_ID)["status"] == "paused"
    assert env.calls["threads"] == []

    env2 = make_env(NBR_MAX_RESUME_ATTEMPTS="1")
    env2.seed_jobs([make_job(status="paused", resume_count=0)])
    client2 = TestClient(env2.server.app)
    response2 = client2.post(f"/api/jobs/{JOB_ID}/resume")
    assert response2.status_code == 200
    assert env2.server.get_job(JOB_ID)["resume_count"] == 1
    assert len(env2.calls["threads"]) == 1
