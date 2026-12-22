import time

from fastapi.testclient import TestClient

from conftest import make_job

JOB_ID = "abc123def456"
NOVELBUDDY_URL = "https://novelbuddy.com/absolute-regression/"
FENRIREALM_URL = "https://fenrirealm.com/novel/absolute-regression"
KNOWN_STATUSES = {"queued", "running", "interrupted", "done", "failed"}


def seed_broken_source(env):
    env.seed_jobs([make_job(url=NOVELBUDDY_URL, status="failed",
                            fail_reason="source_error", finished=time.time())])


def test_api_jobs_over_http_shape_stable(env):
    env.seed_jobs([make_job(status="done", file="absolute-regression.epub"),
                   make_job(job_id="fff999bbb", status="queued")])
    client = TestClient(env.server.app)
    response = client.get("/api/jobs")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload.keys()) == {"jobs"}
    assert [j["id"] for j in payload["jobs"]] == ["fff999bbb", JOB_ID]
    for entry in payload["jobs"]:
        assert {"id", "url", "title", "status", "log"} <= set(entry)
        assert isinstance(entry["id"], str)
        assert isinstance(entry["url"], str)
        assert isinstance(entry["title"], str)
        assert isinstance(entry["log"], str)
        assert entry["status"] in KNOWN_STATUSES


def test_api_sources_over_http_flags_unhealthy_source(env):
    seed_broken_source(env)
    client = TestClient(env.server.app)
    response = client.get("/api/sources")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload.keys()) == {"sources"}
    assert len(payload["sources"]) > 0
    for source in payload["sources"]:
        assert {"id", "name", "url", "searchable", "unhealthy"} <= set(source)
        assert isinstance(source["unhealthy"], bool)
    by_id = {s["id"]: s for s in payload["sources"]}
    assert by_id["novelbuddy"]["unhealthy"] is True
    assert by_id["fenrirealm"]["unhealthy"] is False


def test_api_sources_over_http_all_healthy_without_failures(env):
    env.seed_jobs([make_job(status="done")])
    client = TestClient(env.server.app)
    payload = client.get("/api/sources").json()
    assert all(s["unhealthy"] is False for s in payload["sources"])


def test_post_api_add_fails_fast_on_unhealthy_source(env):
    seed_broken_source(env)
    client = TestClient(env.server.app)
    response = client.post("/api/add", json={"url": NOVELBUDDY_URL})
    assert response.status_code == 200
    job = response.json()
    assert job["status"] == "failed"
    assert job["fail_reason"] == "source_unhealthy"
    assert "novelbuddy" in job["log"]
    assert env.calls["threads"] == []
    assert env.calls["cmds"] == []
    listed = client.get("/api/jobs").json()["jobs"]
    assert listed[0]["id"] == job["id"]
    assert listed[0]["status"] == "failed"


def test_post_api_add_starts_fresh_crawl_thread(env):
    client = TestClient(env.server.app)
    response = client.post("/api/add", json={"url": FENRIREALM_URL})
    assert response.status_code == 200
    job = response.json()
    assert job["status"] == "queued"
    assert job["url"] == FENRIREALM_URL
    assert len(env.calls["threads"]) == 1
    thread = env.calls["threads"][0]
    assert thread["target"] is env.server.run_job
    assert thread["args"] == (job["id"],)
    assert "resume" not in thread["kwargs"]


def test_asgi_startup_requeues_interrupted_job_with_resume(env):
    env.seed_jobs([make_job(status="running")])
    with TestClient(env.server.app) as client:
        job = env.server.get_job(JOB_ID)
        assert job["status"] == "queued"
        assert job["resume_count"] == 1
        assert len(env.calls["threads"]) == 1
        thread = env.calls["threads"][0]
        assert thread["target"] is env.server.run_job
        assert thread["kwargs"].get("resume") is True
        listed = client.get("/api/jobs").json()["jobs"]
        assert listed[0]["status"] == "queued"
