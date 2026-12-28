"""API first, then the browser: a text post whose API refuses the sign-in or a permission goes through the browser
worker instead (api.browser_fallback). Other API errors, a switched-off fallback, a missing consent and videos never
switch. No network, no browser: the LinkedIn adapter and the worker are stand-ins.

Run: python -m pytest core/tests/test_api_then_browser.py
"""
from __future__ import annotations

import copy
import pathlib
import sys
import tempfile
import uuid

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from platform_api import linkedin  # noqa: E402
from platform_api._http import ApiError, NotConnected  # noqa: E402


@pytest.fixture
def run_text(monkeypatch):
    h = pathlib.Path(tempfile.mkdtemp(prefix="farocast-fallback-test-"))
    monkeypatch.setenv("FAROCAST_HOME", str(h))
    monkeypatch.setenv("FAROCAST_CONFIG", str(h / "config.yaml"))
    (h / "config.yaml").write_text("notifications:\n  desktop: false\n")
    from agent import activity, runner
    from db import ledger
    from studio_api import app as A
    monkeypatch.setattr(activity, "desktop", lambda *a, **k: None)
    c = copy.deepcopy(A.cfg())
    c["platforms"]["linkedin"].update(method="api", enabled=True)
    c["safety"] = {**(c.get("safety") or {}), "dry_run_first": False, "browser_consent": {"linkedin": True}}
    monkeypatch.setattr(runner, "settings", lambda: c)
    monkeypatch.setattr(runner, "review", lambda text, cfg, *a, **k: {"ok": True, "_model": "test"})
    monkeypatch.setattr(runner, "worker_tasks", lambda cfg: ["linkedin.post", "linkedin.dry_run"])
    posted = []

    def worker(cfg, rec, task, args):
        posted.append(task)
        return {"ok": True, "result": {"url": f"https://www.linkedin.com/feed/update/urn:li:share:{uuid.uuid4().hex[:8]}"}}
    monkeypatch.setattr(runner, "_call_worker", worker)
    Session = runner.session_factory(c)

    def queue(video=False):
        with Session() as s:
            t = ledger.Topic(slug=f"t-{uuid.uuid4().hex[:6]}", title="t", status="published")
            s.add(t)
            s.flush()
            extra = {"text": "A plain post about things.", "general": True}
            if video:
                extra["video"] = {"path": "clip.mp4", "title": "A video"}
            it = ledger.ContentItem(topic_id=t.id, platform="linkedin", kind="post", status="approved", extra=extra)
            s.add(it)
            s.flush()
            e = ledger.ScheduleEntry(content_item_id=it.id, platform="linkedin", scheduled_for=runner.now(), method="live",
                                     status="queued", approved_by="tester", approved_at=runner.now())
            s.add(e)
            s.commit()
            return str(e.id)

    def state(eid):
        with Session() as s:
            e = s.get(ledger.ScheduleEntry, uuid.UUID(eid))
            run = s.query(ledger.PublishRun).filter_by(schedule_entry_id=e.id).first()
            return e, run

    return runner, c, queue, state, posted


@pytest.mark.parametrize("refusal", [NotConnected("LinkedIn is not connected yet"), ApiError("HTTP 401: invalid_token", 401),
                                     ApiError("HTTP 403: not permitted", 403)])
def test_an_api_refusal_before_posting_takes_the_browser_route(monkeypatch, run_text, refusal):
    runner, _, queue, state, posted = run_text
    monkeypatch.setattr(linkedin, "post", lambda text, pc: (_ for _ in ()).throw(refusal))
    eid = queue()
    runner.start(eid, "manual", background=False)
    e, run = state(eid)
    assert run.status == "ok" and e.status == "posted" and posted == ["linkedin.post"]
    steps = [(st["name"], st["status"]) for st in run.steps]
    assert ("Post through the API", "skipped") in steps and steps[-2:] == [("Post", "ok"), ("Record", "ok")]


def test_other_errors_a_switched_off_fallback_and_no_consent_never_use_the_browser(monkeypatch, run_text):
    runner, c, queue, state, posted = run_text
    monkeypatch.setattr(linkedin, "post", lambda text, pc: (_ for _ in ()).throw(ApiError("HTTP 500: server error", 500)))
    eid = queue()
    runner.start(eid, "manual", background=False)
    assert state(eid)[1].status == "failed" and posted == []
    monkeypatch.setattr(linkedin, "post", lambda text, pc: (_ for _ in ()).throw(ApiError("HTTP 401: invalid_token", 401)))
    c["api"] = {**(c.get("api") or {}), "browser_fallback": False}
    eid = queue()
    runner.start(eid, "manual", background=False)
    assert state(eid)[1].status == "failed" and posted == []
    c["api"]["browser_fallback"] = True
    c["safety"]["browser_consent"] = {}
    eid = queue()
    runner.start(eid, "manual", background=False)
    e, run = state(eid)
    assert run.status == "failed" and "Browser automation for linkedin is off" in run.error and posted == []
