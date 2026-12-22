from conftest import make_job


def test_api_jobs_shape_preserved(env):
    env.seed_jobs([make_job(status="done", file="absolute-regression.epub")])
    payload = env.server.api_jobs()
    assert set(payload.keys()) == {"jobs"}
    entry = payload["jobs"][0]
    assert {"id", "url", "title", "status", "log"} <= set(entry)


def test_api_sources_keeps_base_fields(env):
    payload = env.server.api_sources()
    assert set(payload.keys()) == {"sources"}
    assert len(payload["sources"]) > 0
    for source in payload["sources"]:
        assert {"id", "name", "url", "searchable"} <= set(source)
