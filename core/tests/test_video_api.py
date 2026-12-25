"""Video hosts through their official APIs: YouTube (resumable upload, Connect YouTube), Vimeo (tus), a Facebook Page
(text posts, upload in parts), Instagram Reels (resumable upload) and TikTok (Content Posting API), and the runner's
upload route with its gates.

No network and no live account: every HTTP call is replaced, and keys live in a throwaway data folder.
Run: python -m pytest core/tests/test_video_api.py
"""
from __future__ import annotations

import copy
import json
import os
import pathlib
import sys
import tempfile
import urllib.parse
import uuid

import pytest

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-video-api-test-"))
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from platform_api import ADAPTERS, facebook, instagram, tiktok, vimeo, youtube  # noqa: E402
from platform_api._http import ApiError, mask  # noqa: E402
from platform_api._video import video_file  # noqa: E402

KEYS = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN", "YOUTUBE_CHANNEL_NAME", "VIMEO_ACCESS_TOKEN",
        "FACEBOOK_PAGE_ACCESS_TOKEN", "INSTAGRAM_ACCESS_TOKEN", "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET",
        "TIKTOK_ACCESS_TOKEN", "TIKTOK_REFRESH_TOKEN")


@pytest.fixture(autouse=True)
def home(monkeypatch):
    h = pathlib.Path(tempfile.mkdtemp(dir=_TMP))
    monkeypatch.setenv("FAROCAST_HOME", str(h))
    monkeypatch.setenv("FAROCAST_CONFIG", str(h / "config.yaml"))
    (h / "config.yaml").write_text(f'workspace:\n  root: "{h / "ws"}"\nnotifications:\n  desktop: false\n')
    (h / "ws").mkdir()
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    youtube._TOKEN.clear()
    return h


def _video(folder: pathlib.Path, size: int = 1000) -> pathlib.Path:
    f = folder / "clip.mp4"
    f.write_bytes(os.urandom(size))
    return f


def test_every_video_host_is_an_adapter_and_rumble_is_not():
    for p in ("youtube", "vimeo", "facebook", "instagram", "tiktok"):
        assert hasattr(ADAPTERS[p], "upload") and hasattr(ADAPTERS[p], "check")
    assert "rumble" not in ADAPTERS
    assert hasattr(ADAPTERS["facebook"], "post")


def test_without_keys_each_says_what_to_do():
    for mod, pc in ((youtube, {}), (vimeo, {}), (facebook, {"page_id": "1"}), (instagram, {"user_id": "1"}), (tiktok, {})):
        with pytest.raises(ApiError, match="Settings > Keys|Connect YouTube"):
            mod.check(pc)


def test_mask_keeps_the_last_four_only():
    assert mask("abcdefgh1234").endswith("1234") and "abcd" not in mask("abcdefgh1234")


def test_video_file_stays_inside_the_allowed_folders(home):
    ws = home / "ws"
    _video(ws)
    assert video_file({"path": "clip.mp4"}, [ws]).name == "clip.mp4"
    other = pathlib.Path(tempfile.mkdtemp(dir=_TMP))
    _video(other)
    with pytest.raises(ApiError, match="outside"):
        video_file({"path": str(other / "clip.mp4")}, [ws])
    assert video_file({"path": str(other / "clip.mp4")}, [ws, other]).parent == other.resolve()
    (ws / "notes.txt").write_text("x")
    with pytest.raises(ApiError, match="not a video"):
        video_file({"path": "notes.txt"}, [ws])


# ---------- YouTube ----------

