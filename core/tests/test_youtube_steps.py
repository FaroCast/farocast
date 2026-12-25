"""The steps after a YouTube upload: thumbnail and captions through the API, the plain causes of the two known
refusals, and the run's step that reports each with its route.

No network and no live account: every HTTP call is replaced, and keys live in a throwaway data folder.
Run: python -m pytest core/tests/test_youtube_steps.py
"""
from __future__ import annotations

import copy
import json
import os
import pathlib
import sys
import tempfile
import uuid

import pytest

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-youtube-steps-test-"))
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from agent import youtube_steps  # noqa: E402
from platform_api import youtube  # noqa: E402
from platform_api._http import ApiError  # noqa: E402

SCOPE_403 = "403 from www.googleapis.com: Request had insufficient authentication scopes."
THUMB_403 = ("403 from www.googleapis.com: The authenticated user doesn't have permissions to upload and set custom "
             "video thumbnails.")


@pytest.fixture(autouse=True)
def home(monkeypatch):
    h = pathlib.Path(tempfile.mkdtemp(dir=_TMP))
    monkeypatch.setenv("FAROCAST_HOME", str(h))
    monkeypatch.setenv("FAROCAST_CONFIG", str(h / "config.yaml"))
    (h / "config.yaml").write_text(f'workspace:\n  root: "{h / "ws"}"\nnotifications:\n  desktop: false\n')
    (h / "ws").mkdir()
    for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        monkeypatch.setenv(k, "test-" + k.lower())
    youtube._TOKEN.update(value="fresh", expires=9e12)
    yield h
    youtube._TOKEN.clear()


def _files(ws: pathlib.Path):
    (ws / "clip.mp4").write_bytes(os.urandom(1000))
    (ws / "thumb.png").write_bytes(b"\x89PNG fake")
    (ws / "talk.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n")


def test_thumbnail_and_captions_go_to_their_api_calls(monkeypatch, home):
    _files(home / "ws")
    sent = []

    def fake_send(method, url, data=None, headers=None, timeout=300):
        sent.append((method, url, data, headers))
        return 200, {}, json.dumps({"id": "cap1"}).encode()

    monkeypatch.setattr(youtube, "send", fake_send)
    rows = youtube_steps.finish({"api": {"language": "en"}}, "v1",
                                {"thumbnail": "thumb.png", "captions": "talk.srt", "caption_name": "English"}, [home / "ws"])
    assert [(r["step"], r["route"], r["ok"]) for r in rows] == [("thumbnail", "api", True), ("captions", "api", True)]
    (m1, u1, d1, h1), (m2, u2, d2, h2) = sent
    assert u1.startswith(youtube.THUMBNAILS) and "videoId=v1" in u1 and h1["Content-Type"] == "image/png"
    assert d1 == b"\x89PNG fake" and h1["Authorization"] == "Bearer fresh"
    assert u2.startswith(youtube.CAPTIONS) and "uploadType=multipart" in u2
    assert h2["Content-Type"].startswith("multipart/related; boundary=")
    snippet = json.loads(d2.split(b"\r\n\r\n", 2)[1].split(b"\r\n", 1)[0])
    assert snippet == {"snippet": {"videoId": "v1", "language": "en", "name": "English"}}
    assert b"Hello" in d2


def test_a_refusal_gets_a_plain_cause_and_the_post_is_not_failed(monkeypatch, home):
    _files(home / "ws")

    def fake_send(method, url, data=None, headers=None, timeout=300):
        raise ApiError(THUMB_403 if "thumbnails" in url else SCOPE_403, status=403)

    monkeypatch.setattr(youtube, "send", fake_send)
    rows = youtube_steps.finish({"api": {}}, "v1", {"thumbnail": "thumb.png", "captions": "talk.srt", "language": "en"},
                                [home / "ws"])
    assert [(r["step"], r["route"], r["ok"], r["status"]) for r in rows] == [
        ("thumbnail", "none", False, 403), ("captions", "none", False, 403)]
    assert "Feature eligibility" in rows[0]["detail"] and "force-ssl" in rows[1]["detail"]
    assert youtube.hint("500 from somewhere: boom") == ""
    assert "NOT done" in youtube_steps.summary(rows)


def test_files_follow_the_video_rules_and_captions_need_a_language(home):
    ws = home / "ws"
    _files(ws)
    outside = pathlib.Path(tempfile.mkdtemp(dir=_TMP)) / "thumb.jpg"
    outside.write_bytes(b"x")
    rows = youtube_steps.finish({"api": {}}, "v1", {"thumbnail": str(outside), "captions": "talk.srt"}, [ws])
    by = {r["step"]: r for r in rows}
    assert "outside the workspace" in by["thumbnail"]["detail"] and "language" in by["captions"]["detail"]
    rows = youtube_steps.finish({"api": {"language": "en"}}, "v1", {"thumbnail": "talk.srt", "captions": "gone.srt"}, [ws])
    assert "not a thumbnail file" in rows[0]["detail"] and "does not exist" in rows[1]["detail"]
    assert not youtube_steps.wanted({"path": "clip.mp4"}) and youtube_steps.wanted({"captions": "talk.srt"})


