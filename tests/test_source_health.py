import subprocess
import time

from conftest import make_job

JOB_ID = "abc123def456"
NOVELBUDDY_URL = "https://novelbuddy.com/absolute-regression/"
ALTERNATES = ("lightnovelpub", "readwebnovels", "novelfire")


def test_broken_source_fails_fast_on_add(env):
    env.seed_jobs([make_job(url=NOVELBUDDY_URL, status="failed",
                            fail_reason="source_error", finished=time.time())])
    job = env.server.add_job(NOVELBUDDY_URL)
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "failed"
    assert saved["fail_reason"] == "source_unhealthy"
    assert "novelbuddy" in saved["log"]
    assert any(alt in saved["log"] for alt in ALTERNATES)
    assert env.calls["cmds"] == []
    assert env.calls["threads"] == []


def test_sources_api_flags_unhealthy_source(env):
    env.seed_jobs([make_job(url=NOVELBUDDY_URL, status="failed",
                            fail_reason="source_error", finished=time.time())])
    payload = env.server.api_sources()
    by_id = {s["id"]: s for s in payload["sources"]}
    assert by_id["novelbuddy"]["unhealthy"] is True
    assert by_id["fenrirealm"]["unhealthy"] is False


def test_source_recovers_after_cooldown(env):
    env.seed_jobs([make_job(url=NOVELBUDDY_URL, status="failed",
                            fail_reason="source_error",
                            finished=time.time() - 7200)])
    job = env.server.add_job(NOVELBUDDY_URL)
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "queued"
    assert len(env.calls["threads"]) == 1


def test_source_error_log_names_source_and_alternates(env):
    job = make_job(url=NOVELBUDDY_URL, status="queued")
    env.seed_jobs([job])
    env.calls["handler"] = lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 1, stdout="",
        stderr="Error: HTTP 404 Not Found from api.novelbuddy.me")
    env.server.run_job(job["id"])
    saved = env.server.get_job(job["id"])
    assert saved["status"] == "failed"
    assert saved["fail_reason"] == "source_error"
    assert "novelbuddy" in saved["log"]
    assert any(alt in saved["log"] for alt in ALTERNATES)


def test_unhealthy_source_blocks_startup_resume(env):
    env.seed_jobs([
        make_job(url=NOVELBUDDY_URL, status="failed",
                 fail_reason="source_error", finished=time.time()),
        make_job(job_id="rrr111ccc", url=NOVELBUDDY_URL, status="interrupted"),
    ])
    env.server.cleanup_stale_jobs()
    saved = env.server.get_job("rrr111ccc")
    assert saved["status"] == "failed"
    assert saved["fail_reason"] == "source_unhealthy"
    assert "novelbuddy" in saved["log"]
    assert env.calls["threads"] == []


def test_source_health_picks_max_finished_not_file_order(env):
    now = time.time()
    env.seed_jobs([
        make_job(url=NOVELBUDDY_URL, status="failed",
                 fail_reason="source_error", created=1000.0, finished=now),
        make_job(job_id="fff999bbb", url=NOVELBUDDY_URL, status="done",
                 created=2000.0, finished=now - 100),
    ])
    assert env.server.source_health()["novelbuddy"] is True
    payload = env.server.api_sources()
    by_id = {s["id"]: s for s in payload["sources"]}
    assert by_id["novelbuddy"]["unhealthy"] is True


def test_legacy_failed_job_without_fail_reason_classified_from_log(env):
    env.seed_jobs([make_job(url=NOVELBUDDY_URL, status="failed",
                            log="HTTPError: 404 Client Error for url: "
                                "https://api.novelbuddy.me/titles/by-slug/titles",
                            finished=time.time())])
    assert env.server.source_health()["novelbuddy"] is True
    payload = env.server.api_sources()
    by_id = {s["id"]: s for s in payload["sources"]}
    assert by_id["novelbuddy"]["unhealthy"] is True
    assert by_id["fenrirealm"]["unhealthy"] is False


def test_legacy_failed_job_without_error_signature_stays_healthy(env):
    env.seed_jobs([make_job(url=NOVELBUDDY_URL, status="failed",
                            log="crawler exploded unexpectedly",
                            finished=time.time())])
    assert env.server.source_health()["novelbuddy"] is False