def test_youtube_refreshes_then_uploads_private_and_resumes(monkeypatch, home):
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "cid")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "sec")
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "rt")
    f = _video(home / "ws", 600 * 1024)
    seen = {"puts": []}

    def fake_call(method, url, body=None, token=None, headers=None, timeout=30, form=None, with_headers=False):
        assert form["grant_type"] == "refresh_token"
        return {"access_token": "fresh", "expires_in": 3600}

    def fake_send(method, url, data=None, headers=None, timeout=300):
        if method == "POST":
            seen["privacy"] = json.loads(data)["status"]["privacyStatus"]
            assert headers["Authorization"] == "Bearer fresh"
            return 200, {"location": "https://upload.example/s"}, b""
        seen["puts"].append(headers["Content-Range"])
        if len(seen["puts"]) == 1:
            return 308, {"range": "bytes=0-131071"}, b""
        end = int(headers["Content-Range"].split("-")[1].split("/")[0])
        if end < 600 * 1024 - 1:
            return 308, {"range": f"bytes=0-{end}"}, b""
        return 200, {}, json.dumps({"id": "v1", "status": {"privacyStatus": "private"}}).encode()

    monkeypatch.setattr(youtube, "call", fake_call)
    monkeypatch.setattr(youtube, "send", fake_send)
    r = youtube.upload(f, {"title": "A talk", "description": "d"}, {"api": {"chunk_mb": 0.25}})
    assert r == {"id": "v1", "url": "https://www.youtube.com/watch?v=v1", "privacy": "private"}
    assert seen["privacy"] == "private" and seen["puts"][1].startswith("bytes 131072-")


def _youtube_start_body(monkeypatch, home, meta, pc):
    """The JSON body of the resumable upload's first request, for one upload with the given meta and settings."""
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "cid")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "sec")
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "rt")
    f = _video(home / "ws", 1024)
    seen = {}

    def fake_send(method, url, data=None, headers=None, timeout=300):
        if method == "POST":
            seen["body"] = json.loads(data)
            return 200, {"location": "https://upload.example/s"}, b""
        return 200, {}, json.dumps({"id": "v1", "status": {"privacyStatus": "private"}}).encode()

    monkeypatch.setattr(youtube, "call", lambda *a, **k: {"access_token": "fresh", "expires_in": 3600})
    monkeypatch.setattr(youtube, "send", fake_send)
    youtube.upload(f, {"title": "A talk", **meta}, pc)
    return seen["body"]


def test_youtube_private_unless_asked_and_the_synthetic_flag_only_when_set(monkeypatch, home):
    from platform_api._video import meta as video_meta
    body = _youtube_start_body(monkeypatch, home, {}, {})
    assert body["status"]["privacyStatus"] == "private" and "containsSyntheticMedia" not in body["status"]
    youtube._TOKEN.clear()
    body = _youtube_start_body(monkeypatch, home, {"synthetic": None}, {"api": {"synthetic": True}})
    assert body["status"]["containsSyntheticMedia"] is True
    youtube._TOKEN.clear()
    m = video_meta("Text", {"title": "T", "synthetic": False}, pathlib.Path("clip.mp4"))
    body = _youtube_start_body(monkeypatch, home, m, {"api": {"synthetic": True}})
    assert body["status"]["containsSyntheticMedia"] is False  # the post's own answer wins


def test_youtube_upload_sets_the_video_language_only_when_known(monkeypatch, home):
    body = _youtube_start_body(monkeypatch, home, {}, {"api": {"language": ""}})
    assert "defaultLanguage" not in body["snippet"] and "defaultAudioLanguage" not in body["snippet"]
    youtube._TOKEN.clear()
    body = _youtube_start_body(monkeypatch, home, {}, {"api": {"language": "es"}})
    assert body["snippet"]["defaultLanguage"] == "es" and body["snippet"]["defaultAudioLanguage"] == "es"
    youtube._TOKEN.clear()
    body = _youtube_start_body(monkeypatch, home, {"language": "pt-BR"}, {"api": {"language": "es"}})
    assert body["snippet"]["defaultLanguage"] == "pt-BR"


def test_youtube_expired_sign_in_says_connect_again(monkeypatch):
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "cid")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "sec")
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "rt")

    def fake_call(*a, **k):
        raise ApiError("400 from oauth2.googleapis.com: invalid_grant")

    monkeypatch.setattr(youtube, "call", fake_call)
    with pytest.raises(ApiError, match="sign-in expired"):
        youtube.check({})


