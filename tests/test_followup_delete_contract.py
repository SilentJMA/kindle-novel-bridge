import threading

from fastapi.testclient import TestClient

from conftest import make_job
from followup_support import count_zst, seed_chapter_cache

PAUSED_ID = "paused00001"
DONE_ID = "done00001"
RUNNING_ID = "running0001"
QUEUED_ID = "queued00001"
FAILED_ID = "failed00001"
INTERRUPTED_ID = "interr00001"
BOOK = "absolute-regression.epub"


def _library_book(env):
    library = env.data / "library"
    library.mkdir(parents=True, exist_ok=True)
    book = library / BOOK
    book.write_bytes(b"PK\x03\x04 finished-epub")
    return book


def _spy_terminate(env, monkeypatch):
    terminated = []
    real = env.server.terminate_crawler

    def spy(job_id):
        terminated.append(job_id)
        return real(job_id)

    monkeypatch.setattr(env.server, "terminate_crawler", spy)
    return terminated


def test_delete_paused_job_terminates_crawler_and_removes_record_and_cache(env, monkeypatch):
    env.seed_jobs([make_job(job_id=PAUSED_ID, status="paused", resume_count=0)])
    run_dir = seed_chapter_cache(env, PAUSED_ID, 5)
    terminated = _spy_terminate(env, monkeypatch)
    client = TestClient(env.server.app)

    response = client.post(f"/api/jobs/{PAUSED_ID}/delete")

    assert response.status_code == 200
    assert response.json() == {"ok": True, "deleted": PAUSED_ID}
    assert terminated == [PAUSED_ID]
    assert env.server.get_job(PAUSED_ID) is None
    assert not run_dir.exists()
    listed = [j["id"] for j in client.get("/api/jobs").json()["jobs"]]
    assert PAUSED_ID not in listed


def test_delete_paused_job_terminates_before_record_removal(env, monkeypatch):
    env.seed_jobs([make_job(job_id=PAUSED_ID, status="paused", resume_count=0)])
    seed_chapter_cache(env, PAUSED_ID, 1)
    seen = {}

    def spy(job_id):
        seen["job_present"] = env.server.get_job(job_id) is not None
        seen["job_id"] = job_id
        return True

    monkeypatch.setattr(env.server, "terminate_crawler", spy)
    client = TestClient(env.server.app)

    response = client.post(f"/api/jobs/{PAUSED_ID}/delete")

    assert response.status_code == 200
    assert seen == {"job_present": True, "job_id": PAUSED_ID}


def test_delete_done_job_removes_record_and_cache_but_keeps_library_epub(env):
    env.seed_jobs([make_job(job_id=DONE_ID, status="done")])
    run_dir = seed_chapter_cache(env, DONE_ID, 4)
    book = _library_book(env)
    client = TestClient(env.server.app)

    response = client.post(f"/api/jobs/{DONE_ID}/delete")

    assert response.status_code == 200
    assert response.json() == {"ok": True, "deleted": DONE_ID}
    assert env.server.get_job(DONE_ID) is None
    assert not run_dir.exists()
    assert book.is_file()
    listed = [j["id"] for j in client.get("/api/jobs").json()["jobs"]]
    assert DONE_ID not in listed
    books = [b["name"] for b in client.get("/api/library").json()["books"]]
    assert BOOK in books


def test_delete_done_job_does_not_terminate_crawler(env, monkeypatch):
    env.seed_jobs([make_job(job_id=DONE_ID, status="done")])
    _library_book(env)
    terminated = _spy_terminate(env, monkeypatch)
    client = TestClient(env.server.app)

    response = client.post(f"/api/jobs/{DONE_ID}/delete")

    assert response.status_code == 200
    assert terminated == []