def test_http_status_travels_with_the_error():
    assert ApiError("x", status=403).status == 403 and ApiError("x").status is None


# ---------- in a publish run ----------

@pytest.fixture
def run_youtube(monkeypatch, home):
    from agent import activity, runner
    from db import ledger
    from studio_api import app as A
    monkeypatch.setattr(activity, "desktop", lambda *a, **k: None)
    c = copy.deepcopy(A.cfg())
    c["platforms"]["youtube"].update(method="api", enabled=True)
    c["platforms"]["youtube"]["api"]["language"] = "en"
    monkeypatch.setattr(runner, "settings", lambda: c)
    monkeypatch.setattr(runner, "review", lambda text, cfg, *a, **k: {"ok": True, "_model": "test"})
    _files(home / "ws")
    monkeypatch.setattr(youtube, "check", lambda pc: {"ok": True, "account": "A channel"})
    monkeypatch.setattr(youtube, "upload", lambda path, meta, pc: {"id": "v1", "url": "https://www.youtube.com/watch?v=v1",
                                                                  "privacy": "private"})
    Session = runner.session_factory(c)

    def queue(video):
        with Session() as s:
            t = ledger.Topic(slug=f"t-{uuid.uuid4().hex[:6]}", title="t", status="published")
            s.add(t)
            s.flush()
            it = ledger.ContentItem(topic_id=t.id, platform="youtube", kind="video", status="approved",
                                    extra={"text": "A video about things.", "general": True, "video": video})
            s.add(it)
            s.flush()
            e = ledger.ScheduleEntry(content_item_id=it.id, platform="youtube", scheduled_for=runner.now(), method="live",
                                     status="queued", approved_by="tester", approved_at=runner.now())
            s.add(e)
            s.commit()
            return str(e.id)

    def state(eid):
        with Session() as s:
            e = s.get(ledger.ScheduleEntry, uuid.UUID(eid))
            return e, s.query(ledger.PublishRun).filter_by(schedule_entry_id=e.id).first()

    return runner, queue, state, c


def test_run_reports_each_step_and_a_refusal_does_not_fail_the_post(monkeypatch, run_youtube):
    runner, queue, state, _ = run_youtube
    monkeypatch.setattr(runner, "worker_tasks", lambda cfg: (_ for _ in ()).throw(AssertionError("browser used")))

    def fake_send(method, url, data=None, headers=None, timeout=300):
        if "thumbnails" in url:
            raise ApiError(THUMB_403, status=403)
        return 200, {}, b'{"id": "cap1"}'

    monkeypatch.setattr(youtube, "send", fake_send)
    eid = queue({"path": "clip.mp4", "title": "A video", "thumbnail": "thumb.png", "captions": "talk.srt"})
    runner.start(eid, "manual", background=False)
    e, run = state(eid)
    assert run.status == "ok" and e.status == "posted"
    names = [st["name"] for st in run.steps]
    assert names[-3:] == ["Upload through the API", "Thumbnail and captions", "Record"]
    step = run.steps[-2]
    assert step["status"] == "skipped" and "captions by api" in step["detail"] and "thumbnail NOT done" in step["detail"]


def test_run_without_thumbnail_or_captions_has_no_extra_step(run_youtube):
    runner, queue, state, _ = run_youtube
    eid = queue({"path": "clip.mp4", "title": "A video"})
    runner.start(eid, "manual", background=False)
    _, run = state(eid)
    assert run.status == "ok" and "Thumbnail and captions" not in [st["name"] for st in run.steps]


# ---------- YouTube Studio by browser (experimental, off) ----------

def _refusing_send(method, url, data=None, headers=None, timeout=300):
    raise ApiError(THUMB_403 if "thumbnails" in url else SCOPE_403, status=403)


def test_studio_route_is_off_by_default_and_never_asks_the_worker(monkeypatch, home):
    from studio_api import app as A
    c = copy.deepcopy(A.cfg())
    assert c["experimental"]["youtube_studio"] is False and c["platforms"]["youtube"]["studio_browser"]["channel_id"] == ""
    boom = lambda *a: (_ for _ in ()).throw(AssertionError("worker asked"))  # noqa: E731
    assert youtube_steps.studio_route(c, boom, boom) is None


