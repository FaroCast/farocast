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
