"""The local API guard: right host only, no cross-site browser requests, and a per-install token for changes.

No network: the app is called in-process. The token file lives in a throwaway data folder.
"""
from __future__ import annotations

import os
import pathlib
import stat
import tempfile

import pytest

pytestmark = pytest.mark.guard
HOME_VAR = "FAROCAST_HOME"
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-guard-test-"))
CFG = {"studio": {"api_host": "127.0.0.1", "api_port": 8765, "ui_port": 3100}}
LOCAL = {"host": "127.0.0.1:8765"}


@pytest.fixture(autouse=True)
def home(monkeypatch):
    h = pathlib.Path(tempfile.mkdtemp(dir=_TMP))
    monkeypatch.setenv(HOME_VAR, str(h))
    return h


def S():
    from studio_api import security
    return security


def test_token_is_made_once_and_private(home):
    t = S().ensure_token()
    assert len(t) >= 32 and S().ensure_token() == t
    f = home / "api-token"
    assert f.read_text().strip() == t and stat.S_IMODE(os.stat(f).st_mode) == 0o600


def test_wrong_host_is_refused_even_with_the_token():
    t = S().ensure_token()
    for host in ("evil.example:8765", "127.0.0.1:9999", "localhost", ""):
        bad = S().check("POST", "/api/queue", {"host": host, "x-farocast-token": t}, CFG)
        assert bad and bad[0] == 403 and bad[1]["code"] == "host"
    for host in ("127.0.0.1:8765", "localhost:8765", "[::1]:8765"):
        assert S().check("GET", "/api/health", {"host": host}, CFG) is None


def test_cross_site_browser_requests_are_refused():
    t = S().ensure_token()
    other = {**LOCAL, "origin": "https://evil.example", "x-farocast-token": t}
    assert S().check("POST", "/api/schedule/x/approve", other, CFG)[1]["code"] == "origin"
    no_origin = {**LOCAL, "sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors"}
    assert S().check("GET", "/api/schedule", no_origin, CFG)[1]["code"] == "origin"
    assert S().check("POST", "/api/queue", {**LOCAL, "origin": "null", "x-farocast-token": t}, CFG)[0] == 403
    # an image on Studio's own page (UI on localhost:3100, API on 127.0.0.1:8765) sends only a Referer
    img = {**LOCAL, "sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors", "referer": "http://localhost:3100/"}
    assert S().check("GET", "/api/media/file/a.png", img, CFG) is None
    assert S().check("GET", "/api/media/file/a.png", {**img, "referer": "https://evil.example/p"}, CFG) is not None
    # the UI's own addresses pass, including the development UI on ui_port
    for o in ("http://127.0.0.1:8765", "http://localhost:3100"):
        h = {**LOCAL, "origin": o, "sec-fetch-site": "cross-site", "x-farocast-token": t}
        assert S().check("POST", "/api/queue", h, CFG) is None


def test_oauth_callback_may_arrive_from_the_platform_page():
    nav = {**LOCAL, "sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate"}
    assert S().check("GET", "/api/connect/linkedin/callback", nav, CFG) is None
    assert S().check("GET", "/api/schedule", nav, CFG) is not None


def test_changes_and_key_reads_need_the_token():
    t = S().ensure_token()
    assert S().check("POST", "/api/schedule/x/approve", LOCAL, CFG)[0] == 401
    assert S().check("POST", "/api/schedule/x/approve", {**LOCAL, "x-farocast-token": "wrong" * 10}, CFG)[0] == 401
    assert S().check("POST", "/api/schedule/x/approve", {**LOCAL, "x-farocast-token": t}, CFG) is None
    assert S().check("PUT", "/api/secrets/OPENAI_API_KEY", {**LOCAL, "authorization": f"Bearer {t}"}, CFG) is None
    assert S().check("GET", "/api/secrets/OPENAI_API_KEY", LOCAL, CFG)[0] == 401
    assert S().check("GET", "/api/secrets", LOCAL, CFG) is None  # the masked list
    assert S().check("GET", "/api/health", LOCAL, CFG) is None
    assert S().check("OPTIONS", "/api/queue", LOCAL, CFG) is None  # CORS preflight


def test_the_app_enforces_it_end_to_end(monkeypatch):
    from fastapi.testclient import TestClient
    from studio_api import app as A
    monkeypatch.setattr(A, "_boot", {**A._boot, "studio": {**(A._boot.get("studio") or {}), **CFG["studio"]}})
    c = TestClient(A.app, base_url="http://127.0.0.1:8765")
    assert c.get("/api/health").status_code != 403
    r = c.post("/api/schedule/00000000-0000-0000-0000-000000000000/approve", json={"by": "someone"})
    assert r.status_code == 401 and r.json()["code"] == "token"
    rebind = TestClient(A.app, base_url="http://attacker.example:8765")
    assert rebind.get("/api/health").status_code == 403
    r = c.post("/api/schedule/00000000-0000-0000-0000-000000000000/approve", json={"by": "someone"},
               headers={"x-farocast-token": S().ensure_token(), "x-farocast-client": "test-agent"})
    assert r.status_code == 404  # past the guard; the post simply does not exist
    pre = c.options("/api/queue", headers={"origin": "http://localhost:3100", "access-control-request-method": "POST",
                                           "access-control-request-headers": "x-farocast-token"})
    assert pre.headers.get("access-control-allow-origin") == "http://localhost:3100"
    evil = c.options("/api/queue", headers={"origin": "https://evil.example", "access-control-request-method": "POST"})
    assert evil.headers.get("access-control-allow-origin") is None


def test_client_name_is_recorded():
    assert S().client_of({"x-farocast-client": "claude-code agent"}) == "claude-code agent"
    assert S().client_of({"user-agent": "curl/8.5"}) == "token holder (curl/8.5)"
