import os
import signal
import subprocess
import sys
import threading

from fastapi.testclient import TestClient

from conftest import make_job
from followup_support import (count_zst, plain_server, process_alive,
                              seed_cache_at, seed_jobs_at, wait_until)

JOB_ID = "abc123def456"
MARK_ENV = "NBR_TEST_SIGTERM_MARKDIR"

WRAPPER_TEMPLATE = """#!{python}
import os
import sys

if len(sys.argv) > 1 and sys.argv[1] == "-c":
    os.execvp(sys.executable, [sys.executable] + sys.argv[1:])

import signal

markdir = os.environ["{mark_env}"]


def _mark(name):
    with open(os.path.join(markdir, name), "w") as handle:
        handle.write(str(os.getpid()))


def _on_sigterm(signum, frame):
    _mark("sigterm-%d" % os.getpid())
    os._exit(0)


_mark("started-%d" % os.getpid())
signal.signal(signal.SIGTERM, _on_sigterm)
child = os.fork()
if child == 0:
    while True:
        signal.pause()
while True:
    signal.pause()
"""


def _write_wrapper(tmp_path, monkeypatch, markdir):
    wrapper = tmp_path / "fake-python"
    wrapper.write_text(WRAPPER_TEMPLATE.replace("{python}", sys.executable)
                       .replace("{mark_env}", MARK_ENV))
    wrapper.chmod(0o755)
    monkeypatch.setenv("PYTHON", str(wrapper))
    monkeypatch.setenv(MARK_ENV, str(markdir))
    return wrapper


def _marked_pids(markdir, prefix):
    return [int(path.name.split("-")[1])
            for path in markdir.glob(f"{prefix}-*")]


def _kill_pids(pids):
    for pid in pids:
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


DECOY_PROGRAM = (
    "import os, signal\n"
    "mark = os.environ['NBR_TEST_DECOY_MARK']\n"
    "def _on_term(signum, frame):\n"
    "    open(mark, 'w').write(str(signum))\n"
    "    os._exit(0)\n"
    "signal.signal(signal.SIGTERM, _on_term)\n"
    "open(mark + '.ready', 'w').write('1')\n"
    "while True:\n"
    "    signal.pause()\n"
)


def _spawn_decoy(tmp_path, monkeypatch):
    mark = tmp_path / "decoy-sigterm"
    monkeypatch.setenv("NBR_TEST_DECOY_MARK", str(mark))
    proc = subprocess.Popen([sys.executable, "-c", DECOY_PROGRAM],
                            start_new_session=True)
    assert wait_until(lambda: os.path.exists(str(mark) + ".ready"),
                      timeout=10), "decoy never installed its SIGTERM handler"
    return proc, mark


def test_pause_kill_sigterms_crawler_process_group_via_pidfile_bootstrap(
        plain_server, tmp_path, monkeypatch):
    server = plain_server
    monkeypatch.setattr(server, "MAX_RESUME_ATTEMPTS", 0)
    markdir = tmp_path / "marks"
    markdir.mkdir()
    _write_wrapper(tmp_path, monkeypatch, markdir)
    monkeypatch.setenv("NBR_CRAWL_TIMEOUT", "25")
    seed_jobs_at(tmp_path, [make_job(status="queued")])
    run_dir = seed_cache_at(tmp_path, JOB_ID, 3)
    pidfile = run_dir / ".crawler.pid"

    thread = threading.Thread(target=server.run_job, args=(JOB_ID,),
                             daemon=True)
    thread.start()
    try:
        assert wait_until(pidfile.exists, timeout=15), \
            "crawler bootstrap never wrote the pidfile"
        pid = int(pidfile.read_text().strip())
        assert process_alive(pid)
        assert wait_until(lambda: _marked_pids(markdir, "started"), timeout=10)

        client = TestClient(server.app)
        response = client.post(f"/api/jobs/{JOB_ID}/pause")
        assert response.status_code == 200
        assert server.get_job(JOB_ID)["status"] == "paused"

        assert wait_until(
            lambda: len(_marked_pids(markdir, "sigterm")) >= 2, timeout=10), \
            "SIGTERM did not reach the whole crawler process group"
        sigterm_pids = _marked_pids(markdir, "sigterm")
        assert pid in sigterm_pids
        assert wait_until(
            lambda: all(not process_alive(p) for p in sigterm_pids),
            timeout=10), "signalled crawler processes did not die"
        assert wait_until(lambda: not thread.is_alive(), timeout=10), \
            "run_job did not return after the crawler was killed"

        assert server.get_job(JOB_ID)["status"] == "paused"
        assert run_dir.is_dir()
        assert count_zst(run_dir) == 3
        assert not pidfile.exists()
    finally:
        pids = set(_marked_pids(markdir, "started"))
        pids |= set(_marked_pids(markdir, "sigterm"))
        if pidfile.exists():
            try:
                pids.add(int(pidfile.read_text().strip()))
            except ValueError:
                pass
        _kill_pids(pids)
        thread.join(timeout=5)


