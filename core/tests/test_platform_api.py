"""Official-API publishers: Bluesky link facets in UTF-8 bytes, length limits, Mastodon's retry-safe key, clear errors.

No network: the HTTP call is replaced. Run: python -m pytest core/tests
"""
from __future__ import annotations

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "shared"))

from platform_api import bluesky, mastodon  # noqa: E402
from platform_api._http import ApiError  # noqa: E402


def test_bluesky_link_facets_count_utf8_bytes():
    text = "Café notes: https://example.com/a and https://example.org/b."
    raw = text.encode()
    got = [raw[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode() for f in bluesky.facets(text)]
    assert got == ["https://example.com/a", "https://example.org/b"]


def test_bluesky_post_signs_in_then_creates_the_record(monkeypatch):
    monkeypatch.setenv("BLUESKY_APP_PASSWORD", "app-pass")
    calls = []

    def fake(method, url, body=None, token=None, headers=None, timeout=30):
        calls.append((url.rsplit("/", 1)[-1], body, token))
        if url.endswith("createSession"):
            return {"did": "did:plc:abc", "handle": "alex.bsky.social", "accessJwt": "jwt"}
        return {"uri": "at://did:plc:abc/app.bsky.feed.post/3kxyz"}

    monkeypatch.setattr(bluesky, "call", fake)
    r = bluesky.post("Hello https://example.com", {"handle": "@alex.bsky.social"})
    assert r["url"] == "https://bsky.app/profile/alex.bsky.social/post/3kxyz"
    assert calls[0][1] == {"identifier": "alex.bsky.social", "password": "app-pass"}
    record = calls[1][1]["record"]
    assert calls[1][2] == "jwt" and record["text"].startswith("Hello") and record["facets"]


def test_bluesky_refuses_a_post_over_the_limit(monkeypatch):
    monkeypatch.setenv("BLUESKY_APP_PASSWORD", "x")
    with pytest.raises(ApiError, match="allows 300"):
        bluesky.post("a" * 301, {"handle": "alex.bsky.social"})


def test_bluesky_without_credentials_says_where_to_add_them(monkeypatch):
    monkeypatch.delenv("BLUESKY_APP_PASSWORD", raising=False)
    monkeypatch.setattr(bluesky, "secret", lambda name: "")
    with pytest.raises(ApiError, match="Settings > Keys"):
        bluesky.check({"handle": "alex.bsky.social"})


def test_mastodon_post_sends_an_idempotency_key(monkeypatch):
    monkeypatch.setenv("MASTODON_TOKEN", "tok")
    seen = {}

    def fake(method, url, body=None, token=None, headers=None, timeout=30):
        seen.update(url=url, body=body, token=token, headers=headers)
        return {"url": "https://mastodon.social/@alex/1", "id": "1"}

    monkeypatch.setattr(mastodon, "call", fake)
    r = mastodon.post("Hello", {"base_url": "https://mastodon.social/"})
    assert r["url"].endswith("/1") and seen["url"] == "https://mastodon.social/api/v1/statuses"
    assert seen["token"] == "tok" and len(seen["headers"]["Idempotency-Key"]) == 32
    # the same text gives the same key, so a retried run cannot post twice
    first = seen["headers"]["Idempotency-Key"]
    mastodon.post("Hello", {"base_url": "https://mastodon.social"})
    assert seen["headers"]["Idempotency-Key"] == first


def test_mastodon_needs_an_https_server():
    with pytest.raises(ApiError, match="server's address"):
        mastodon.check({"base_url": "mastodon.social"})


# ---------- reading numbers and replies back (mocked HTTP) ----------

def _bsky_fake(calls):
    def fake(method, url, body=None, token=None, headers=None, timeout=30):
        calls.append(url)
        assert method == "GET" and token is None  # public AppView, no sign-in
        if "resolveHandle" in url:
            return {"did": "did:plc:alex"}
        if "getPosts" in url:
            return {"posts": [{"uri": "at://did:plc:alex/app.bsky.feed.post/3k1", "likeCount": 12, "repostCount": 3,
                               "replyCount": 2, "quoteCount": 1}]}
        if "getPostThread" in url:
            me = {"did": "did:plc:alex", "handle": "alex.bsky.social", "displayName": "Alex"}
            sam = {"did": "did:plc:sam", "handle": "sam.bsky.social", "displayName": "Sam"}
            return {"thread": {"post": {"uri": "at://did:plc:alex/app.bsky.feed.post/3k1", "author": me, "replyCount": 2},
                               "replies": [{"post": {"uri": "at://did:plc:sam/app.bsky.feed.post/r1", "author": sam,
                                                     "record": {"text": "Nice one", "createdAt": "2026-12-10T10:00:00Z"}},
                                            "replies": [{"post": {"uri": "at://did:plc:alex/app.bsky.feed.post/r2", "author": me,
                                                                  "record": {"text": "Thanks", "createdAt": "2026-12-10T11:00:00Z"}}}]},
                                           {"$type": "app.bsky.feed.defs#notFoundPost", "uri": "at://x/y/z", "notFound": True}]}}
        raise AssertionError(url)
    return fake


def test_bluesky_metrics_map_counts_and_resolve_the_handle_once(monkeypatch):
    calls = []
    monkeypatch.setattr(bluesky, "call", _bsky_fake(calls))
    urls = ["https://bsky.app/profile/alex.bsky.social/post/3k1", "https://bsky.app/profile/alex.bsky.social/post/gone",
            "https://example.com/not-bluesky"]
    got = bluesky.metrics(urls, {})
    assert got[urls[0]] == {"reactions": 12, "reposts": 3, "comments": 2, "shares": 1, "quotes": 1}
    assert "not found" in got[urls[1]]["error"] and "not a bsky.app" in got[urls[2]]["error"]
    assert sum("resolveHandle" in c for c in calls) == 1
    assert all(c.startswith("https://public.api.bsky.app/xrpc/") for c in calls)


def test_bluesky_comments_walk_the_thread(monkeypatch):
    monkeypatch.setattr(bluesky, "call", _bsky_fake([]))
    url = "https://bsky.app/profile/alex.bsky.social/post/3k1"
    got = bluesky.comments([url], {})[url]
    assert got["count"] == 2 and [r["text"] for r in got["comments"]] == ["Nice one", "Thanks"]
    sam, mine = got["comments"]
    assert sam["author_is_me"] is False and sam["parent_external_id"].endswith("/3k1")
    assert mine["author_is_me"] is True and mine["parent_external_id"].endswith("/r1")
    assert sam["url"] == "https://bsky.app/profile/sam.bsky.social/post/r1"


def _masto_fake(calls):
    def fake(method, url, body=None, token=None, headers=None, timeout=30):
        calls.append((url, token))
        if url.endswith("/context"):
            return {"descendants": [
                {"id": "201", "url": "https://mastodon.social/@sam/201", "in_reply_to_id": "100", "created_at": "2026-12-10T10:00:00Z",
                 "content": "<p>Good point &amp; well put</p>", "account": {"id": "9", "acct": "sam", "display_name": "Sam", "url": "https://mastodon.social/@sam"}},
                {"id": "202", "url": "https://mastodon.social/@alex/202", "in_reply_to_id": "201", "created_at": "2026-12-10T11:00:00Z",
                 "content": "<p>Thank you</p>", "account": {"id": "1", "acct": "alex", "url": "https://mastodon.social/@alex"}}]}
        return {"id": "100", "favourites_count": 7, "reblogs_count": 2, "replies_count": 2, "account": {"id": "1"}}
    return fake


def test_mastodon_metrics_and_replies_need_no_token(monkeypatch):
    monkeypatch.setenv("MASTODON_TOKEN", "tok")
    calls = []
    monkeypatch.setattr(mastodon, "call", _masto_fake(calls))
    url = "https://mastodon.social/@alex/100"
    assert mastodon.metrics([url], {})[url] == {"reactions": 7, "reposts": 2, "comments": 2}
    got = mastodon.comments([url], {})[url]
    assert [r["text"] for r in got["comments"]] == ["Good point & well put", "Thank you"]
    assert got["comments"][0]["author_is_me"] is False and got["comments"][1]["author_is_me"] is True
    assert got["comments"][1]["parent_external_id"] == "201"
    assert all(tok is None for _, tok in calls)  # the posting token is never sent on reads
    assert calls[0][0] == "https://mastodon.social/api/v1/statuses/100"
    assert "not a Mastodon" in mastodon.metrics(["https://example.com/x"], {})["https://example.com/x"]["error"]


def test_reads_are_found_for_api_platforms_only():
    from platform_api import reads
    assert reads("bluesky", "metrics") is bluesky.metrics and reads("mastodon", "comments") is mastodon.comments
    assert reads("x", "metrics") is None