def test_connect_youtube_checks_state_uses_pkce_and_keeps_the_token_out_of_the_browser(monkeypatch, home):
    from fastapi.testclient import TestClient
    from agent import activity
    from studio_api import app as A
    monkeypatch.setattr(activity, "desktop", lambda *a, **k: None)
    c = TestClient(A.app)
    assert c.post("/api/connect/youtube/start").status_code == 400  # no OAuth client yet
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "cid")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "sec")
    r = c.post("/api/connect/youtube/start").json()
    q = urllib.parse.parse_qs(urllib.parse.urlparse(r["url"]).query)
    assert "youtube.upload" in q["scope"][0] and q["code_challenge_method"] == ["S256"]
    assert q["scope"][0].split() == youtube.SCOPES.split() and len(youtube.SCOPES.split()) == 3
    assert "https://www.googleapis.com/auth/youtube.force-ssl" in q["scope"][0].split()  # captions and playlists
    assert r["redirect_uri"] == "http://127.0.0.1:8765/api/connect/youtube/callback"
    assert c.get("/api/connect/youtube/callback", params={"state": "made-up", "code": "x"}).status_code == 400
    got = {}

    def fake_exchange(code, pc, redirect, verifier):
        got["verifier"] = verifier
        return {"refresh_token": "secret-refresh", "channel": "My Channel"}

    monkeypatch.setattr(youtube, "exchange", fake_exchange)
    ok = c.get("/api/connect/youtube/callback", params={"state": q["state"][0], "code": "the-code"})
    assert ok.status_code == 200 and "My Channel" in ok.text and "secret-refresh" not in ok.text
    assert youtube.pkce(got["verifier"]) == q["code_challenge"][0]
    assert "YOUTUBE_REFRESH_TOKEN=secret-refresh" in (home / "secrets.env").read_text()
    st = c.get("/api/connect/youtube/status").json()
    assert st["connected"] and st["channel"] == "My Channel" and "secret-refresh" not in str(st)
    c.post("/api/connect/youtube/disconnect")
    assert "YOUTUBE_REFRESH_TOKEN" not in (home / "secrets.env").read_text()


# ---------- Vimeo ----------

def test_vimeo_tus_upload_sends_every_byte(monkeypatch, home):
    monkeypatch.setenv("VIMEO_ACCESS_TOKEN", "tok")
    f = _video(home / "ws", 2500)
    got = bytearray()
    monkeypatch.setattr(vimeo, "call", lambda *a, **k: {"uri": "/videos/77", "link": "https://vimeo.com/77",
                                                         "upload": {"upload_link": "https://tus.example/77"}})

    def fake_send(method, url, data=None, headers=None, timeout=300):
        if method == "PATCH":
            assert int(headers["Upload-Offset"]) == len(got)
            got.extend(data)
        return 204, {"upload-offset": str(len(got))}, b""

    monkeypatch.setattr(vimeo, "send", fake_send)
    r = vimeo.upload(f, {"title": "T"}, {"api": {"chunk_mb": 0.001}})
    assert r["url"] == "https://vimeo.com/77" and r["privacy"] == "anybody" and bytes(got) == f.read_bytes()


def test_vimeo_check_warns_without_the_upload_scope(monkeypatch):
    monkeypatch.setenv("VIMEO_ACCESS_TOKEN", "tok")
    monkeypatch.setattr(vimeo, "call", lambda method, url, *a, **k: {"name": "Me", "scope": "public private"})
    r = vimeo.check({})
    assert r["ok"] and "upload scope" in r["warning"]


# ---------- Facebook and Instagram ----------

def test_facebook_text_post_and_video_in_parts(monkeypatch, home):
    monkeypatch.setenv("FACEBOOK_PAGE_ACCESS_TOKEN", "pt")
    pc = {"page_id": "55", "api": {"graph_version": "v23.0"}}
    phases = []

    def fake_call(method, url, body=None, token=None, headers=None, timeout=30, form=None, with_headers=False):
        if url.endswith("/feed"):
            assert form["message"] == "Hello"
            return {"id": "55_9"}
        phases.append(form["upload_phase"])
        if form["upload_phase"] == "start":
            assert url == "https://graph-video.facebook.com/v23.0/55/videos"
            return {"upload_session_id": "s", "video_id": "v9", "start_offset": "0", "end_offset": "2000"}
        return {"success": True}

    def fake_send(method, url, data=None, headers=None, timeout=300):
        phases.append("transfer")
        assert b'name="video_file_chunk"' in data and headers["Content-Type"].startswith("multipart/form-data")
        nxt = "2000" if phases.count("transfer") == 1 else "3000"
        return 200, {}, json.dumps({"start_offset": nxt, "end_offset": "3000"}).encode()

    monkeypatch.setattr(facebook, "call", fake_call)
    monkeypatch.setattr(facebook, "send", fake_send)
    assert facebook.post("Hello", pc)["url"] == "https://www.facebook.com/55_9"
    r = facebook.upload(_video(home / "ws", 3000), {"title": "T", "description": "D"}, pc)
    assert phases == ["start", "transfer", "transfer", "finish"] and r["url"] == "https://www.facebook.com/55/videos/v9"


