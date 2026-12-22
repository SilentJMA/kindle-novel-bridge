import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import make_job
from followup_support import count_zst, seed_chapter_cache

JOB_ID = "abc123def456"


def test_pause_endpoint_marks_running_job_paused_and_keeps_cache(env):
    env.seed_jobs([make_job(status="running")])
    run_dir = seed_chapter_cache(env, JOB_ID, 3)
    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{JOB_ID}/pause")
    assert response.status_code == 200
    assert env.server.get_job(JOB_ID)["status"] == "paused"
    listed = {j["id"]: j for j in client.get("/api/jobs").json()["jobs"]}
    assert listed[JOB_ID]["status"] == "paused"
    assert run_dir.is_dir()
    assert count_zst(run_dir) == 3
    assert env.calls["threads"] == []
    assert env.server.get_job(JOB_ID)["resume_count"] == 0


def test_pause_rejected_for_non_running_job_states(env):
    env.seed_jobs([make_job(status="queued"),
                   make_job(job_id="ddd222aaa", status="done"),
                   make_job(job_id="eee333bbb", status="failed")])
    client = TestClient(env.server.app)
    for job_id in (JOB_ID, "ddd222aaa", "eee333bbb"):
        response = client.post(f"/api/jobs/{job_id}/pause")
        assert 400 <= response.status_code < 500
    assert env.server.get_job(JOB_ID)["status"] == "queued"
    assert env.server.get_job("ddd222aaa")["status"] == "done"
    assert env.server.get_job("eee333bbb")["status"] == "failed"
    assert env.calls["threads"] == []


def test_pause_unknown_job_returns_404(env):
    env.seed_jobs([make_job(status="running")])
    client = TestClient(env.server.app)
    response = client.post("/api/jobs/missing123/pause")
    assert response.status_code == 404
    assert env.server.get_job(JOB_ID)["status"] == "running"


def test_paused_job_survives_simulated_restart_without_auto_requeue(env):
    env.seed_jobs([make_job(status="running")])
    run_dir = seed_chapter_cache(env, JOB_ID, 5)
    client = TestClient(env.server.app)
    assert client.post(f"/api/jobs/{JOB_ID}/pause").status_code == 200
    assert env.server.get_job(JOB_ID)["status"] == "paused"

    env.server.cleanup_stale_jobs()

    job = env.server.get_job(JOB_ID)
    assert job["status"] == "paused"
    assert job["resume_count"] == 0
    assert env.calls["threads"] == []
    assert run_dir.is_dir()
    assert count_zst(run_dir) == 5


def test_paused_seeded_job_untouched_by_startup_cleanup(env):
    env.seed_jobs([make_job(status="paused")])
    run_dir = seed_chapter_cache(env, JOB_ID, 2)
    env.server.cleanup_stale_jobs()
    job = env.server.get_job(JOB_ID)
    assert job["status"] == "paused"
    assert job["resume_count"] == 0
    assert env.calls["threads"] == []
    assert count_zst(run_dir) == 2


def test_resume_endpoint_requeues_paused_job_with_resume_flag(env):
    env.seed_jobs([make_job(status="running")])
    run_dir = seed_chapter_cache(env, JOB_ID, 4)
    client = TestClient(env.server.app)
    assert client.post(f"/api/jobs/{JOB_ID}/pause").status_code == 200
    response = client.post(f"/api/jobs/{JOB_ID}/resume")
    assert response.status_code == 200
    job = env.server.get_job(JOB_ID)
    assert job["status"] in ("queued", "running")
    assert job["resume_count"] == 1
    assert len(env.calls["threads"]) == 1
    thread = env.calls["threads"][0]
    assert thread["target"] is env.server.run_job
    assert thread["kwargs"].get("resume") is True

    seen = {}

    def handler(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        seen["cwd"] = Path(kwargs["cwd"])
        seen["home"] = kwargs["env"]["HOME"]
        seen["zst_during_run"] = count_zst(kwargs["cwd"])
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")

    env.calls["handler"] = handler
    thread["target"](*thread["args"], **thread["kwargs"])

    assert "--resume" in seen["cmd"]
    assert seen["cwd"] == run_dir
    assert seen["home"] == str(run_dir)
    assert seen["zst_during_run"] == 4


def test_resume_rejected_for_non_paused_job_states(env):
    env.seed_jobs([make_job(status="running"),
                   make_job(job_id="ddd222aaa", status="done"),
                   make_job(job_id="eee333bbb", status="failed")])
    client = TestClient(env.server.app)
    for job_id in (JOB_ID, "ddd222aaa", "eee333bbb"):
        response = client.post(f"/api/jobs/{job_id}/resume")
        assert 400 <= response.status_code < 500
    assert env.server.get_job(JOB_ID)["status"] == "running"
    assert env.server.get_job("ddd222aaa")["status"] == "done"
    assert env.server.get_job("eee333bbb")["status"] == "failed"
    assert env.calls["threads"] == []


def test_resume_unknown_job_returns_404(env):
    env.seed_jobs([make_job(status="paused")])
    client = TestClient(env.server.app)
    response = client.post("/api/jobs/missing123/resume")
    assert response.status_code == 404
    assert env.server.get_job(JOB_ID)["status"] == "paused"
    assert env.calls["threads"] == []
