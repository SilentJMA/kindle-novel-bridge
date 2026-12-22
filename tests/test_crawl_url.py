import subprocess

from conftest import make_job
from followup_support import plain_server  # noqa: F401  (pytest fixture)

JOB_ID = "abc123def456"
REPORTED_URL = "https://novelbuddy.com/titles/1yDEA4Dm-warlock-of-the-magus-world"


def test_reported_failure_is_rewritten_to_the_bare_slug(plain_server):
    assert (plain_server.crawl_url(REPORTED_URL)
            == "https://novelbuddy.com/warlock-of-the-magus-world")


def test_every_novelbuddy_host_is_rewritten_in_place(plain_server):
    for host in ("novelbuddy.me", "novelbuddy.io", "novelbuddy.com"):
        url = f"https://{host}/titles/yDBEgPYp-walker-of-the-worlds"
        assert (plain_server.crawl_url(url)
                == f"https://{host}/walker-of-the-worlds")


def test_www_host_and_query_survive(plain_server):
    assert (plain_server.crawl_url(
                "https://www.novelbuddy.com/titles/6Ye4568b-some-book?page=2")
            == "https://www.novelbuddy.com/some-book?page=2")


def test_trailing_slash_is_tolerated(plain_server):
    assert (plain_server.crawl_url(REPORTED_URL + "/")
            == "https://novelbuddy.com/warlock-of-the-magus-world")


def test_other_sources_are_untouched(plain_server):
    for url in ("https://www.royalroad.com/fiction/57076/superhero-rehab",
                "https://fenrirealm.com/novel/absolute-regression",
                "https://novelfire.net/book/some-book"):
        assert plain_server.crawl_url(url) == url


def test_already_bare_novelbuddy_url_is_untouched(plain_server):
    url = "https://novelbuddy.me/warlock-of-the-magus-world"
    assert plain_server.crawl_url(url) == url


def test_paths_that_are_not_titles_are_untouched(plain_server):
    for url in ("https://novelbuddy.me/titles/1yDEA4Dm",          # no slug
                "https://novelbuddy.me/novel/some-book",           # other route
                "https://novelbuddy.me/titles/a/b",                # extra segment
                "https://novelbuddy.me/"):
        assert plain_server.crawl_url(url) == url


def test_run_job_hands_the_rewritten_url_to_the_crawler(env):
    job = make_job(url=REPORTED_URL, status="queued")
    env.seed_jobs([job])
    env.server.run_job(JOB_ID)
    argv = env.calls["cmds"][0]["cmd"]
    assert argv[argv.index("crawl") + 1] == (
        "https://novelbuddy.com/warlock-of-the-magus-world")
    assert env.server.get_job(JOB_ID)["url"] == REPORTED_URL


def test_resume_sends_the_same_rewritten_url(env):
    job = make_job(url=REPORTED_URL, status="queued", resume_count=1)
    env.seed_jobs([job])
    (env.data / "work" / JOB_ID).mkdir(parents=True)
    env.server.run_job(JOB_ID, resume=True)
    argv = env.calls["cmds"][0]["cmd"]
    assert "--resume" in argv
    assert argv[argv.index("crawl") + 1] == (
        "https://novelbuddy.com/warlock-of-the-magus-world")


def test_failure_still_names_the_source_from_the_submitted_url(env):
    job = make_job(url=REPORTED_URL, status="queued", source="novelbuddy")
    env.seed_jobs([job])
    env.calls["handler"] = lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 1, stdout="HTTPError: 404 /titles/by-slug/titles", stderr="")
    env.server.run_job(JOB_ID)
    stored = env.server.get_job(JOB_ID)
    assert stored["fail_reason"] == "source_error"
    assert "source 'novelbuddy' appears broken" in stored["log"]
