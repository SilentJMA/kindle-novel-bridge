import subprocess

import pytest
from fastapi.testclient import TestClient

from conftest import make_job
from followup_support import seed_chapter_cache

JOB_ID = "abc123def456"
VALIDATED_STATUS_WRITERS = ("update_job", "rebirth_failed_job")


class _Gate:
    def __init__(self):
        self.depth = 0
        self.violations = []


def _install_gate(server, monkeypatch):
    gate = _Gate()
    real_mutate = server.mutate_jobs
    real_update = server.update_job

    def spy_mutate(mutate):
        before = {j["id"]: j.get("status")
                  for j in server.load_jobs()["jobs"]}
        result = real_mutate(mutate)
        after = {j["id"]: j.get("status")
                 for j in server.load_jobs()["jobs"]}
        if gate.depth == 0:
            for job_id, status in after.items():
                if job_id in before and before[job_id] != status:
                    gate.violations.append((job_id, before[job_id], status))
        return result

    def spy_update(job_id, status=None, **fields):
        gate.depth += 1
        try:
            return real_update(job_id, status=status, **fields)
        finally:
            gate.depth -= 1

    monkeypatch.setattr(server, "mutate_jobs", spy_mutate)
    monkeypatch.setattr(server, "update_job", spy_update)

    for name in VALIDATED_STATUS_WRITERS:
        writer = getattr(server, name, None)
        if writer is None or name == "update_job":
            continue

        def make_spy(fn):
            def spy(*args, **kwargs):
                gate.depth += 1
                try:
                    return fn(*args, **kwargs)
                finally:
                    gate.depth -= 1
            return spy

        monkeypatch.setattr(server, name, make_spy(writer))
    return gate


def _drive_control_operations(server, env):
    client = TestClient(server.app)
    env.seed_jobs([
        make_job(status="running"),
        make_job(job_id="paused00001", status="paused", resume_count=0),
        make_job(job_id="failed0001", status="failed", resume_count=0),
        make_job(job_id="inter0001", status="interrupted", resume_count=0),
        make_job(job_id="done00001", status="done"),
    ])
    assert client.post(f"/api/jobs/{JOB_ID}/pause").status_code == 200
    assert client.post("/api/jobs/paused00001/resume").status_code == 200
    assert client.post("/api/jobs/failed0001/restart").status_code == 200
    assert client.post("/api/jobs/inter0001/restart").status_code == 200
    assert client.post("/api/jobs/done00001/delete").status_code == 200
    server.cleanup_stale_jobs()

    env.calls["threads"].clear()
    env.seed_jobs([make_job(job_id="crawl0001", status="queued")])
    run_dir = seed_chapter_cache(env, "crawl0001", 2)

    def handler(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")

    env.calls["handler"] = handler
    server.run_job("crawl0001")
    assert run_dir.is_dir()


def test_status_mutations_confined_to_validated_writers(env, monkeypatch):
    gate = _install_gate(env.server, monkeypatch)
    _drive_control_operations(env.server, env)
    assert gate.violations == [], (
        f"job status mutated outside {VALIDATED_STATUS_WRITERS}: "
        f"{gate.violations}")


def test_gate_detects_deliberate_dict_update_bypass(env, monkeypatch):
    gate = _install_gate(env.server, monkeypatch)
    env.seed_jobs([make_job(status="failed")])

    def bypass(data):
        for job in data["jobs"]:
            if job["id"] == JOB_ID:
                job.update(status="queued")

    env.server.mutate_jobs(bypass)
    assert gate.violations, \
        "gate must flag a dict.update-style status bypass on a job record"
    assert gate.violations[0][0] == JOB_ID
    assert gate.violations[0][1] == "failed"
    assert gate.violations[0][2] == "queued"


def test_gate_ignores_record_creation_and_removal(env, monkeypatch):
    gate = _install_gate(env.server, monkeypatch)
    env.seed_jobs([make_job(status="failed")])
    client = TestClient(env.server.app)
    assert client.post(f"/api/jobs/{JOB_ID}/delete").status_code == 200
    job = env.server.add_job("https://fenrirealm.com/novel/absolute-regression")
    assert job["status"] == "queued"
    assert gate.violations == []
