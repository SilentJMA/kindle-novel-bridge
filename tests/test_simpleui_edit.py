import json
import zipfile
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

BOOK = "alpha.epub"
SPACED_BOOK = "My Novel.epub"
SIDECAR = ".metadata.json"

CONTAINER_XML = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""

OPF_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>{title}</dc:title>
    <dc:creator>{creator}</dc:creator>
  </metadata>
</package>"""

TRAVERSAL_URLS = [
    "/api/library/..%2Fx.epub/edit",
    "/api/library/../x.epub/edit",
    "/api/library/..%2F..%2Fevil.epub/edit",
    "/api/library/%2Ftmp%2Fevil.epub/edit",
    "/api/library//tmp/evil.epub/edit",
    "/api/library/%2E%2E/edit",
    "/api/library/..%5Cx.epub/edit",
]


def seed_book(env, name=BOOK, content=b""):
    path = env.data / "library" / name
    path.write_bytes(content)
    return path


def seed_epub(env, name=BOOK, title="", creator=""):
    path = env.data / "library" / name
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml", CONTAINER_XML)
        z.writestr("OEBPS/content.opf",
                   OPF_TEMPLATE.format(title=title, creator=creator))
    return path


def edit_url(name):
    return f"/api/library/{quote(name, safe='')}/edit"


def sidecar_path(env):
    return env.data / "library" / SIDECAR


def sidecar_tmp_path(env):
    return env.data / "library" / (SIDECAR + ".tmp")


def read_sidecar(env):
    return json.loads(sidecar_path(env).read_text())


def library_entry(client, name):
    books = client.get("/api/library").json()["books"]
    return next(b for b in books if b["name"] == name)


def assert_data_files(env, expected):
    found = {str(p.relative_to(env.data))
             for p in env.data.rglob("*") if p.is_file()}
    assert found == set(expected)


def test_edit_title_only_returns_merged_book(env):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK), json={"title": "Renamed Novel"})
    assert response.status_code == 200
    payload = response.json()
    assert set(payload.keys()) == {"ok", "book"}
    assert payload["ok"] is True
    book = payload["book"]
    assert set(book.keys()) == {"name", "title", "author", "size", "mtime"}
    assert book["name"] == BOOK
    assert book["title"] == "Renamed Novel"
    assert book["author"] is None
    assert book["size"] == 0
    assert isinstance(book["mtime"], (int, float))
    assert library_entry(client, BOOK)["title"] == "Renamed Novel"
    assert read_sidecar(env) == {BOOK: {"title": "Renamed Novel"}}
    assert not sidecar_tmp_path(env).exists()


def test_edit_author_only_keeps_stem_title(env):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK), json={"author": "Jane Doe"})
    assert response.status_code == 200
    book = response.json()["book"]
    assert book["author"] == "Jane Doe"
    assert book["title"] == "alpha"
    assert read_sidecar(env) == {BOOK: {"author": "Jane Doe"}}
    entry = library_entry(client, BOOK)
    assert entry["author"] == "Jane Doe"
    assert entry["title"] == "alpha"


def test_edit_both_fields_stores_both(env):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK),
                           json={"title": "T", "author": "A"})
    assert response.status_code == 200
    book = response.json()["book"]
    assert book["title"] == "T"
    assert book["author"] == "A"
    assert read_sidecar(env) == {BOOK: {"title": "T", "author": "A"}}


def test_second_edit_preserves_previously_edited_field(env):
    seed_book(env)
    client = TestClient(env.server.app)
    first = client.post(edit_url(BOOK), json={"title": "First Title"})
    assert first.status_code == 200
    second = client.post(edit_url(BOOK), json={"author": "Late Author"})
    assert second.status_code == 200
    book = second.json()["book"]
    assert book["title"] == "First Title"
    assert book["author"] == "Late Author"
    assert read_sidecar(env) == {BOOK: {"title": "First Title",
                                        "author": "Late Author"}}
    entry = library_entry(client, BOOK)
    assert entry["title"] == "First Title"
    assert entry["author"] == "Late Author"


def test_edit_url_encoded_name_with_spaces(env):
    seed_book(env, SPACED_BOOK)
    client = TestClient(env.server.app)
    response = client.post(edit_url(SPACED_BOOK), json={"title": "Spaced Title"})
    assert response.status_code == 200
    assert response.json()["book"]["name"] == SPACED_BOOK
    assert read_sidecar(env) == {SPACED_BOOK: {"title": "Spaced Title"}}
    assert library_entry(client, SPACED_BOOK)["title"] == "Spaced Title"


def test_edit_null_field_is_treated_as_not_provided(env):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK),
                           json={"title": None, "author": "Jane Doe"})
    assert response.status_code == 200
    book = response.json()["book"]
    assert book["author"] == "Jane Doe"
    assert book["title"] == "alpha"
    assert read_sidecar(env) == {BOOK: {"author": "Jane Doe"}}


def test_edit_unknown_book_returns_404(env):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url("ghost.epub"), json={"title": "X"})
    assert response.status_code == 404
    assert "error" in response.json()
    assert not sidecar_path(env).exists()


def test_edit_name_sanitizing_to_missing_file_returns_404(env):
    seed_book(env, "real book.epub")
    client = TestClient(env.server.app)
    response = client.post(edit_url("real@book.epub"), json={"title": "X"})
    assert response.status_code == 404
    assert "error" in response.json()
    assert not sidecar_path(env).exists()


def test_edit_metadata_json_name_is_refused(env):
    seed_book(env)
    client = TestClient(env.server.app)
    before = client.post(edit_url(SIDECAR), json={"title": "X"})
    assert before.status_code == 404
    assert "error" in before.json()
    assert not sidecar_path(env).exists()
    ok = client.post(edit_url(BOOK), json={"title": "Real Edit"})
    assert ok.status_code == 200
    stored = read_sidecar(env)
    after = client.post(edit_url(SIDECAR), json={"title": "X"})
    assert after.status_code == 404
    assert "error" in after.json()
    assert read_sidecar(env) == stored


def test_edit_unknown_book_is_checked_before_body_validation(env):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url("ghost.epub"), content=b"{not json",
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 404
    assert "error" in response.json()


def test_edit_empty_object_returns_400(env):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK), json={})
    assert response.status_code == 400
    assert "error" in response.json()
    assert not sidecar_path(env).exists()
    assert library_entry(client, BOOK)["title"] == "alpha"


def test_edit_both_fields_null_returns_400(env):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK),
                           json={"title": None, "author": None})
    assert response.status_code == 400
    assert "error" in response.json()
    assert not sidecar_path(env).exists()


@pytest.mark.parametrize("body", [
    {"title": 123},
    {"title": True},
    {"author": ["Jane"]},
    {"title": {"name": "x"}},
])
def test_edit_non_string_field_returns_400(env, body):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK), json=body)
    assert response.status_code == 400
    assert "error" in response.json()
    assert not sidecar_path(env).exists()


@pytest.mark.parametrize("body", [
    {"title": "   "},
    {"title": "\x00\x01\x7f\x85"},
    {"author": "\t\n "},
])
def test_edit_field_empty_after_cleaning_returns_400(env, body):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK), json=body)
    assert response.status_code == 400
    assert "error" in response.json()
    assert not sidecar_path(env).exists()


@pytest.mark.parametrize("body", [
    {"title": "t" * 201},
    {"author": "a" * 201},
])
def test_edit_field_longer_than_200_chars_returns_400(env, body):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK), json=body)
    assert response.status_code == 400
    assert "error" in response.json()
    assert not sidecar_path(env).exists()
    entry = library_entry(client, BOOK)
    assert entry["title"] == "alpha"
    assert entry["author"] is None


def test_edit_malformed_json_body_returns_400(env):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK), content=b"{not json",
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert "error" in response.json()
    assert not sidecar_path(env).exists()


@pytest.mark.parametrize("raw", [
    "[1, 2, 3]",
    '"just a string"',
    "42",
    "null",
    "true",
])
def test_edit_non_object_json_body_returns_400(env, raw):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK), content=raw.encode(),
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert "error" in response.json()
    assert not sidecar_path(env).exists()


def test_edit_exactly_200_chars_is_accepted(env):
    seed_book(env)
    client = TestClient(env.server.app)
    title = "t" * 200
    response = client.post(edit_url(BOOK), json={"title": title})
    assert response.status_code == 200
    assert response.json()["book"]["title"] == title
    assert read_sidecar(env) == {BOOK: {"title": title}}
    assert library_entry(client, BOOK)["title"] == title


def test_edit_strips_control_chars_before_storing(env):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK), json={"title": "My\x00 Novel"})
    assert response.status_code == 200
    assert response.json()["book"]["title"] == "My Novel"
    assert read_sidecar(env) == {BOOK: {"title": "My Novel"}}
    assert library_entry(client, BOOK)["title"] == "My Novel"
    response = client.post(edit_url(BOOK),
                           json={"author": "A\x7fB\x85C\x1fD"})
    assert response.status_code == 200
    assert response.json()["book"]["author"] == "ABCD"


@pytest.mark.parametrize("url", TRAVERSAL_URLS)
def test_edit_traversal_payload_is_refused_without_stray_files(env, url):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(url, json={"title": "X", "author": "Y"})
    assert response.status_code != 200
    assert_data_files(env, {f"library/{BOOK}"})


def test_corrupt_sidecar_falls_back_and_recovers_on_edit(env):
    seed_book(env)
    sidecar_path(env).write_text("{not valid json")
    client = TestClient(env.server.app)
    response = client.get("/api/library")
    assert response.status_code == 200
    entry = library_entry(client, BOOK)
    assert entry["title"] == "alpha"
    assert entry["author"] is None
    edit = client.post(edit_url(BOOK), json={"title": "Recovered Title"})
    assert edit.status_code == 200
    assert read_sidecar(env) == {BOOK: {"title": "Recovered Title"}}
    assert library_entry(client, BOOK)["title"] == "Recovered Title"
    assert not sidecar_tmp_path(env).exists()


def test_no_tmp_file_leftover_after_repeated_edits(env):
    seed_book(env)
    client = TestClient(env.server.app)
    for i in range(3):
        response = client.post(edit_url(BOOK), json={"title": f"Title {i}"})
        assert response.status_code == 200
        assert not sidecar_tmp_path(env).exists()
    assert read_sidecar(env) == {BOOK: {"title": "Title 2"}}


def test_library_defaults_to_stem_title_and_null_author(env):
    seed_book(env)
    client = TestClient(env.server.app)
    entry = library_entry(client, BOOK)
    assert entry["title"] == "alpha"
    assert entry["author"] is None


def test_library_uses_epub_dc_fields_without_sidecar(env):
    seed_epub(env, title="EPUB Title", creator="EPUB Author")
    client = TestClient(env.server.app)
    entry = library_entry(client, BOOK)
    assert entry["title"] == "EPUB Title"
    assert entry["author"] == "EPUB Author"


def test_sidecar_overrides_epub_dc_fields(env):
    seed_epub(env, title="EPUB Title", creator="EPUB Author")
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK), json={"title": "Sidecar Title"})
    assert response.status_code == 200
    book = response.json()["book"]
    assert book["title"] == "Sidecar Title"
    assert book["author"] == "EPUB Author"
    response = client.post(edit_url(BOOK), json={"author": "Sidecar Author"})
    assert response.status_code == 200
    book = response.json()["book"]
    assert book["title"] == "Sidecar Title"
    assert book["author"] == "Sidecar Author"
    entry = library_entry(client, BOOK)
    assert entry["title"] == "Sidecar Title"
    assert entry["author"] == "Sidecar Author"


def test_opds_feeds_reflect_edited_title_and_author(env):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK),
                           json={"title": "Renamed Novel",
                                 "author": "Jane Doe"})
    assert response.status_code == 200
    for feed in ("/opds/all", "/opds/manage"):
        page = client.get(feed)
        assert page.status_code == 200
        assert "Renamed Novel" in page.text
        assert "<author><name>Jane Doe</name></author>" in page.text


def test_opds_all_omits_author_when_never_set(env):
    seed_book(env)
    client = TestClient(env.server.app)
    page = client.get("/opds/all")
    assert page.status_code == 200
    assert "<title>alpha</title>" in page.text
    assert "<author>" not in page.text


def test_get_epub_refuses_metadata_json_sidecar(env):
    seed_book(env)
    client = TestClient(env.server.app)
    assert client.get(f"/epub/{SIDECAR}").status_code == 404
    response = client.post(edit_url(BOOK), json={"title": "X"})
    assert response.status_code == 200
    assert sidecar_path(env).exists()
    assert client.get(f"/epub/{SIDECAR}").status_code == 404


def test_get_epub_serves_book_bytes(env):
    content = b"fake epub bytes \x00\x01\x02"
    seed_book(env, content=content)
    seed_book(env, SPACED_BOOK, content=b"spaced bytes")
    client = TestClient(env.server.app)
    response = client.get(f"/epub/{BOOK}")
    assert response.status_code == 200
    assert response.content == content
    spaced = client.get(f"/epub/{quote(SPACED_BOOK, safe='')}")
    assert spaced.status_code == 200
    assert spaced.content == b"spaced bytes"


import xml.etree.ElementTree as ElementTree


def seed_epub_with_mimetype(env, name=BOOK, title="", creator=""):
    path = env.data / "library" / name
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER_XML)
        z.writestr("OEBPS/content.opf",
                   OPF_TEMPLATE.format(title=title, creator=creator))
    return path


def assert_no_raw_control_chars(text):
    assert all(ord(c) >= 0x20 or c in "\n\t\r" for c in text)
    assert all(not 0x7F <= ord(c) <= 0x9F for c in text)


def test_api_delete_refuses_metadata_json_sidecar(env):
    seed_book(env)
    client = TestClient(env.server.app)
    edit = client.post(edit_url(BOOK), json={"title": "Edited Title"})
    assert edit.status_code == 200
    assert sidecar_path(env).exists()
    response = client.post("/api/delete", json={"name": SIDECAR})
    assert response.status_code == 200
    assert response.json()["deleted"] is False
    assert sidecar_path(env).exists()
    assert read_sidecar(env) == {BOOK: {"title": "Edited Title"}}
    assert library_entry(client, BOOK)["title"] == "Edited Title"


def test_opds_delete_refuses_metadata_json_sidecar(env):
    seed_book(env)
    client = TestClient(env.server.app)
    edit = client.post(edit_url(BOOK), json={"title": "Edited Title"})
    assert edit.status_code == 200
    assert sidecar_path(env).exists()
    response = client.get(f"/opds/delete?name={quote(SIDECAR, safe='')}")
    assert response.status_code == 200
    assert sidecar_path(env).exists()
    assert read_sidecar(env) == {BOOK: {"title": "Edited Title"}}
    assert library_entry(client, BOOK)["title"] == "Edited Title"


def test_api_delete_still_deletes_real_book(env):
    seed_book(env)
    client = TestClient(env.server.app)
    edit = client.post(edit_url(BOOK), json={"title": "Edited Title"})
    assert edit.status_code == 200
    response = client.post("/api/delete", json={"name": BOOK})
    assert response.status_code == 200
    assert response.json()["deleted"] is True
    assert not (env.data / "library" / BOOK).exists()
    books = client.get("/api/library").json()["books"]
    assert [b["name"] for b in books] == []


def test_delete_book_removes_metadata_override(env):
    other = "beta.epub"
    seed_book(env, BOOK)
    seed_book(env, other)
    sidecar_path(env).write_text(json.dumps({
        BOOK: {"title": "Alpha Title", "author": "Alpha Author"},
        other: {"title": "Beta Title"},
    }))
    client = TestClient(env.server.app)
    response = client.post("/api/delete", json={"name": BOOK})
    assert response.status_code == 200
    assert response.json()["deleted"] is True
    assert not (env.data / "library" / BOOK).exists()
    assert read_sidecar(env) == {other: {"title": "Beta Title"}}


def test_delete_book_without_metadata_sidecar_does_not_create_it(env):
    seed_book(env, BOOK)
    assert not sidecar_path(env).exists()
    client = TestClient(env.server.app)
    response = client.post("/api/delete", json={"name": BOOK})
    assert response.status_code == 200
    assert response.json()["deleted"] is True
    assert not (env.data / "library" / BOOK).exists()
    assert not sidecar_path(env).exists()


@pytest.mark.parametrize("feed", ["/opds/all", "/opds/manage"])
def test_opds_feed_escapes_edited_title_and_author(env, feed):
    seed_book(env)
    client = TestClient(env.server.app)
    response = client.post(edit_url(BOOK), json={
        "title": 'A & B <C> "D"',
        "author": "O'Brien <x>",
    })
    assert response.status_code == 200
    page = client.get(feed)
    assert page.status_code == 200
    body = page.text
    assert "&amp;" in body
    assert "&lt;" in body
    assert "<C>" not in body
    assert "<x>" not in body
    ElementTree.fromstring(page.content)


EPUB_CONTROL_CASES = [
    ("Raw\x0bTitle", "", "RawTitle", None),
    ("Ref&#11;Title", "", "RefTitle", None),
    ("Clean Title", "Raw\x01Author", "Clean Title", "RawAuthor"),
]


@pytest.mark.parametrize("opf_title, opf_creator, expected_title, expected_author",
                         EPUB_CONTROL_CASES)
def test_epub_fallback_strips_control_chars(env, opf_title, opf_creator,
                                            expected_title, expected_author):
    seed_epub_with_mimetype(env, title=opf_title, creator=opf_creator)
    client = TestClient(env.server.app)
    listing = client.get("/api/library")
    assert listing.status_code == 200
    assert_no_raw_control_chars(listing.text)
    entry = library_entry(client, BOOK)
    assert entry["title"] == expected_title
    assert entry["author"] == expected_author
    feed = client.get("/opds/all")
    assert feed.status_code == 200
    assert_no_raw_control_chars(feed.text)
    assert expected_title in feed.text
    ElementTree.fromstring(feed.content)
