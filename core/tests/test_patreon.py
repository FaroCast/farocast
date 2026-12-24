"""Patreon: a hand-posted platform with a read-only summary (campaign, members, latest posts), and the paid-pair check
that flags a paid post without its planned copy. Nothing is paired by default. No network: the API call is replaced.

Run: python -m pytest core/tests/test_patreon.py
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from fastapi.testclient import TestClient  # noqa: E402

from platform_api import patreon as P  # noqa: E402
from studio_api import app as A  # noqa: E402
from studio_api import library as L  # noqa: E402

client = TestClient(A.app)

CAMPAIGN = {"data": [{"id": "42", "attributes": {"creation_name": "Example Studio", "url": "https://www.patreon.com/example",
                                                 "patron_count": 17}}]}
POSTS = {"data": [{"id": "1", "attributes": {"title": "Notes for members", "published_at": "2026-01-02T10:00:00Z",
                                             "url": "/posts/notes-1", "is_public": False, "is_paid": False}},
                  {"id": "2", "attributes": {"title": "Open post", "url": "https://www.patreon.com/posts/open-2",
                                             "is_public": True}}]}


def _fake_call(seen):
    def call(method, url, body=None, token=None, **kw):
        seen.append((method, url, token))
        return POSTS if "/posts" in url else CAMPAIGN
    return call


def test_patreon_is_manual_and_read_only():
    c = A.cfg()
    assert c["platforms"]["patreon"]["method"] == "manual"
    assert not hasattr(P, "post") and not hasattr(P, "upload")  # the API cannot make posts
    assert c["paid_pairs"]["pairs"] == {}  # nothing paired by default


def test_summary_without_a_token_says_what_to_do(monkeypatch):
    monkeypatch.delenv("PATREON_CREATOR_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr("platform_api._http.secret", lambda name: "")
    r = client.get("/api/patreon/summary").json()
    assert r["connected"] is False and "PATREON_CREATOR_ACCESS_TOKEN" in r["next_step"]


def test_summary_reads_campaign_and_posts_with_get_only(monkeypatch):
    seen = []
    monkeypatch.setattr(P, "secret", lambda name: "tok")
    monkeypatch.setattr("platform_api._http.secret", lambda name: "tok")
    monkeypatch.setattr(P, "call", _fake_call(seen))
    r = client.get("/api/patreon/summary").json()
    assert r["ok"] is True and r["campaign"]["name"] == "Example Studio" and r["campaign"]["patron_count"] == 17
    assert [p["url"] for p in r["posts"]] == ["https://www.patreon.com/posts/notes-1", "https://www.patreon.com/posts/open-2"]
    assert r["members_only"] == 1
    assert {m for m, _u, _t in seen} == {"GET"} and "/campaigns/42/posts" in seen[1][1]
    assert P.check({})["patron_count"] == 17


def _post(topic: pathlib.Path, platform: str, front: str) -> pathlib.Path:
    f = topic / platform / "posts" / f"2026-01-05-{platform}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"---\ntitle: A piece\n{front}---\n\nThe text.\n")
    return f


def _cfg(root: pathlib.Path, paired: bool = True):
    c = A.cfg()
    c = {**c, "workspace": {**(c.get("workspace") or {}), "root": str(root)}}
    return {**c, "paid_pairs": {**c["paid_pairs"], "pairs": {"substack": "patreon"} if paired else {}}}


def test_a_paid_post_without_its_copy_has_an_issue_once_paired(tmp_path):
    topic = tmp_path / "topic"
    f = _post(topic, "substack", "paid: true\n")
    assert not [i for i in L.read_post(f, topic, _cfg(tmp_path, False))["issues"] if i.startswith("paid on")]  # not paired
    issues = [i for i in L.read_post(f, topic, _cfg(tmp_path))["issues"] if i.startswith("paid on")]
    assert issues == ["paid on substack but no patreon copy planned (patreon_url, or a patreon post in this project)"]
    f2 = _post(topic / "b", "substack", "audience: paid\npatreon_url: https://www.patreon.com/posts/x-1\n")
    assert not [i for i in L.read_post(f2, topic / "b", _cfg(tmp_path))["issues"] if i.startswith("paid on")]
    free = _post(topic / "c", "substack", "audience: everyone\n")
    assert not [i for i in L.read_post(free, topic / "c", _cfg(tmp_path))["issues"] if i.startswith("paid on")]


def test_a_patreon_post_in_the_same_project_counts_as_the_copy(tmp_path):
    topic = tmp_path / "topic"
    _post(topic, "substack", "paid: yes\n")
    _post(topic, "patreon", "status: draft\n")
    posts = L.scan_topic(topic, _cfg(tmp_path), full=True)["posts"]
    assert not [i for p in posts for i in p["issues"] if i.startswith("paid on")]