def test_controls_matrix_per_state(env):
    env.seed_jobs([
        make_job(job_id=RUNNING_ID, status="running"),
        make_job(job_id=QUEUED_ID, status="queued"),
        make_job(job_id=PAUSED_ID, status="paused", resume_count=0),
        make_job(job_id=DONE_ID, status="done"),
        make_job(job_id=FAILED_ID, status="failed"),
        make_job(job_id=INTERRUPTED_ID, status="interrupted"),
    ])
    client = TestClient(env.server.app)

    controls = {j["id"]: sorted(j["controls"])
                for j in client.get("/api/jobs").json()["jobs"]}

    assert controls == {
        RUNNING_ID: ["pause"],
        QUEUED_ID: [],
        PAUSED_ID: ["delete", "resume"],
        DONE_ID: ["delete"],
        FAILED_ID: ["delete", "restart"],
        INTERRUPTED_ID: ["delete", "restart"],
    }


def test_delete_refused_for_running_and_queued_keeps_records_and_cache(env):
    env.seed_jobs([
        make_job(job_id=RUNNING_ID, status="running"),
        make_job(job_id=QUEUED_ID, status="queued"),
    ])
    running_dir = seed_chapter_cache(env, RUNNING_ID, 3)
    queued_dir = seed_chapter_cache(env, QUEUED_ID, 2)
    client = TestClient(env.server.app)

    for job_id, run_dir, count in (
        (RUNNING_ID, running_dir, 3),
        (QUEUED_ID, queued_dir, 2),
    ):
        response = client.post(f"/api/jobs/{job_id}/delete")
        assert response.status_code == 409
        assert env.server.get_job(job_id)["status"] in (
            "running", "queued")
        assert run_dir.is_dir()
        assert count_zst(run_dir) == count

    listed = {j["id"] for j in client.get("/api/jobs").json()["jobs"]}
    assert {RUNNING_ID, QUEUED_ID} <= listed


def test_delete_unknown_job_returns_404(env):
    env.seed_jobs([make_job(job_id=FAILED_ID, status="failed")])
    client = TestClient(env.server.app)

    response = client.post("/api/jobs/missing999/delete")

    assert response.status_code == 404
    assert env.server.get_job(FAILED_ID) is not None


def _status_of(response):
    return response.status_code if hasattr(response, "status_code") else response["code"]


def test_paused_delete_lock_blocks_concurrent_resume(env, monkeypatch):
    env.seed_jobs([make_job(job_id=PAUSED_ID, status="paused", resume_count=0)])
    run_dir = seed_chapter_cache(env, PAUSED_ID, 3)
    server = env.server

    terminate_entered = threading.Event()
    release_terminate = threading.Event()
    resume_reached = threading.Event()
    results = {}

    def blocking_terminate(job_id):
        terminate_entered.set()
        release_terminate.wait(timeout=5)
        return False

    monkeypatch.setattr(server, "terminate_crawler", blocking_terminate)

    real_update_job = server.update_job

    def update_job_spy(job_id, status=None, **fields):
        if status == "running":
            resume_reached.set()
        return real_update_job(job_id, status=status, **fields)

    monkeypatch.setattr(server, "update_job", update_job_spy)

    def run_delete():
        results["delete"] = server.api_job_delete(PAUSED_ID)

    def run_resume():
        try:
            results["resume"] = server.api_job_resume(PAUSED_ID)
        except ValueError as exc:
            results["resume_error"] = exc

    delete_thread = threading.Thread(target=run_delete)
    resume_thread = threading.Thread(target=run_resume)

    delete_thread.start()
    assert terminate_entered.wait(timeout=5)

    resume_thread.start()
    assert resume_reached.wait(timeout=5)

    release_terminate.set()
    delete_thread.join(timeout=5)
    resume_thread.join(timeout=5)
    assert not delete_thread.is_alive()
    assert not resume_thread.is_alive()

    assert results["delete"] == {"ok": True, "deleted": PAUSED_ID}
    assert server.get_job(PAUSED_ID) is None
    assert not run_dir.exists()

    resume_response = results.get("resume")
    assert resume_response is not None, results.get("resume_error")
    assert _status_of(resume_response) == 404
    assert env.calls["threads"] == []