def test_terminate_crawler_refuses_pid_that_is_not_crawler_bootstrap(
        plain_server, tmp_path, monkeypatch):
    server = plain_server
    seed_jobs_at(tmp_path, [make_job(status="running")])
    run_dir = seed_cache_at(tmp_path, JOB_ID, 2)
    decoy, mark = _spawn_decoy(tmp_path, monkeypatch)
    try:
        (run_dir / ".crawler.pid").write_text(str(decoy.pid))
        result = server.terminate_crawler(JOB_ID)
        assert result is False, \
            "terminate_crawler must refuse a pid that is not the crawler bootstrap"
        assert not wait_until(mark.exists, timeout=2), \
            "unrelated process must not receive SIGTERM via a stale pidfile"
        assert process_alive(decoy.pid)
    finally:
        _kill_pids([decoy.pid])
        decoy.wait(timeout=5)


def test_pause_with_stale_pidfile_leaves_unrelated_process_alive(
        plain_server, tmp_path, monkeypatch):
    server = plain_server
    seed_jobs_at(tmp_path, [make_job(status="running")])
    run_dir = seed_cache_at(tmp_path, JOB_ID, 2)
    decoy, mark = _spawn_decoy(tmp_path, monkeypatch)
    try:
        (run_dir / ".crawler.pid").write_text(str(decoy.pid))
        client = TestClient(server.app)
        response = client.post(f"/api/jobs/{JOB_ID}/pause")
        assert response.status_code == 200
        assert server.get_job(JOB_ID)["status"] == "paused"
        assert not wait_until(mark.exists, timeout=2), \
            "pause must not SIGTERM an unrelated process via a stale pidfile"
        assert process_alive(decoy.pid)
    finally:
        _kill_pids([decoy.pid])
        decoy.wait(timeout=5)


def test_pause_during_prelaunch_solve_window_prevents_crawler_launch(
        plain_server, tmp_path, monkeypatch):
    server = plain_server
    seed_jobs_at(tmp_path, [make_job(status="queued")])
    run_dir = seed_cache_at(tmp_path, JOB_ID, 3)
    client = TestClient(server.app)
    response = client.post("/api/settings", json={
        "flaresolverr": {"enabled": True, "host": "127.0.0.1", "port": 1}})
    assert response.status_code == 200

    solve_started = threading.Event()
    solve_release = threading.Event()

    def fake_solve(fs, url, session):
        solve_started.set()
        solve_release.wait(30)
        return []

    monkeypatch.setattr(server, "flaresolverr_solve", fake_solve)

    launches = []

    def spy_run(cmd, **kwargs):
        launches.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(server.subprocess, "run", spy_run)

    thread = threading.Thread(target=server.run_job, args=(JOB_ID,),
                             daemon=True)
    thread.start()
    try:
        assert wait_until(solve_started.is_set, timeout=10), \
            "FlareSolverr solve window never entered"
        assert server.get_job(JOB_ID)["status"] == "running"

        response = client.post(f"/api/jobs/{JOB_ID}/pause")
        assert response.status_code == 200
        assert server.get_job(JOB_ID)["status"] == "paused"

        solve_release.set()
        assert wait_until(lambda: not thread.is_alive(), timeout=15)

        assert launches == [], \
            "crawler must not launch after a pause during the solve window"
        assert server.get_job(JOB_ID)["status"] == "paused"
        assert run_dir.is_dir()
        assert count_zst(run_dir) == 3
    finally:
        solve_release.set()
        thread.join(timeout=5)
