"""LinkedIn through the official Share on LinkedIn product: OAuth on a localhost callback, text and link posts.

No network and no live account: every HTTP call is replaced, and the key file lives in a throwaway data folder.
Run: python -m pytest core/tests/test_linkedin_api.py
"""
from __future__ import annotations

import pathlib
import sys
import tempfile
import time
import urllib.parse

import pytest

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-linkedin-test-"))
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from platform_api import linkedin  # noqa: E402
from platform_api._http import ApiError  # noqa: E402

KEYS = ("LINKEDIN_CLIENT_ID", "LINKEDIN_CLIENT_SECRET", "LINKEDIN_ACCESS_TOKEN", "LINKEDIN_TOKEN_EXPIRES_AT",
        "LINKEDIN_MEMBER_URN", "LINKEDIN_MEMBER_NAME")


@pytest.fixture(autouse=True)
def home(monkeypatch):
    h = pathlib.Path(tempfile.mkdtemp(dir=_TMP))
    monkeypatch.setenv("FAROCAST_HOME", str(h))
    monkeypatch.setenv("FAROCAST_CONFIG", str(h / "config.yaml"))
    (h / "config.yaml").write_text("notifications:\n  desktop: false\n")
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    return h


def _connected(monkeypatch, expires=None):
    monkeypatch.setenv("LINKEDIN_ACCESS_TOKEN", "tok")
    monkeypatch.setenv("LINKEDIN_MEMBER_URN", "urn:li:person:abc123")
    monkeypatch.setenv("LINKEDIN_TOKEN_EXPIRES_AT", str(expires or int(time.time()) + 3600))


def _fake_post(seen, urn="urn:li:share:7001"):
    def fake(method, url, body=None, token=None, headers=None, timeout=30, form=None, with_headers=False):
        seen.update(method=method, url=url, body=body, token=token, headers=headers, with_headers=with_headers)
        return ({}, {"x-restli-id": urn}) if with_headers else {}
    return fake


def test_authorize_url_asks_for_posting_and_identity(monkeypatch):
    monkeypatch.setenv("LINKEDIN_CLIENT_ID", "cid")
    monkeypatch.setenv("LINKEDIN_CLIENT_SECRET", "sec")
    url = linkedin.authorize_url({}, "http://127.0.0.1:8765/api/connect/linkedin/callback", "st8")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert url.startswith("https://www.linkedin.com/oauth/v2/authorization?")
    assert q["scope"] == ["openid profile w_member_social"] and q["state"] == ["st8"] and q["client_id"] == ["cid"]
    assert q["redirect_uri"] == ["http://127.0.0.1:8765/api/connect/linkedin/callback"] and q["response_type"] == ["code"]


def test_without_a_developer_app_it_says_what_to_do():
    with pytest.raises(ApiError, match="LINKEDIN_CLIENT_ID"):
        linkedin.authorize_url({}, "http://x", "s")


def test_exchange_sends_a_form_and_learns_the_member(monkeypatch):
    monkeypatch.setenv("LINKEDIN_CLIENT_ID", "cid")
    monkeypatch.setenv("LINKEDIN_CLIENT_SECRET", "sec")
    calls = []

    def fake(method, url, body=None, token=None, headers=None, timeout=30, form=None, with_headers=False):
        calls.append((method, url, form, token))
        if url.endswith("/accessToken"):
            return {"access_token": "new-token", "expires_in": 5184000}
        return {"sub": "abc123", "name": "Alex Writer"}

    monkeypatch.setattr(linkedin, "call", fake)
    got = linkedin.exchange("the-code", {}, "http://127.0.0.1:8765/cb")
    assert got["member_urn"] == "urn:li:person:abc123" and got["name"] == "Alex Writer"
    assert got["expires_at"] > time.time() + 5_000_000
    method, url, form, _ = calls[0]
    assert method == "POST" and url == linkedin.TOKEN_URL
    assert form == {"grant_type": "authorization_code", "code": "the-code", "redirect_uri": "http://127.0.0.1:8765/cb",
                    "client_id": "cid", "client_secret": "sec"}
    assert calls[1][1] == "https://api.linkedin.com/v2/userinfo" and calls[1][3] == "new-token"


