from fastapi.testclient import TestClient

from followup_support import lncrawl_en_sources, plain_server


def test_provider_list_covers_all_english_lncrawl_sources(plain_server):
    expected = lncrawl_en_sources()
    assert len(expected) == 244
    client = TestClient(plain_server.app)
    response = client.get("/api/sources")
    assert response.status_code == 200
    sources = response.json()["sources"]
    by_url = {s["url"]: s for s in sources}
    missing = [s["url"] for s in expected if s["url"] not in by_url]
    assert not missing, f"{len(missing)} EN lncrawl sources missing from /api/sources"


def test_provider_entries_carry_contract_fields_and_searchable_flags(plain_server):
    expected = {s["url"]: s for s in lncrawl_en_sources()}
    client = TestClient(plain_server.app)
    sources = client.get("/api/sources").json()["sources"]
    for entry in sources:
        assert {"id", "name", "url", "searchable"} <= set(entry)
    checked = 0
    for url, meta in expected.items():
        entry = next((s for s in sources if s["url"] == url), None)
        if entry is None:
            continue
        assert {"id", "name", "url", "searchable", "language"} <= set(entry)
        assert entry["language"] == "en"
        assert entry["searchable"] is bool(meta.get("features", {}).get("Search"))
        checked += 1
    assert checked == 244


def test_provider_searchable_count_matches_lncrawl_en_filter(plain_server):
    expected = lncrawl_en_sources()
    expected_searchable = sum(1 for s in expected
                             if s.get("features", {}).get("Search"))
    assert expected_searchable == 35
    client = TestClient(plain_server.app)
    sources = client.get("/api/sources").json()["sources"]
    en_urls = {s["url"] for s in expected}
    listed_searchable = sum(1 for s in sources
                            if s["url"] in en_urls and s["searchable"])
    assert listed_searchable == expected_searchable
