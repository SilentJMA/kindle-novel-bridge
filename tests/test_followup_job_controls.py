import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import make_job
from followup_support import count_zst, seed_chapter_cache

JOB_ID = "abc123def456"
PRODUCTION_JOB_ID = "efddc1985962"


def test_restart_of_failed_job_reuses_work_dir_and_passes_resume_flag(env):
    env.seed_jobs([make_job(job_id=PRODUCTION_JOB_ID, status="failed",
                            fail_reason="source_error")])
    run_dir = seed_chapter_cache(env, PRODUCTION_JOB_ID, 47)
    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{PRODUCTION_JOB_ID}/restart")
    assert response.status_code == 200
    job = env.server.get_job(PRODUCTION_JOB_ID)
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
    assert seen["zst_during_run"] == 47


def test_restart_of_interrupted_job_requeues_with_resume_flag(env):
    env.seed_jobs([make_job(status="interrupted")])
    run_dir = seed_chapter_cache(env, JOB_ID, 2)
    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{JOB_ID}/restart")
    assert response.status_code == 200
    job = env.server.get_job(JOB_ID)
    assert job["status"] in ("queued", "running")
    assert len(env.calls["threads"]) == 1
    assert env.calls["threads"][0]["kwargs"].get("resume") is True
    assert count_zst(run_dir) == 2


def test_restart_respects_resume_cap_default(env):
    env.seed_jobs([make_job(status="failed", resume_count=3)])
    run_dir = seed_chapter_cache(env, JOB_ID, 3)
    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{JOB_ID}/restart")
    assert 400 <= response.status_code < 500
    job = env.server.get_job(JOB_ID)
    assert job["status"] == "failed"
    assert job["resume_count"] == 3
    assert env.calls["threads"] == []
    assert count_zst(run_dir) == 3


def test_restart_respects_resume_cap_env_override(make_env):
    env = make_env(NBR_MAX_RESUME_ATTEMPTS="1")
    env.seed_jobs([make_job(status="failed", resume_count=1)])
    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{JOB_ID}/restart")
    assert 400 <= response.status_code < 500
    assert env.server.get_job(JOB_ID)["status"] == "failed"
    assert env.calls["threads"] == []

    env2 = make_env(NBR_MAX_RESUME_ATTEMPTS="1")
    env2.seed_jobs([make_job(status="failed", resume_count=0)])
    client2 = TestClient(env2.server.app)
    response2 = client2.post(f"/api/jobs/{JOB_ID}/restart")
    assert response2.status_code == 200
    assert len(env2.calls["threads"]) == 1
    assert env2.calls["threads"][0]["kwargs"].get("resume") is True


def test_restart_rejected_for_active_or_terminal_jobs(env):
    env.seed_jobs([make_job(status="running"),
                   make_job(job_id="ddd222aaa", status="done")])
    client = TestClient(env.server.app)
    for job_id in (JOB_ID, "ddd222aaa"):
        response = client.post(f"/api/jobs/{job_id}/restart")
        assert 400 <= response.status_code < 500
    assert env.server.get_job(JOB_ID)["status"] == "running"
    assert env.server.get_job("ddd222aaa")["status"] == "done"
    assert env.calls["threads"] == []


def test_restart_unknown_job_returns_404(env):
    env.seed_jobs([make_job(status="failed")])
    client = TestClient(env.server.app)
    response = client.post("/api/jobs/missing123/restart")
    assert response.status_code == 404
    assert env.calls["threads"] == []


def test_delete_failed_job_removes_record_and_work_dir_library_untouched(env):
    env.seed_jobs([make_job(status="failed", fail_reason="source_error")])
    run_dir = seed_chapter_cache(env, JOB_ID, 47)
    library = env.data / "library"
    library.mkdir(parents=True, exist_ok=True)
    book = library / "absolute-regression.epub"
    book.write_bytes(b"PK\x03\x04 fake")
    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{JOB_ID}/delete")
    assert response.status_code == 200
    assert env.server.get_job(JOB_ID) is None
    listed = [j["id"] for j in client.get("/api/jobs").json()["jobs"]]
    assert JOB_ID not in listed
    assert not run_dir.exists()
    assert book.is_file()
    books = [b["name"] for b in client.get("/api/library").json()["books"]]
    assert "absolute-regression.epub" in books


def test_delete_interrupted_job_removes_record_and_work_dir(env):
    env.seed_jobs([make_job(status="interrupted")])
    run_dir = seed_chapter_cache(env, JOB_ID, 2)
    client = TestClient(env.server.app)
    response = client.post(f"/api/jobs/{JOB_ID}/delete")
    assert response.status_code == 200
    assert env.server.get_job(JOB_ID) is None
    assert not run_dir.exists()


def test_delete_rejected_for_running_and_queued_jobs(env):
    env.seed_jobs([make_job(status="running"),
                   make_job(job_id="qqq111zzz", status="queued")])
    run_dir = seed_chapter_cache(env, JOB_ID, 2)
    client = TestClient(env.server.app)
    for job_id in (JOB_ID, "qqq111zzz"):
        response = client.post(f"/api/jobs/{job_id}/delete")
        assert 400 <= response.status_code < 500
    assert env.server.get_job(JOB_ID)["status"] == "running"
    assert env.server.get_job("qqq111zzz")["status"] == "queued"
    assert run_dir.is_dir()
    assert count_zst(run_dir) == 2


def test_delete_unknown_job_returns_404(env):
    env.seed_jobs([make_job(status="failed")])
    client = TestClient(env.server.app)
    response = client.post("/api/jobs/missing123/delete")
    assert response.status_code == 404
    assert env.server.get_job(JOB_ID) is not None