def test_instagram_reel_needs_no_public_url(monkeypatch, home):
    monkeypatch.setenv("INSTAGRAM_ACCESS_TOKEN", "t")
    pc = {"user_id": "ig1", "api": {"graph_version": "v23.0"}}
    polls = []

    def fake_call(method, url, body=None, token=None, headers=None, timeout=30, form=None, with_headers=False):
        if url.endswith("/ig1/media"):
            assert form["upload_type"] == "resumable" and form["media_type"] == "REELS"
            return {"id": "c1", "uri": "https://rupload.facebook.com/ig-api-upload/v23.0/c1"}
        if "/c1?" in url:
            polls.append(1)
            return {"status_code": "IN_PROGRESS" if len(polls) < 2 else "FINISHED"}
        if url.endswith("/media_publish"):
            return {"id": "m5"}
        return {"permalink": "https://www.instagram.com/reel/abc/"}

    sent = {}

    def fake_send(method, url, data=None, headers=None, timeout=300):
        sent.update(url=url, size=headers["file_size"], auth=headers["Authorization"])
        return 200, {}, b"{}"

    monkeypatch.setattr(instagram, "call", fake_call)
    monkeypatch.setattr(instagram, "send", fake_send)
    r = instagram.upload(_video(home / "ws", 500), {"title": "T", "description": "cap"}, pc, sleep=lambda s: None)
    assert r["url"] == "https://www.instagram.com/reel/abc/" and sent == {
        "url": "https://rupload.facebook.com/ig-api-upload/v23.0/c1", "size": "500", "auth": "OAuth t"}


# ---------- TikTok ----------

def test_tiktok_chunk_rule():
    mb = 1024 * 1024
    assert tiktok.chunks(3 * mb, 10 * mb) == (3 * mb, 1)
    assert tiktok.chunks(25 * mb, 10 * mb) == (10 * mb, 2)
    assert tiktok.chunks(25 * mb, 1 * mb) == (5 * mb, 5)


def test_tiktok_posts_private_by_default_and_renews_an_expired_token(monkeypatch, home):
    for k, v in (("TIKTOK_ACCESS_TOKEN", "old"), ("TIKTOK_REFRESH_TOKEN", "r"), ("TIKTOK_CLIENT_KEY", "k"), ("TIKTOK_CLIENT_SECRET", "s")):
        monkeypatch.setenv(k, v)
    seen = {}

    def fake_call(method, url, body=None, token=None, headers=None, timeout=30, form=None, with_headers=False):
        if url.endswith("/oauth/token/"):
            return {"access_token": "new", "refresh_token": "r2"}
        if url.endswith("/creator_info/query/"):
            if token == "old":
                raise ApiError("401 from open.tiktokapis.com: access_token_invalid")
            return {"data": {"creator_username": "someone"}}
        if url.endswith("/video/init/"):
            seen["privacy"] = body["post_info"]["privacy_level"]
            return {"data": {"publish_id": "p1", "upload_url": "https://up.example/1"}}
        return {"data": {"status": "PUBLISH_COMPLETE", "publicaly_available_post_id": [42]}}

    monkeypatch.setattr(tiktok, "call", fake_call)
    monkeypatch.setattr(tiktok, "send", lambda method, url, data=None, headers=None, timeout=300: (201, {}, b""))
    r = tiktok.upload(_video(home / "ws", 1200), {"title": "T"}, {"handle": "someone", "api": {"privacy": "SELF_ONLY"}},
                      sleep=lambda s: None)
    assert seen["privacy"] == "SELF_ONLY" and r["url"] == "https://www.tiktok.com/@someone/video/42"
    assert "TIKTOK_ACCESS_TOKEN=new" in (home / "secrets.env").read_text()


