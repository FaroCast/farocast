"""Publish runs keep every step change (regression: steps edited in place were never saved)."""
import os
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "..", "core")]

from db import ledger  # noqa: E402

runner = pytest.importorskip("agent.runner")


@pytest.fixture()
def Session():
    eng = create_engine("sqlite://")
    ledger.Base.metadata.create_all(eng, tables=[ledger.ScheduleEntry.__table__, ledger.ContentItem.__table__,
                                                 ledger.Topic.__table__, ledger.PublishRun.__table__])
    return sessionmaker(eng)


def test_steps_are_saved(Session):
    with Session() as s:
        run = ledger.PublishRun(platform="x", trigger="rehearsal", status="running", steps=[])
        s.add(run)
        s.commit()
        rid = run.id
    rec = runner.Recorder(Session, rid)
    rec.begin("Rules check")
    rec.end("ok", "Passes your writing rules.")
    rec.begin("Post")
    rec.log([{"at": "t", "text": "opening the X post box"}])
    rec.end("failed", "stopped", {"screenshot": "/tmp/x.png"})
    rec.finish("failed", "stopped")
    with Session() as s:
        r = s.get(ledger.PublishRun, rid)
        assert [st["status"] for st in r.steps] == ["ok", "failed"]
        assert r.steps[1]["log"][0]["text"] == "opening the X post box"
        assert r.steps[1]["data"]["screenshot"] == "/tmp/x.png"
        assert r.status == "failed" and r.current_step is None and "ms" in r.steps[0]


def test_plain_errors():
    assert "did not open in time" in runner._plain("TimeoutError: page.goto: Timeout 30000ms exceeded.")
    assert "browser worker is not running" in runner._plain("<urlopen error [Errno 111] Connection refused>")
    assert "did not appear in time" in runner._plain("TimeoutError: locator.click: Timeout 30000ms exceeded.")
