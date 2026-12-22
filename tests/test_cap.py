from conftest import make_job

JOB_ID = "abc123def456"


def test_cap_fails_job_when_attempts_exhausted(env):
    env.seed_jobs([make_job(status="running", resume_count=3)])
    run_dir = env.data / "work" / JOB_ID
    run_dir.mkdir(parents=True)
    cached = run_dir / "chapter-1.json"
    cached.write_text("cached chapter data")
    env.server.cleanup_stale_jobs()
    saved = env.server.get_job(JOB_ID)
    assert saved["status"] == "failed"
    assert "cap" in saved["log"].lower()
    assert env.calls["threads"] == []
    assert cached.read_text() == "cached chapter data"


def test_cap_allows_requeue_below_limit(env):
    env.seed_jobs([make_job(status="running", resume_count=2)])
    env.server.cleanup_stale_jobs()
    saved = env.server.get_job(JOB_ID)
    assert saved["status"] == "queued"
    assert saved["resume_count"] == 3
    assert len(env.calls["threads"]) == 1


def test_cap_bounds_total_attempts_across_restarts(env):
    outcomes = []
    for count in range(5):
        env.seed_jobs([make_job(status="running", resume_count=count)])
        env.calls["threads"].clear()
        env.server.cleanup_stale_jobs()
        saved = env.server.get_job(JOB_ID)
        outcomes.append((saved["status"], len(env.calls["threads"])))
    assert outcomes == [("queued", 1), ("queued", 1), ("queued", 1),
                        ("failed", 0), ("failed", 0)]


def test_cap_env_override_limits_attempts(make_env):
    env = make_env(NBR_MAX_RESUME_ATTEMPTS="1")
    env.seed_jobs([make_job(status="running", resume_count=1)])
    env.server.cleanup_stale_jobs()
    assert env.server.get_job(JOB_ID)["status"] == "failed"
    assert env.calls["threads"] == []

    env2 = make_env(NBR_MAX_RESUME_ATTEMPTS="1")
    env2.seed_jobs([make_job(status="running", resume_count=0)])
    env2.server.cleanup_stale_jobs()
    assert env2.server.get_job(JOB_ID)["status"] == "queued"
    assert len(env2.calls["threads"]) == 1


def test_cap_leaves_terminal_jobs_untouched(env):
    env.seed_jobs([make_job(status="done"),
                   make_job(job_id="fff999bbb", status="failed")])
    env.server.cleanup_stale_jobs()
    assert env.calls["threads"] == []
    assert env.server.get_job(JOB_ID)["status"] == "done"
    assert env.server.get_job("fff999bbb")["status"] == "failed"