# ---------- the runner's upload route ----------

@pytest.fixture
def run_video(monkeypatch, home):
    from agent import activity, runner
    from db import ledger
    from studio_api import app as A
    monkeypatch.setattr(activity, "desktop", lambda *a, **k: None)
    c = copy.deepcopy(A.cfg())
    c["platforms"]["vimeo"].update(method="api", enabled=True)
    monkeypatch.setattr(runner, "settings", lambda: c)
    monkeypatch.setattr(runner, "review", lambda text, cfg, *a, **k: {"ok": True, "_model": "test"})
    monkeypatch.setattr(runner, "worker_tasks", lambda cfg: (_ for _ in ()).throw(AssertionError("browser used")))
    _video(home / "ws")
    Session = runner.session_factory(c)

    def queue(approved=True, video=True):
        with Session() as s:
            t = ledger.Topic(slug=f"t-{uuid.uuid4().hex[:6]}", title="t", status="published")
            s.add(t)
            s.flush()
            extra = {"text": "A video about things.", "general": True}
            if video:
                extra["video"] = {"path": "clip.mp4", "title": "A video"}
            it = ledger.ContentItem(topic_id=t.id, platform="vimeo", kind="video", status="approved", extra=extra)
            s.add(it)
            s.flush()
            e = ledger.ScheduleEntry(content_item_id=it.id, platform="vimeo", scheduled_for=runner.now(), method="live",
                                     status="queued", approved_by="tester" if approved else None,
                                     approved_at=runner.now() if approved else None)
            s.add(e)
            s.commit()
            return str(e.id)

    def state(eid):
        with Session() as s:
            e = s.get(ledger.ScheduleEntry, uuid.UUID(eid))
            run = s.query(ledger.PublishRun).filter_by(schedule_entry_id=e.id).first()
            pubs = s.query(ledger.Publication).filter_by(content_item_id=e.content_item_id).all()
            return e, run, pubs

    return runner, queue, state


def test_runner_checks_the_account_then_uploads_and_records(monkeypatch, run_video):
    runner, queue, state = run_video
    monkeypatch.setattr(vimeo, "check", lambda pc: {"ok": True, "account": "Me"})
    monkeypatch.setattr(vimeo, "upload", lambda path, meta, pc: {"id": "77", "url": "https://vimeo.com/77", "privacy": "anybody"})
    eid = queue()
    runner.start(eid, "manual", background=False)
    e, run, pubs = state(eid)
    assert run.status == "ok" and e.status == "posted" and e.live_url == "https://vimeo.com/77"
    assert [st["name"] for st in run.steps][-3:] == ["Connection check", "Upload through the API", "Record"]
    assert [p.url for p in pubs] == ["https://vimeo.com/77"]


def test_runner_rehearsal_uploads_nothing(monkeypatch, run_video):
    runner, queue, state = run_video
    monkeypatch.setattr(vimeo, "check", lambda pc: {"ok": True, "account": "Me"})
    monkeypatch.setattr(vimeo, "upload", lambda *a, **k: (_ for _ in ()).throw(AssertionError("uploaded in a rehearsal")))
    eid = queue(approved=False)
    runner.start(eid, "rehearsal", background=False)
    e, run, pubs = state(eid)
    assert run.status == "ok" and e.status == "queued" and not pubs


def test_runner_needs_the_video_and_the_keys(run_video):
    runner, queue, state = run_video
    eid = queue(video=False)
    runner.start(eid, "manual", background=False)
    e, run, _ = state(eid)
    assert run.status == "failed" and "only videos" in run.error
    eid = queue()
    runner.start(eid, "manual", background=False)
    e, run, _ = state(eid)
    assert run.status == "failed" and "VIMEO_ACCESS_TOKEN" in run.error


def test_runner_needs_an_approval(run_video):
    runner, queue, _ = run_video
    with pytest.raises(ValueError):
        runner.start(queue(approved=False), "manual", background=False)


