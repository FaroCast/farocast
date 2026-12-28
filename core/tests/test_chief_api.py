"""The chief through the API: a request runs in the background, questions are answered, runs are listed and read,
stopped, and changes need the token like every other route. The model is a fake.

Run: python -m pytest core/tests/test_chief_api.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile
import time

import pytest

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-chief-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

from fastapi.testclient import TestClient  # noqa: E402

from chief import planner as P  # noqa: E402
from studio_api import app as A, security  # noqa: E402
from test_chief_planner import Fake  # noqa: E402

ENDS = ("done", "failed", "stopped", "needs_you", "asking")


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("FAROCAST_HOME", str(tmp_path / "home"))
    ws = tmp_path / "ws"
    (ws / "crews" / "substack" / "posts").mkdir(parents=True)
    (ws / "crews" / "substack" / "posts" / "2026-01-01-two-crews.md").write_text("---\ntitle: Two crews\n---\n\nText.\n")
    base = A.cfg()
    conf = {**base, "workspace": {**base["workspace"], "root": str(ws)}, "database": {**base["database"], "url": f"sqlite:///{tmp_path / 'f.db'}"},
            "storage": {**base["storage"], "backups_dir": str(tmp_path / "backups")}, "chief": {**base["chief"], "enabled": True, "runs_dir": str(tmp_path / "runs")},
            "agents": {**base["agents"], "enabled": True}}
    monkeypatch.setattr(A, "cfg", lambda: conf)
    c = TestClient(A.app)

    def wait(run_id, until=ENDS):
        end = time.time() + 10
        while time.time() < end:
            r = c.get(f"/api/chief/runs/{run_id}").json()
            if r["status"] in until:
                return r
            time.sleep(.03)
        raise AssertionError(f"still {r['status']}")
    c.wait = wait

    def fake(*answers):
        f = Fake(*answers)
        monkeypatch.setattr(P, "_chat", f)
        return f
    c.fake = fake
    return c


def test_request_question_answer_report(api):
    api.fake({"ask": "LinkedIn or X?"}, {"plan": [{"tool": "workspace.find", "args": {"query": "two crews"}, "why": "find it"}]},
             {"done": "Found crews/substack/posts/2026-01-01-two-crews.md."})
    got = api.post("/api/chief/messages", json={"text": "Find my article on two crews"})
    assert got.status_code == 200, got.text
    run_id = got.json()["run_id"]
    r = api.wait(run_id)
    assert r["status"] == "asking" and r["question"] == "LinkedIn or X?"
    assert api.post(f"/api/chief/runs/{run_id}/answer", json={"text": "The Substack one"}).status_code == 200
    r = api.wait(run_id, ("done", "failed"))
    assert r["status"] == "done", r
    assert r["steps"][0]["tool"] == "workspace.find" and "2026-01-01-two-crews.md" in r["steps"][0]["summary"]
    assert [m["kind"] for m in r["messages"]] == ["request", "question", "answer", "report"]
    assert "report.md" in r["files"] and "steps/01.json" in r["files"] and "plan.json" in r["files"]
    md = api.get(f"/api/chief/runs/{run_id}/file", params={"name": "report.md"})
    assert md.status_code == 200 and "Found crews" in md.text
    assert api.get(f"/api/chief/runs/{run_id}/file", params={"name": "../../etc/passwd"}).status_code == 404
    assert api.post(f"/api/chief/runs/{run_id}/answer", json={"text": "again"}).status_code == 409
    # an answer may also come through /messages with the run id
    api.fake({"ask": "Sure?"}, {"done": "ok"})
    second = api.post("/api/chief/messages", json={"text": "Something else"}).json()["run_id"]
    api.wait(second)
    assert api.post("/api/chief/messages", json={"text": "Yes", "run_id": second}).status_code == 200
    assert api.wait(second, ("done",))["status"] == "done"


def test_list_failed_and_stop(api):
    api.fake({"plan": [{"tool": "nope"}]})
    bad = api.post("/api/chief/messages", json={"text": "Do a thing"}).json()["run_id"]
    assert api.wait(bad)["status"] == "failed"
    api.fake({"ask": "What thing?"})
    asking = api.post("/api/chief/messages", json={"text": "Do another thing"}).json()["run_id"]
    api.wait(asking)
    assert api.post(f"/api/chief/runs/{asking}/stop").json()["status"] == "stopped"
    assert api.post(f"/api/chief/runs/{asking}/stop").status_code == 409
    all_runs = api.get("/api/chief/runs").json()
    failed = api.get("/api/chief/runs", params={"failed": True}).json()
    assert {r["id"] for r in failed} == {bad, asking} and len(all_runs) >= 2
    assert api.get("/api/chief/runs/not-a-run").status_code == 404
    tools = api.get("/api/chief/tools").json()["tools"]
    assert {t["name"]: t["runs_without_you"] for t in tools}["publish"] is False


def test_publish_request_needs_you(api):
    api.fake({"plan": [{"tool": "publish", "args": {"what": "the post on two crews", "platform": "linkedin"}}]})
    run_id = api.post("/api/chief/messages", json={"text": "Publish the two crews post on LinkedIn"}).json()["run_id"]
    r = api.wait(run_id)
    assert r["status"] == "needs_you" and "approval in Studio" in r["report"] and r["steps"] == []


@pytest.mark.guard
def test_changes_need_the_token(api, monkeypatch):
    monkeypatch.setattr(security, "enabled", lambda: True)
    local = TestClient(A.app, base_url="http://127.0.0.1:8765")
    assert local.post("/api/chief/messages", json={"text": "Do a thing"}).status_code == 401
    assert local.get("/api/chief/runs").status_code == 200


def test_cli_ask_wait_runs_and_run(api, monkeypatch, capsys, tmp_path):
    """The `farocast` CLI against the test app: it sends the token it read from the data folder and never prints it."""
    from chief import cli as F
    secret = "t" * 43
    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "home" / "api-token").write_text(secret + "\n")
    sent = []

    def call(self, method, path, body=None, raw=False):
        sent.append(self._token() if method != "GET" else None)
        got = api.request(method, path, json=body)
        assert got.status_code < 400, got.text
        return got.text if raw else got.json()
    monkeypatch.setattr(F.Api, "call", call)
    real_sleep = time.sleep  # F.time is this same module, so the stand-in must not call the patched name

    def nap(s):
        real_sleep(.05)
    monkeypatch.setattr(F.time, "sleep", nap)
    api.fake({"plan": [{"tool": "workspace.find", "args": {"query": "two crews"}, "why": "find it"}]}, {"done": "Found it."})
    assert F.main(["ask", "Find my article on two crews", "--wait", "--timeout", "10"]) == 0
    out = capsys.readouterr().out
    assert "workspace.find" in out and "Found it." in out and "run folder:" in out
    rid = out.split()[1]
    assert F.main(["run", rid[:8]]) == 0 and "01 [ok] workspace.find" in capsys.readouterr().out
    assert F.main(["runs"]) == 0 and rid[:8] in capsys.readouterr().out
    assert F.main(["tools"]) == 0 and "waits for you" in capsys.readouterr().out
    assert secret in sent and secret not in out


def test_a_message_that_refers_to_the_last_run_follows_on_from_it(api):
    """A follow-on such as "now the X thread too" starts from the run before it, not from nothing."""
    api.fake({"plan": [{"tool": "workspace.find", "args": {"query": "two crews"}}]}, {"done": "Found the article on two crews."})
    first = api.post("/api/chief/messages", json={"text": "Find my article on two crews"}).json()
    assert first["follows"] is None and api.wait(first["run_id"])["status"] == "done"
    fake = api.fake({"done": "Wrote them."})
    second = api.post("/api/chief/messages", json={"text": "Now write video scripts from the same article"}).json()
    assert second["follows"] == first["run_id"]
    r = api.wait(second["run_id"])
    assert r["follows"] == first["run_id"] and r["earlier"][0]["id"] == first["run_id"]
    asked = fake.asked[0][2]
    assert "Earlier in this conversation" in asked and "Found the article on two crews." in asked and "crews/substack/posts/2026-01-01-two-crews.md" in asked
    third = api.post("/api/chief/messages", json={"text": "Find papers on solar panel recycling"}).json()
    assert third["follows"] is None
    api.wait(third["run_id"])
    assert api.post("/api/chief/messages", json={"text": "Also the X thread", "new": True}).json()["follows"] is None
    fourth = api.post("/api/chief/messages", json={"text": "Something else", "follows": first["run_id"]}).json()
    assert fourth["follows"] == first["run_id"]


def test_refers():
    from chief.store import refers
    for t in ("Now the X thread too", "Make it shorter", "Turn the outline into an article", "Write posts from these", "Do the same for X", "Also a LinkedIn post"):
        assert refers(t), t
    for t in ("Find papers on wind farm crews and outline an article", "Write a LinkedIn post from my article on two crews",
              "Research the outline of wind farm maintenance", "Write posts from the Substack article in two-crews"):
        assert not refers(t, ["two-crews"]), t


def test_steps_show_plain_names_their_job_texts_and_files(api):
    """No tool ids in the chat; each step links to its team job and files; texts can go to Approvals by your click."""
    import uuid as U
    from chief import store as St
    from db.agents import TeamJob, TeamStep
    from db.chief import ChiefStep
    sf = A.session_factory(A.cfg())
    run_id = St.create(sf, A.cfg(), "Posts from two crews")
    folder = pathlib.Path(api.get(f"/api/chief/runs/{run_id}").json()["folder"])
    (folder / "files" / "01" / "sources").mkdir(parents=True)
    (folder / "files" / "01" / "sources" / "q1.json").write_text("{}")
    with sf() as s:
        j = TeamJob(recipe="posts", title="Two crews", request={}, status="needs_you")
        s.add(j)
        s.flush()
        d = {"platform": "linkedin", "parts": ["Two crews."]}
        s.add_all([TeamStep(job_id=j.id, n=1, agent_id="linkedin", did="d", task="linkedin", status="ok", output=d),
                   TeamStep(job_id=j.id, n=2, agent_id="qa", did="d", task="check linkedin", status="ok", output={"draft": d, "report": {"verdict": "look"}}),
                   TeamStep(job_id=j.id, n=3, agent_id="qa", did="d", task="check xthread", status="ok",
                            output={"draft": {"platform": "x", "parts": ["a"]}, "report": {"verdict": "stop"}, "sent": {"text": "h"}})])
        s.add(ChiefStep(run_id=U.UUID(run_id), n=1, tool="team.posts", risk="local", args={}, status="ok", job_id=str(j.id),
                        files=[str(folder / "files" / "01" / "sources" / "q1.json"), "/elsewhere/x.md"]))
        s.commit()
        job = str(j.id)
    st = api.get(f"/api/chief/runs/{run_id}").json()["steps"][0]
    assert st["label"] == "Write posts" and st["job_id"] == job and st["links"] == ["files/01/sources/q1.json"]
    assert [(x["task"], x["verdict"], x["sent"], x["can_send"]) for x in st["texts"]] == [("check linkedin", "look", False, True), ("check xthread", "stop", True, True)]
    fake = api.fake({"ask": "Shall I use team.posts or team.check?"})
    asking = api.post("/api/chief/messages", json={"text": "Write something", "new": True}).json()["run_id"]
    assert api.wait(asking)["question"] == "Shall I use 'write posts' or 'check a text'?"
    assert fake.asked


def test_review_finds_what_to_fix_and_again_runs_the_request_once_more(api, monkeypatch, capsys, tmp_path):
    """The loop: ask, review what code finds in the run, fix Farocast, and run it again."""
    from chief import cli as F
    run = {"id": "a" * 36, "status": "needs_you", "request": "x", "question": None,
           "steps": [{"n": 1, "tool": "team.posts", "args": {"source_path": "a.md"}, "status": "failed", "error_code": "tool_error", "detail": "KeyError: 'file'"},
                     {"n": 2, "tool": "workspace.find", "args": {"query": "a"}, "status": "ok"},
                     {"n": 3, "tool": "workspace.find", "args": {"query": "a"}, "status": "ok"},
                     {"n": 4, "tool": "web.search", "args": {"query": "b"}, "status": "failed", "error_code": "made_up", "detail": "?"}],
           "doctor": [{"code": "qa_stop", "say": "QA found serious faults", "next": "team.revise"}]}
    found = F.review(run, [{"kind": "refused", "error": "unknown tool x.y"}, {"kind": "plan", "route": ["server-a: server not reachable"]}], {"tool_error", "qa_stop"})
    kinds = [(x["kind"], x["where"].split(" ")[0]) for x in found]
    assert ("fault", "core/team/") in kinds and ("fault", "core/chief/doctor.yaml") in kinds
    assert any("repeats step 2" in x["what"] for x in found) and any("refused" in x["what"] for x in found)
    assert any(x["kind"] == "you" and x["what"].startswith("QA") for x in found) and any("model route" in x["what"] for x in found)
    assert F.review({"status": "done", "steps": []}) == []

    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "home" / "api-token").write_text("t" * 43 + "\n")

    def call(self, method, path, body=None, raw=False):
        got = api.request(method, path, json=body)
        assert got.status_code < 400, got.text
        return got.text if raw else got.json()
    monkeypatch.setattr(F.Api, "call", call)
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    api.fake({"done": "Nothing to do."})
    first = api.post("/api/chief/messages", json={"text": "Say hello please"}).json()["run_id"]
    api.wait(first)
    assert F.main(["review", first[:8]]) == 0 and "nothing to fix" in capsys.readouterr().out
    api.fake({"done": "Nothing to do again."})
    assert F.main(["again", first[:8], "--wait", "--timeout", "10"]) == 0
    out = capsys.readouterr().out
    assert f"again: {first[:8]}" in out and "Nothing to do again." in out


def test_the_chief_is_off_until_turned_on(api, monkeypatch):
    conf = A.cfg()
    monkeypatch.setattr(A, "cfg", lambda: {**conf, "chief": {**conf["chief"], "enabled": False}})
    r = api.post("/api/chief/messages", json={"text": "Find my article on two crews"})
    assert r.status_code == 409 and "chief.enabled" in r.json()["detail"]
    assert api.get("/api/chief/runs").status_code == 409


def test_tools_of_parts_that_are_off_are_left_out():
    from chief import tools as T
    names = set(T.catalogue({"chief": {"enabled": True}}))
    assert "workspace.find" in names and "publish" in names
    assert not {n for n in names if n.startswith(("team.", "queue.", "library.", "clips.", "video.", "audio.", "brand."))}
    on = set(T.catalogue({"agents": {"enabled": True}, "work_queue": {"enabled": True}, "videokit": {"enabled": True}}))
    assert {"team.posts", "team.revise", "queue.list", "queue.claim", "video.package", "audio.clean", "brand.check"} <= on
