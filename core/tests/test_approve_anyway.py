"""Approve anyway: an explicit, recorded override of the model review (and, only when asked, of the writer's own
automatic checks). No model, no browser and no network: the review and the worker are replaced.

Run: python -m pytest core/tests/test_approve_anyway.py
"""
from __future__ import annotations

import pathlib
import sys
import tempfile

import pytest

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-override-test-"))
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from fastapi.testclient import TestClient  # noqa: E402

from agent import override, runner  # noqa: E402
from db import ledger  # noqa: E402
from studio_api import app as A  # noqa: E402

LATER = "2099-01-01T09:00:00Z"


@pytest.fixture(autouse=True)
def no_model_no_browser(monkeypatch):
    global client
    monkeypatch.setenv("FAROCAST_HOME", str(_TMP / "home"))
    monkeypatch.setenv("FAROCAST_CONFIG", str(_TMP / "config.yaml"))
    (_TMP / "config.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\nnotifications:\n  desktop: false\n')
    client = TestClient(A.app)
    monkeypatch.setattr(runner, "review", lambda text, cfg, *a, **k: {"ok": False, "issues": ["'teh' looks misspelt"], "_model": "test-model"})
    monkeypatch.setattr(runner, "worker_tasks", lambda cfg: [])
    (pathlib.Path(A.cfg()["workspace"]["root"]).expanduser()).mkdir(parents=True, exist_ok=True)


def _queue(text: str) -> str:
    r = client.post("/api/queue", json={"posts": [{"platform": "x", "text": text}], "general": True, "scheduled_for": LATER})
    assert r.status_code == 200, r.text
    return r.json()["entries"][0]


def _entry(eid: str) -> dict:
    return client.get(f"/api/schedule?id={eid}").json()[0]


def _steps(eid: str) -> dict:
    with A.db() as s:
        import uuid
        run = s.query(ledger.PublishRun).filter_by(schedule_entry_id=uuid.UUID(eid)).order_by(ledger.PublishRun.started_at.desc()).first()
        return {st["name"]: st for st in run.steps}


def test_override_needs_a_part_and_a_reason():
    with pytest.raises(ValueError):
        override.make("t", "Alex", "because", review=False, lint=False)
    with pytest.raises(ValueError):
        override.make("t", "Alex", "  ", review=True)
    o = override.make("text", "Alex", "the model misread a product name", review=True)
    assert override.active({"override": o}, "text") == o
    assert override.active({"override": o}, "text, edited") is None


def test_review_hold_then_approve_anyway():
    eid = _queue("A plain post about teh launch")
    assert client.post(f"/api/schedule/{eid}/approve", json={"by": "Alex (Studio)"}).status_code == 200
    runner.start(eid, "manual", background=False)
    assert _steps(eid)["Model review"]["status"] == "failed"
    assert _entry(eid)["status"] == "failed"

    bad = client.post(f"/api/schedule/{eid}/approve", json={"by": "Alex (Studio)", "override_review": True})
    assert bad.status_code == 400 and "reason" in bad.json()["detail"]

    ok = client.post(f"/api/schedule/{eid}/approve",
                     json={"by": "Alex (Studio)", "override_review": True, "reason": "teh is the product's name"})
    assert ok.status_code == 200
    e = _entry(eid)
    assert e["status"] == "queued" and e["override"]["by"] == "Alex (Studio)" and e["override"]["review"] is True
    assert e["override"]["lint"] is False and "teh" in (e["override"]["found"] or "")
    with A.db() as s:
        ev = s.query(ledger.AuditEvent).filter_by(entity_id=eid, action="approved_anyway").one()
        assert ev.actor == "Alex (Studio)" and ev.note == "teh is the product's name"

    runner.start(eid, "manual", background=False)
    steps = _steps(eid)
    assert steps["Model review"]["status"] == "skipped" and "approved anyway by Alex (Studio)" in steps["Model review"]["detail"]
    assert "Rules check" in steps and steps["Rules check"]["status"] == "ok"


def test_editing_the_text_ends_the_override():
    eid = _queue("Another post")
    client.post(f"/api/schedule/{eid}/approve", json={"by": "Alex", "override_review": True, "reason": "checked by hand"})
    assert _entry(eid)["override"]
    client.put(f"/api/schedule/{eid}", json={"text": "Another post, edited"})
    assert _entry(eid)["override"] is None


def test_own_rule_errors_stay_blocking_unless_overridden_too():
    eid = _queue("x" * 400)  # over the X length limit: an error from the writer's own checks
    client.post(f"/api/schedule/{eid}/approve", json={"by": "Alex", "override_review": True, "reason": "long on purpose"})
    runner.start(eid, "manual", background=False)
    assert _steps(eid)["Rules check"]["status"] == "failed"

    client.post(f"/api/schedule/{eid}/approve",
                json={"by": "Alex", "override_review": True, "override_lint": True, "reason": "long on purpose"})
    runner.start(eid, "manual", background=False)
    steps = _steps(eid)
    assert steps["Rules check"]["status"] == "ok" and "Sent on because it was approved anyway" in steps["Rules check"]["detail"]
    assert steps["Model review"]["status"] == "skipped"


def test_plain_approval_clears_an_old_override():
    eid = _queue("Third post")
    client.post(f"/api/schedule/{eid}/approve", json={"by": "Alex", "override_review": True, "reason": "fine"})
    client.post(f"/api/schedule/{eid}/approve", json={"by": "Alex"})
    assert _entry(eid)["override"] is None
