"""The work queue through the API: list, one item, claim, refusals as HTTP codes, done, manual items, the summary, and
the token every change needs. `POST /api/queue` (posts sent for approval) is untouched.

Run: python -m pytest core/tests/test_work_queue_api.py
"""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import sys
import tempfile
import urllib.parse

import pytest

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-queue-api-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

from fastapi.testclient import TestClient  # noqa: E402

from db import ledger as L  # noqa: E402
from studio_api import app as A, security  # noqa: E402
import workqueue as Q  # noqa: E402


@pytest.fixture
def api(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    (ws / "crews" / "references").mkdir(parents=True)
    (ws / "crews" / "references" / "note.md").write_text("A source.\n")
    (ws / "crews" / "outline-crews.md").write_text("# Two crews\n")
    base = A.cfg()
    conf = {**base, "workspace": {**base["workspace"], "root": str(ws)}, "database": {**base["database"], "url": f"sqlite:///{tmp_path / 'f.db'}"},
            "storage": {**base["storage"], "backups_dir": str(tmp_path / "backups")},
            "work_queue": {**(base.get("work_queue") or {}), "enabled": True, "cache_seconds": 0}}
    monkeypatch.setattr(A, "cfg", lambda: conf)
    Q.forget()
    with A.db() as s:
        t = L.Topic(slug="crews", title="Two crews", status="draft")
        s.add(t)
        s.flush()
        item = L.ContentItem(topic_id=t.id, platform="x", kind="post", status="draft", title="Two crews", extra={"text": "Two crews"})
        s.add(item)
        s.flush()
        s.add(L.ScheduleEntry(content_item_id=item.id, platform="x", status="queued",
                              scheduled_for=dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2)))
        s.commit()
    return TestClient(A.app)


def _path(item_id: str) -> str:
    return "/api/queue/items/" + urllib.parse.quote(item_id, safe="")


def test_list_claim_and_finish_an_item(api):
    got = api.get("/api/queue/items").json()["items"]
    kinds = {d["kind"]: d for d in got}
    assert "post.overdue" in kinds and "project.no_main" in kinds
    item = kinds["post.overdue"]
    assert api.get(_path(item["id"])).json()["title"] == item["title"]
    assert api.post(_path(item["id"]) + "/claim", json={"agent": "chief:1"}).json()["claimed_by"] == "chief:1"
    r = api.post(_path(item["id"]) + "/claim", json={"agent": "chief:2"})
    assert r.status_code == 409 and "chief:1" in r.json()["detail"]
    assert api.post(_path(item["id"]) + "/done", json={"by": "chief:1", "note": "scheduler restarted"}).json()["state"] == "done"
    left = {d["id"] for d in api.get("/api/queue/items?kind=post.").json()["items"]}
    assert item["id"] not in left


def test_filters_manual_items_and_the_summary(api):
    only = api.get("/api/queue/items?owner=agent_then_you&kind=project.").json()["items"]
    assert only and all(d["owner"] == "agent_then_you" and d["kind"].startswith("project.") for d in only)
    m = api.post("/api/queue/items", json={"title": "Record the intro", "owner": "you", "priority": 1}, headers={"x-farocast-client": "studio"}).json()
    assert m["manual"] and m["detail"]["added_by"] == "studio"
    assert api.post(_path(m["id"]) + "/claim", json={"agent": "chief:1"}).status_code == 403
    assert api.post("/api/queue/items", json={"title": "x", "owner": "robot"}).status_code == 400
    s = api.get("/api/queue/summary").json()
    assert s["by_owner"]["you"] >= 1 and s["by_kind"]["manual"]["open"] == 1 and s["errors"] == []
    assert api.get(_path("nothing:here")).status_code == 404


@pytest.mark.guard
def test_changes_need_the_token(api):
    local = {"host": "127.0.0.1:8765"}
    c = TestClient(A.app, base_url="http://127.0.0.1:8765")
    assert c.get("/api/queue/summary", headers=local).status_code == 200
    r = c.post("/api/queue/items", json={"title": "x"}, headers=local)
    assert r.status_code == 401 and r.json()["code"] == "token"
    ok = c.post("/api/queue/items", json={"title": "x"}, headers={**local, security.TOKEN_HEADER: security.ensure_token()})
    assert ok.status_code == 200


def test_the_cli_lists_claims_and_finishes_through_the_api(api, capsys):
    from chief import cli as F

    class Via:
        def call(self, method, path, body=None):
            r = api.request(method, path, json=body)
            assert r.status_code < 400, r.text
            return r.json()

    F.Api = Via
    assert F.main(["queue", "list", "--kind", "post."]) == 0
    assert "post.overdue:" in capsys.readouterr().out
    assert F.main(["queue", "claim", "post.overdue", "--as", "cli-test"]) == 0
    assert "claimed by cli-test" in capsys.readouterr().out
    assert F.main(["queue", "done", "post.overdue", "scheduler restarted", "--as", "cli-test"]) == 0
    assert F.main(["queue", "summary"]) == 0
    assert "open (" in capsys.readouterr().out


def test_the_queue_is_off_until_turned_on(api, monkeypatch):
    conf = A.cfg()
    monkeypatch.setattr(A, "cfg", lambda: {**conf, "work_queue": {**conf["work_queue"], "enabled": False}})
    r = api.get("/api/queue/items")
    assert r.status_code == 409 and "work_queue.enabled" in r.json()["detail"]