def test_wizard_saves_the_page_id_and_accepts_the_new_keys(home):
    from fastapi.testclient import TestClient
    from studio_api import app as A
    c = TestClient(A.app)
    r = c.post("/api/setup/platforms", json={"facebook": {"enabled": True, "method": "api", "account_id": "12345"}})
    assert r.status_code == 200, r.text
    fb = [p for p in c.get("/api/setup/platforms").json()["platforms"] if p["platform"] == "facebook"][0]
    assert fb["account_id"] == "12345" and fb["method"] == "api" and "api" in fb["methods"]
    assert c.post("/api/setup/key", json={"name": "VIMEO_ACCESS_TOKEN", "value": "abc"}).status_code == 200
    assert c.post("/api/setup/key", json={"name": "NOT_A_KEY", "value": "abc"}).status_code == 400
    assert c.post("/api/setup/platforms", json={"rumble": {"enabled": True, "method": "api"}}).status_code == 400


# ---------- lasting Page token from a Graph API Explorer token (2026-12-22) ----------

def _meta_calls(seen, ig_username="mypage", page_id="111"):
    def fake_call(method, url, *a, **k):
        seen.append(url)
        if "/oauth/access_token?" in url:
            assert "fb_exchange_token=short-tok" in url
            return {"access_token": "long-user"}
        if "/me/accounts?" in url:
            assert "access_token=long-user" in url
            page = {"id": page_id, "name": "My Page", "access_token": "page-forever"}
            if ig_username:
                page["instagram_business_account"] = {"id": "178", "username": ig_username}
            return {"data": [{"id": "9", "name": "Other", "access_token": "x"}, page]}
        raise AssertionError(url)
    return fake_call


def _token_client(monkeypatch, home, ig_username, username="mypage"):
    from fastapi.testclient import TestClient
    from agent import activity
    from studio_api import app as A
    monkeypatch.setattr(activity, "desktop", lambda *a, **k: None)
    monkeypatch.setenv("META_APP_ID", "1")
    monkeypatch.setenv("META_APP_SECRET", "app-secret")
    (home / "config.yaml").write_text((home / "config.yaml").read_text()
                                      + f'platforms:\n  facebook: {{page_id: "111"}}\n  instagram: {{username: "{username}"}}\n')
    monkeypatch.setattr(facebook, "call", _meta_calls([], ig_username))
    c = TestClient(A.app)
    from studio_api.security import ensure_token
    c.headers.update({"Authorization": f"Bearer {ensure_token()}"})
    return c


def test_lasting_page_token_needs_app_keys_and_reaches_only_the_set_page(monkeypatch):
    with pytest.raises(ApiError, match="META_APP_ID"):
        facebook.lasting_page_token({"page_id": "111"}, "short-tok")
    monkeypatch.setenv("META_APP_ID", "1")
    monkeypatch.setenv("META_APP_SECRET", "app-secret")
    monkeypatch.setattr(facebook, "call", _meta_calls([], page_id="222"))
    with pytest.raises(ApiError, match="does not reach Page 111"):
        facebook.lasting_page_token({"page_id": "111"}, "short-tok")
    monkeypatch.setattr(facebook, "call", _meta_calls([]))
    got = facebook.lasting_page_token({"page_id": "111"}, " short-tok ")
    assert got["page_token"] == "page-forever" and got["instagram"]["username"] == "mypage"


def test_token_endpoint_saves_the_page_token_and_only_the_named_instagram(monkeypatch, home):
    import cf_config
    c = _token_client(monkeypatch, home, ig_username="mypage")
    r = c.post("/api/connect/facebook/token", json={"token": "short-tok"})
    assert r.status_code == 200, r.text
    assert "page-forever" not in r.text and "saved" in r.json()["instagram"]
    from platform_api._http import secret
    assert secret("FACEBOOK_PAGE_ACCESS_TOKEN") == "page-forever" and secret("INSTAGRAM_ACCESS_TOKEN") == "page-forever"
    assert str(cf_config.load()["platforms"]["instagram"]["user_id"]) == "178"
    c2 = _token_client(monkeypatch, home, ig_username="someone_else")
    r2 = c2.post("/api/connect/facebook/token", json={"token": "short-tok"})
    assert r2.status_code == 200 and "nothing saved" in r2.json()["instagram"]
