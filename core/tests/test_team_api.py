"""Agents and writer facts through the API: jobs run in the background, your edits, Approvals, projects, consent, and who sees what.

Run: python -m pytest core/tests/test_team_api.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile
import time

import pytest

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-team-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

from fastapi.testclient import TestClient  # noqa: E402

from studio_api import app as A  # noqa: E402
from team import specialists as S  # noqa: E402
from test_team_jobs import Fake  # noqa: E402
from test_team_producer import TEXT, _producer  # noqa: E402

LINK = "https://example.org/a"
GOOD = f"Two crews look after the plain. They talk every morning, before the wind comes up.\n\nI like that more than any map.\n\n{LINK}"


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("FAROCAST_HOME", str(tmp_path / "home"))
    ws = tmp_path / "ws"
    (ws / "crews" / "linkedin" / "posts").mkdir(parents=True)
    (ws / "a.md").write_text(f"---\ntitle: Two crews\nsubstack_url: {LINK}\n---\n\n{TEXT}\n")
    (ws / "log.md").write_text("## 2026-01-02\n\n- He cut the opening. Lesson: start with the scene, not with a summary.\n- Lesson: never mention my surgery in a post again.\n")
    base = A.cfg()
    conf = {**base, "workspace": {**base["workspace"], "root": str(ws)}, "database": {**base["database"], "url": f"sqlite:///{tmp_path / 'f.db'}"},
            "storage": {**base["storage"], "backups_dir": str(tmp_path / "backups")},
            "agents": {**base["agents"], "enabled": True},
            "writer": {**base["writer"], "sources": [{"file": "log.md", "as": "lesson"}, {"file": "gone.md", "as": "theme", "heading": "x"}]}}
    monkeypatch.setattr(A, "cfg", lambda: conf)
    monkeypatch.setattr(S, "_measured", lambda *a: "")
    c = TestClient(A.app)
    c.ws = ws

    def go(fake=None, wait=("needs_you", "failed", "paused", "stopped"), **r):
        monkeypatch.setattr(S, "_chat", fake or Fake(agent_post={"parts": [GOOD]}, agent_qa={"problems": []}))
        got = c.post("/api/agents/jobs", json=r)
        assert got.status_code == 200, got.text
        end = time.time() + 20
        while time.time() < end:
            j = c.get(f"/api/agents/jobs/{got.json()['id']}").json()
            if j["status"] in wait:
                return j
            time.sleep(.03)
        raise AssertionError(f"still {j['status']}")
    c.go = go
    return c


def _post_job(api, **k):
    return api.go(recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]}, **k)


def _planned():
    with A.db() as s:
        return [(e.status, s.get(A.ledger.ContentItem, e.content_item_id).extra["text"]) for e in s.query(A.ledger.ScheduleEntry)]


def test_the_team_shows_names_dids_and_rights(api):
    r = api.get("/api/agents").json()
    by = {a["agent_id"]: a for a in r["agents"]}
    assert r["problems"] == [] and len(by) == 11 and len({a["did"] for a in by.values()}) == 11 and all(a["did"].startswith("did:key:z6Mk") for a in by.values())
    assert by["linkedin"]["parent"] == "orchestrator" and by["orchestrator"]["parent"] == "studio"
    assert [a for a, x in by.items() if any(t["name"] == "queue.add" for t in x["tools"])] == ["orchestrator"]
    assert not any("key" in k.lower() and k != "earlier_keys" for a in by.values() for k in a)


def test_a_job_ends_with_you_and_nothing_is_queued(api):
    j = _post_job(api)
    assert j["status"] == "needs_you" and [x["status"] for x in j["steps_done"]] == ["ok", "ok"] and _planned() == []
    assert api.get("/api/agents/jobs").json()[0]["done"] == 2
    assert "linkedin.md" in j["files"] and GOOD in api.get(f"/api/agents/jobs/{j['id']}/file", params={"name": "linkedin.md"}).text
    assert api.get(f"/api/agents/jobs/{j['id']}/file", params={"name": "../../../f.db"}).status_code == 404
    assert api.get("/api/agents/log/check").json()["ok"] is True
    assert {e["agent"] for e in api.get("/api/agents/log", params={"job": j["id"]}).json()} == {"orchestrator", "linkedin", "qa"}


def test_sending_goes_to_approvals_once(api):
    j = _post_job(api)
    send = lambda **k: api.post(f"/api/agents/jobs/{j['id']}/queue", json={"task": "check linkedin", **k})
    assert send().status_code == 200 and _planned() == [("planned", GOOD)]
    assert send().status_code == 409 and len(_planned()) == 1


def test_your_edit_is_checked_and_is_what_goes_out(api):
    j = _post_job(api)
    edit = lambda t: api.post(f"/api/agents/jobs/{j['id']}/draft", json={"task": "check linkedin", "parts": [t]})
    bad = edit(GOOD.replace("every morning", "for 47 hours a day")).json()
    assert bad["report"]["verdict"] == "stop" and len(bad["changes"]) == 1
    assert api.post(f"/api/agents/jobs/{j['id']}/queue", json={"task": "check linkedin"}).status_code == 409 and _planned() == []
    mine = GOOD.replace("I like that more than any map.", "Maps can wait.")
    r = edit(mine).json()
    assert r["report"]["verdict"] != "stop" and r["draft"]["written_by"] == "you" and r["changes"][0]["after"] == "Maps can wait."
    assert api.post(f"/api/agents/jobs/{j['id']}/queue", json={"task": "check linkedin"}).status_code == 200 and _planned() == [("planned", mine)]
    assert api.get(f"/api/agents/jobs/{j['id']}").json()["steps_done"][1]["output"]["draft"]["parts"] == [GOOD]  # the first version stays


def test_a_text_with_serious_faults_needs_your_reason(api):
    j = api.go(Fake(agent_post={"parts": ["The plain has 99 crews and no fewer than 4711 turbines on it today."]}, agent_qa={"problems": []}),
               recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]})
    send = lambda **k: api.post(f"/api/agents/jobs/{j['id']}/queue", json={"task": "check linkedin", **k})
    assert send().status_code == 409 and send(reason="I counted them").status_code == 200
    assert api.get("/api/agents/log", params={"agent": "orchestrator"}).json()[0]["data"]["reason"] == "I counted them"


def test_saving_into_a_project_never_overwrites(api):
    j = _post_job(api)
    save = lambda t: api.post(f"/api/agents/jobs/{j['id']}/save", json={"task": "check linkedin", "topic": t})
    a, b = save("crews").json()["path"], save("crews").json()["path"]
    assert a != b and GOOD in (api.ws / a).read_text() and (api.ws / a).read_text().startswith("---\ntitle: Two crews")
    assert save("../home").status_code == 400 and save("nowhere").status_code == 400


def test_stop_and_go_on(api):
    import threading
    gate, seen = threading.Event(), threading.Event()

    def slow(system, user):
        seen.set()
        gate.wait(10)
        return {"parts": [GOOD]}
    api.go(Fake(agent_post=slow, agent_qa={"problems": []}), wait=("waiting", "running"), recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]})
    assert seen.wait(10)
    jid = api.get("/api/agents/jobs").json()[0]["id"]
    assert api.post(f"/api/agents/jobs/{jid}/go_on").status_code == 409
    assert api.post(f"/api/agents/jobs/{jid}/stop").status_code == 200
    gate.set()
    wait = lambda want: [time.sleep(.03) for _ in range(300) if api.get(f"/api/agents/jobs/{jid}").json()["status"] != want] and api.get(f"/api/agents/jobs/{jid}").json()["status"]
    assert (wait("stopped") or "stopped") == "stopped"
    assert api.post(f"/api/agents/jobs/{jid}/go_on").status_code == 200 and (wait("needs_you") or "needs_you") == "needs_you"


@pytest.mark.parametrize("r, why", [({"recipe": "posts"}, "choose an article"), ({"recipe": "dance"}, "no such kind"), ({"recipe": "posts", "source_path": "../f.db"}, "content folder")])
def test_a_wrong_request_says_why(api, r, why):
    got = api.post("/api/agents/jobs", json=r)
    assert got.status_code == 400 and why in got.json()["detail"]


def test_a_video_waits_for_consent(api):
    j = api.go(_producer(), recipe="video", source_path="a.md", options={"voice": {"engine": "clone", "person": "Ada Example", "sample": "a.wav"}, "shorts": 2})
    assert j["status"] == "needs_you" and j["steps_done"][-1]["output"]["blocked"] and "video/handoff.json" not in j["files"]
    assert api.post("/api/agents/consents", json={"person": "Ada Example", "use": "voice", "given_by": "Ada Example", "given_on": "2999-01-01", "proof": "a letter"}).status_code == 400
    assert api.post("/api/agents/consents", json={"person": "Ada Example", "use": "voice", "given_by": "Ada Example", "given_on": "2026-01-01", "proof": "a letter"}).status_code == 200
    r = api.post(f"/api/agents/jobs/{j['id']}/video_check").json()
    assert r["blocked"] == [] and r["verdict"] != "stop" and "video/handoff.json" in api.get(f"/api/agents/jobs/{j['id']}").json()["files"]
    cid = api.get("/api/agents/consents").json()[0]["id"]
    assert api.post(f"/api/agents/consents/{cid}/withdraw").status_code == 200
    assert api.post(f"/api/agents/jobs/{j['id']}/video_check").json()["blocked"]


def test_maintenance_reads_drafts_and_changes_nothing(api):
    f = api.ws / "crews" / "linkedin" / "posts" / "x.md"
    f.write_text("---\nstatus: draft\n---\n\nWe went there [CHECK: when] and came back.\n")
    g = api.ws / "crews" / "linkedin" / "posts" / "y.md"
    g.write_text("---\nstatus: published\n---\n\nOld [CHECK: when] text.\n")
    r = api.post("/api/agents/maintenance").json()
    assert r["read"] == 1 and [x["path"] for x in r["found"]] == ["crews/linkedin/posts/x.md"] and "[CHECK: when]" in f.read_text()


def test_facts_are_read_decided_and_shown_only_to_those_who_may(api):
    r = api.post("/api/writer/build").json()
    assert r["held_back"] == 1 and any("gone.md" in x for x in r["missing"])
    assert api.post("/api/writer/build").json()["new"] == 0
    f = api.get("/api/writer/facts", params={"kind": "lesson", "status": "proposed"}).json()["facts"]
    assert len(f) == 1 and f[0]["source"] == "edit log log.md" and f[0]["source_date"] == "2026-01-02"
    told = lambda agent="linkedin", **k: api.post("/api/writer/seen_by", json={"agent": agent, "platform": "linkedin", "text": "start with the scene and the summary", **k}).json()["text"]
    assert "scene" not in told()
    new = api.post(f"/api/writer/facts/{f[0]['id']}", json={"value": "Start with the scene."}).json()
    assert new["status"] == "confirmed" and "Start with the scene." in told()
    api.post("/api/writer/facts", json={"kind": "theme", "value": "Secret theme", "private": True})
    assert "Secret theme" not in told() and "Secret theme" in api.get("/api/writer/export").text
    assert api.post("/api/writer/facts", json={"kind": "private_topic", "value": "health", "note": "the details"}).status_code == 400
    assert api.post("/api/writer/facts", json={"kind": "private_topic", "value": "health"}).status_code == 200 and "health" in told()


def test_a_project_graph_is_read_by_its_readers_in_its_project(api):
    assert api.post("/api/writer/graphs", json={"name": "farm", "title": "The farm", "readers": ["linkedin"]}).status_code == 200
    assert api.post("/api/writer/facts", json={"graph": "farm", "kind": "theme", "value": "wind and crews"}).status_code == 200
    told = lambda agent, project: api.post("/api/writer/seen_by", json={"agent": agent, "platform": "x", "text": "", "project": project}).json()["text"]
    assert "wind and crews" in told("linkedin", "farm") and "wind and crews" not in told("linkedin", None) and "wind and crews" not in told("xthread", "farm")


def test_the_team_is_off_until_turned_on():
    assert A.cfg()["agents"]["enabled"] is False
    for path in ("/api/agents", "/api/writer"):
        r = TestClient(A.app).get(path)
        assert r.status_code == 409 and "agents.enabled" in r.json()["detail"]
