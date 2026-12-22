import pytest

from conftest import make_job

JOB_ID = "abc123def456"


def test_transition_table_extends_running_and_paused_states(env):
    transitions = env.server.JOB_TRANSITIONS
    assert "paused" in transitions, "JOB_TRANSITIONS has no paused state"
    assert "paused" in transitions["running"]
    assert {"running", "failed"} <= set(transitions["paused"])
    assert "paused" not in transitions["queued"]
    assert "paused" not in transitions["interrupted"]
    assert "paused" not in transitions["done"]
    assert "paused" not in transitions["failed"]


def test_transition_running_to_paused_is_accepted(env):
    env.seed_jobs([make_job(status="running")])
    env.server.update_job(JOB_ID, status="paused")
    assert env.server.get_job(JOB_ID)["status"] == "paused"


def test_transition_paused_to_running_and_paused_to_failed_are_accepted(env):
    env.seed_jobs([make_job(status="paused"),
                   make_job(job_id="fff999bbb", status="paused")])
    env.server.update_job(JOB_ID, status="running")
    env.server.update_job("fff999bbb", status="failed")
    assert env.server.get_job(JOB_ID)["status"] == "running"
    assert env.server.get_job("fff999bbb")["status"] == "failed"


def test_transition_paused_rejects_invalid_targets(env):
    env.seed_jobs([make_job(status="paused")])
    for target in ("queued", "interrupted", "done"):
        with pytest.raises(ValueError):
            env.server.update_job(JOB_ID, status=target)
    assert env.server.get_job(JOB_ID)["status"] == "paused"


def test_transition_into_paused_rejected_from_non_running_states(env):
    env.seed_jobs([make_job(status="queued"),
                   make_job(job_id="fff999bbb", status="interrupted"),
                   make_job(job_id="ddd222aaa", status="done"),
                   make_job(job_id="eee333bbb", status="failed")])
    for job_id in (JOB_ID, "fff999bbb", "ddd222aaa", "eee333bbb"):
        with pytest.raises(ValueError):
            env.server.update_job(job_id, status="paused")
    assert env.server.get_job(JOB_ID)["status"] == "queued"
    assert env.server.get_job("ddd222aaa")["status"] == "done"
