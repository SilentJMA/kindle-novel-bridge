from fastapi.testclient import TestClient

from conftest import make_job
from followup_support import seed_chapter_cache

JOB_ID = "abc123def456"


def _job_entry(client, job_id):
    jobs = client.get("/api/jobs").json()["jobs"]
    return next(j for j in jobs if j["id"] == job_id)


def test_api_jobs_exposes_chapter_progress_from_zst_cache_count(env):
    env.seed_jobs([make_job(status="running")])
    seed_chapter_cache(env, JOB_ID, 5)
    client = TestClient(env.server.app)
    entry = _job_entry(client, JOB_ID)
    assert "progress" in entry
    progress = entry["progress"]
    assert progress["chapters_done"] == 5
    assert "chapters_total" in progress
    assert progress["chapters_total"] is None or \
        isinstance(progress["chapters_total"], int)


def test_api_jobs_progress_zero_without_cache(env):
    env.seed_jobs([make_job(status="running")])
    client = TestClient(env.server.app)
    entry = _job_entry(client, JOB_ID)
    assert entry["progress"]["chapters_done"] == 0


def test_api_jobs_progress_counts_only_own_work_dir(env):
    env.seed_jobs([make_job(status="running"),
                   make_job(job_id="fff999bbb", status="running")])
    seed_chapter_cache(env, JOB_ID, 3)
    seed_chapter_cache(env, "fff999bbb", 7)
    client = TestClient(env.server.app)
    assert _job_entry(client, JOB_ID)["progress"]["chapters_done"] == 3
    assert _job_entry(client, "fff999bbb")["progress"]["chapters_done"] == 7


def test_opds_jobs_feed_lists_per_job_progress(env):
    env.seed_jobs([make_job(status="running")])
    seed_chapter_cache(env, JOB_ID, 5)
    client = TestClient(env.server.app)
    response = client.get("/opds/jobs")
    assert response.status_code == 200
    body = response.text
    assert JOB_ID in body
    assert "chapter" in body.lower()
    assert "5" in body
