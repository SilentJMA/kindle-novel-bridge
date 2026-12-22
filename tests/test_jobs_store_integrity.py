import json
import os
from pathlib import Path

import pytest

from conftest import make_job

JOB_ID = "abc123def456"
FENRIREALM_URL = "https://fenrirealm.com/novel/absolute-regression"


def test_missing_jobs_file_loads_empty(env):
    assert not (env.data / "jobs.json").exists()
    assert env.server.load_jobs() == {"jobs": []}


def test_corrupt_jobs_json_raises_and_file_preserved(env):
    corrupt = env.data / "jobs.json"
    corrupt.write_text("{not valid json")
    with pytest.raises(RuntimeError):
        env.server.load_jobs()
    assert corrupt.read_text() == "{not valid json"


def test_corrupt_jobs_json_not_silently_wiped_by_update(env):
    corrupt = env.data / "jobs.json"
    corrupt.write_text("{not valid json")
    with pytest.raises(RuntimeError):
        env.server.update_job(JOB_ID, status="running")
    assert corrupt.read_text() == "{not valid json"


def test_corrupt_jobs_json_not_silently_wiped_by_add(env):
    corrupt = env.data / "jobs.json"
    corrupt.write_text("{not valid json")
    with pytest.raises(RuntimeError):
        env.server.add_job(FENRIREALM_URL)
    assert corrupt.read_text() == "{not valid json"
    assert env.calls["threads"] == []


def test_wrong_shape_jobs_json_raises_and_file_preserved(env):
    corrupt = env.data / "jobs.json"
    corrupt.write_text(json.dumps({"jobs": "not-a-list"}))
    with pytest.raises(RuntimeError):
        env.server.load_jobs()
    assert corrupt.read_text() == json.dumps({"jobs": "not-a-list"})


def test_save_jobs_writes_atomically_via_replace(env, monkeypatch):
    env.seed_jobs([make_job(status="queued")])
    real_replace = os.replace
    calls = []

    def spy(src, dst):
        calls.append((Path(src), Path(dst)))
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", spy)
    env.server.update_job(JOB_ID, log="hello")
    assert calls, "save_jobs did not go through os.replace"
    src, dst = calls[-1]
    assert dst == env.data / "jobs.json"
    assert src.parent == dst.parent
    assert src != dst
    assert not list(env.data.glob("*.tmp"))
    assert env.server.get_job(JOB_ID)["log"] == "hello"


def test_repeated_saves_leave_no_tmp_files(env):
    env.seed_jobs([make_job(status="queued")])
    for i in range(5):
        env.server.update_job(JOB_ID, log=f"log line {i}")
    assert not list(env.data.glob("*.tmp"))
    assert env.server.get_job(JOB_ID)["log"] == "log line 4"


def test_update_job_holds_lock_across_load_and_save(env, monkeypatch):
    env.seed_jobs([make_job(status="queued")])
    ownership = []
    real_load = env.server.load_jobs
    real_save = env.server.save_jobs

    def spy_load():
        ownership.append(("load", env.server.JOBS_LOCK._is_owned()))
        return real_load()

    def spy_save(data):
        ownership.append(("save", env.server.JOBS_LOCK._is_owned()))
        real_save(data)

    monkeypatch.setattr(env.server, "load_jobs", spy_load)
    monkeypatch.setattr(env.server, "save_jobs", spy_save)
    env.server.update_job(JOB_ID, log="hello")
    assert ownership == [("load", True), ("save", True)]
    assert env.server.get_job(JOB_ID)["log"] == "hello"