def test_a_403_goes_to_studio_with_the_channel_and_the_file(monkeypatch, home):
    _files(home / "ws")
    monkeypatch.setattr(youtube, "send", _refusing_send)
    calls = []

    def call(task, args):
        calls.append((task, args))
        return {"ok": True, "result": {"ok": True, "dry_run": False}}

    cfg = {"experimental": {"youtube_studio": True},
           "platforms": {"youtube": {"studio_browser": {"channel_id": "UCaaaaaaaaaaaaaaaaaaaaaa"}}}}
    studio = youtube_steps.studio_route(cfg, call, lambda: list(youtube_steps.TASKS.values()))
    rows = youtube_steps.finish({"api": {"language": "en"}}, "v1", {"thumbnail": "thumb.png", "captions": "talk.srt"},
                                [home / "ws"], studio)
    assert [(r["step"], r["route"], r["ok"]) for r in rows] == [("thumbnail", "browser", True), ("captions", "browser", True)]
    assert [t for t, _ in calls] == ["youtube_studio.thumbnail", "youtube_studio.captions"]
    args = calls[0][1]
    assert args["channel_id"] == "UCaaaaaaaaaaaaaaaaaaaaaa" and args["video_id"] == "v1" and args["live"] is True
    assert args["path"] == str((home / "ws" / "thumb.png").resolve())


def test_studio_is_not_used_for_other_errors_and_says_why_it_could_not_help(monkeypatch, home):
    _files(home / "ws")
    cfg = {"experimental": {"youtube_studio": True}, "platforms": {"youtube": {"studio_browser": {"channel_id": ""}}}}
    never = lambda *a: (_ for _ in ()).throw(AssertionError("worker asked"))  # noqa: E731

    def server_error(method, url, data=None, headers=None, timeout=300):
        raise ApiError("500 from www.googleapis.com: backendError", status=500)

    monkeypatch.setattr(youtube, "send", server_error)
    rows = youtube_steps.finish({"api": {}}, "v1", {"thumbnail": "thumb.png"}, [home / "ws"],
                                youtube_steps.studio_route(cfg, never, never))
    assert rows[0]["route"] == "none" and "backendError" in rows[0]["detail"]
    monkeypatch.setattr(youtube, "send", _refusing_send)
    rows = youtube_steps.finish({"api": {}}, "v1", {"thumbnail": "thumb.png"}, [home / "ws"],
                                youtube_steps.studio_route(cfg, never, never))
    assert rows[0]["route"] == "none" and "channel_id is not set" in rows[0]["detail"]
    cfg["platforms"]["youtube"]["studio_browser"]["channel_id"] = "UCaaaaaaaaaaaaaaaaaaaaaa"
    rows = youtube_steps.finish({"api": {}}, "v1", {"thumbnail": "thumb.png"}, [home / "ws"],
                                youtube_steps.studio_route(cfg, never, lambda: []))
    assert "not running" in rows[0]["detail"]
    failed = lambda t, a: {"ok": True, "result": {"ok": False, "error": "Studio asks for phone verification"}}  # noqa: E731
    rows = youtube_steps.finish({"api": {}}, "v1", {"thumbnail": "thumb.png"}, [home / "ws"],
                                youtube_steps.studio_route(cfg, failed, lambda: ["youtube_studio.thumbnail"]))
    assert rows[0]["ok"] is False and "Feature eligibility" in rows[0]["detail"] and "phone verification" in rows[0]["detail"]


def test_run_sends_a_refused_step_to_the_worker_when_turned_on(monkeypatch, run_youtube):
    runner, queue, state, c = run_youtube
    c["experimental"]["youtube_studio"] = True
    c["platforms"]["youtube"]["studio_browser"] = {"channel_id": "UCaaaaaaaaaaaaaaaaaaaaaa"}
    monkeypatch.setattr(youtube, "send", _refusing_send)
    monkeypatch.setattr(runner, "worker_tasks", lambda cfg: ["youtube_studio.thumbnail", "youtube_studio.captions"])
    seen = []

    def fake_worker(cfg, rec, task, args):
        seen.append(task)
        assert args["_run"]["screenshot"].endswith("youtube-studio-failed.png")
        return {"ok": True, "result": {"ok": True}, "log": []}

    monkeypatch.setattr(runner, "_call_worker", fake_worker)
    eid = queue({"path": "clip.mp4", "title": "A video", "thumbnail": "thumb.png", "captions": "talk.srt"})
    runner.start(eid, "manual", background=False)
    e, run = state(eid)
    assert run.status == "ok" and e.status == "posted" and seen == ["youtube_studio.thumbnail", "youtube_studio.captions"]
    step = run.steps[-2]
    assert step["status"] == "ok" and step["detail"] == "thumbnail by browser; captions by browser"


def test_the_check_command_refuses_while_off(monkeypatch, capsys):
    from agent import runtime
    monkeypatch.setattr(runtime, "settings", lambda: {"experimental": {}, "platforms": {}})
    assert youtube_steps._main(["check", "v1"]) == 2
    assert "experimental.youtube_studio" in capsys.readouterr().err
