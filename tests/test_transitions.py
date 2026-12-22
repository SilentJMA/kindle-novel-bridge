import pytest

from conftest import make_job

JOB_ID = "abc123def456"


def test_valid_transition_updates_status_and_fields(env):
    env.seed_jobs([make_job(status="queued")])
    env.server.update_job(JOB_ID, status="running", log="started")
    job = env.server.get_job(JOB_ID)
    assert job["status"] == "running"
    assert job["log"] == "started"


def test_invalid_transition_raises(env):
    env.seed_jobs([make_job(status="done"),
                   make_job(job_id="fff999bbb", status="failed"),
                   make_job(job_id="rrr111ccc", status="running")])
    with pytest.raises(ValueError):
        env.server.update_job(JOB_ID, status="running")
    with pytest.raises(ValueError):
        env.server.update_job("fff999bbb", status="queued")
    with pytest.raises(ValueError):
        env.server.update_job("rrr111ccc", status="queued")


def test_same_status_transition_is_idempotent(env):
    env.seed_jobs([make_job(status="queued")])
    env.server.update_job(JOB_ID, status="queued", log="still queued")
    job = env.server.get_job(JOB_ID)
    assert job["status"] == "queued"
    assert job["log"] == "still queued"


def test_unknown_job_returns_none(env):
    env.seed_jobs([make_job(status="queued")])
    assert env.server.update_job("missing123", status="running") is None