def test_text_post_uses_the_posts_api(monkeypatch):
    _connected(monkeypatch)
    seen = {}
    monkeypatch.setattr(linkedin, "call", _fake_post(seen))
    r = linkedin.post("A plain post with no link.", {"api": {"version": "202611"}})
    assert r == {"url": "https://www.linkedin.com/feed/update/urn:li:share:7001/", "id": "urn:li:share:7001"}
    assert seen["url"] == "https://api.linkedin.com/rest/posts" and seen["token"] == "tok"
    assert seen["headers"] == {"X-Restli-Protocol-Version": "2.0.0", "Linkedin-Version": "202611"}
    b = seen["body"]
    assert b["author"] == "urn:li:person:abc123" and b["commentary"] == "A plain post with no link."
    assert b["lifecycleState"] == "PUBLISHED" and b["visibility"] == "PUBLIC" and "content" not in b


def test_link_post_gets_an_article_card(monkeypatch):
    _connected(monkeypatch)
    seen = {}
    monkeypatch.setattr(linkedin, "call", _fake_post(seen))
    linkedin.post("Why plain files last\n\nRead it here: https://example.org/plain-files.", {})
    assert seen["body"]["content"]["article"] == {"source": "https://example.org/plain-files", "title": "Why plain files last"}


def test_ugc_endpoint_is_an_option(monkeypatch):
    _connected(monkeypatch)
    seen = {}
    monkeypatch.setattr(linkedin, "call", _fake_post(seen, "urn:li:ugcPost:55"))
    r = linkedin.post("Hello https://example.org/a", {"api": {"endpoint": "ugc"}})
    assert seen["url"] == "https://api.linkedin.com/v2/ugcPosts" and "Linkedin-Version" not in seen["headers"]
    share = seen["body"]["specificContent"]["com.linkedin.ugc.ShareContent"]
    assert share["shareMediaCategory"] == "ARTICLE" and share["media"][0]["originalUrl"] == "https://example.org/a"
    assert r["url"].endswith("urn:li:ugcPost:55/")


def test_not_connected_expired_and_too_long_are_clear(monkeypatch):
    with pytest.raises(ApiError, match="not connected"):
        linkedin.post("hi", {})
    _connected(monkeypatch, expires=int(time.time()) - 10)
    with pytest.raises(ApiError, match="expired"):
        linkedin.post("hi", {})
    with pytest.raises(ApiError, match="allows 3000"):
        linkedin.post("a" * 3001, {})


def test_linkedin_is_an_api_adapter_that_reads_nothing():
    from platform_api import get, reads
    assert get("linkedin") is linkedin and reads("linkedin", "metrics") is None and reads("linkedin", "comments") is None


def test_connect_flow_checks_state_and_keeps_the_token_out_of_the_browser(monkeypatch, home):
    from fastapi.testclient import TestClient
    from studio_api import app as A
    from studio_api import connect
    from agent import activity
    monkeypatch.setattr(activity, "desktop", lambda *a, **k: None)
    c = TestClient(A.app)
    assert c.post("/api/connect/linkedin/start").status_code == 400  # no developer app yet
    monkeypatch.setenv("LINKEDIN_CLIENT_ID", "cid")
    monkeypatch.setenv("LINKEDIN_CLIENT_SECRET", "sec")
    r = c.post("/api/connect/linkedin/start").json()
    state = urllib.parse.parse_qs(urllib.parse.urlparse(r["url"]).query)["state"][0]
    assert r["redirect_uri"] == "http://127.0.0.1:8765/api/connect/linkedin/callback"

    bad = c.get("/api/connect/linkedin/callback", params={"state": "made-up", "code": "x"})
    assert bad.status_code == 400 and "not started from Farocast" in bad.text

    monkeypatch.setattr(linkedin, "exchange", lambda code, pc, redirect: {
        "access_token": "secret-token", "expires_at": int(time.time()) + 100, "member_urn": "urn:li:person:abc", "name": "Alex"})
    ok = c.get("/api/connect/linkedin/callback", params={"state": state, "code": "the-code"})
    assert ok.status_code == 200 and "Signed in as Alex" in ok.text and "secret-token" not in ok.text
    assert "LINKEDIN_ACCESS_TOKEN=secret-token" in (home / "secrets.env").read_text()
    again = c.get("/api/connect/linkedin/callback", params={"state": state, "code": "the-code"})
    assert again.status_code == 400  # a state works once
    st = c.get("/api/connect/linkedin/status").json()
    assert st["connected"] and st["name"] == "Alex" and "secret-token" not in str(st)
    c.post("/api/connect/linkedin/disconnect")
    assert "LINKEDIN_ACCESS_TOKEN" not in (home / "secrets.env").read_text()
    assert connect._STATES == {}
