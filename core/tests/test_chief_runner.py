"""The chief's runs: plan, steps one at a time, decide again, ask and go on, the approval stop, failures, limits,
stop, the run folder, and a real team job (QA only) as a step. Models are fakes.

Run: python -m pytest core/tests/test_chief_runner.py
"""
from __future__ import annotations

import json
import pathlib
import threading
import time
import uuid

import pytest
from pydantic import Field
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from chief import planner as P, runner as R, store, tools as T
from db.agents import AGENT_TABLES
from db.base import Base
from db.chief import CHIEF_TABLES, ChiefRun
from db.clips import CLIP_TABLES
from db.materials import MATERIAL_TABLES
from db.writer import WRITER_TABLES
from test_chief_planner import Fake

GATE = threading.Event()


class EchoArgs(T._Args):
    text: str = Field(min_length=1)


def _echo(c, a):
    (c.folder / "echo.txt").write_text(a.text)
    return T.ToolResult(ok=True, result={"said": a.text, "files": [str(c.folder / "echo.txt")], "summary": f"echoed {a.text}"})


def _broken(c, a):
    raise OSError("disk gone")


def _wait(c, a):
    GATE.wait(5)
    return T.ToolResult(ok=True, result={"summary": "waited"})


CAT = {"echo": T.Tool("echo", "say it back", "read", EchoArgs, _echo),
       "broken": T.Tool("broken", "always fails", "local", EchoArgs, _broken),
       "wait": T.Tool("wait", "waits for the test", "local", EchoArgs, _wait),
       "publish": T.CATALOGUE["publish"]}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("FAROCAST_HOME", str(tmp_path / "home"))
    e = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    Base.metadata.create_all(e, tables=[t.__table__ for t in (*AGENT_TABLES, *WRITER_TABLES, *CLIP_TABLES, *MATERIAL_TABLES, *CHIEF_TABLES)])
    sf = sessionmaker(e, expire_on_commit=False)
    cfg = {"chief": {"runs_dir": str(tmp_path / "runs"), "max_rounds": 4, "max_steps": 3, "plan_steps": 4}}

    class W:
        def go(self, *answers, text="Say hello", run_id=None, cat=CAT):
            self.fake = Fake(*answers)
            monkeypatch.setattr(P, "_chat", self.fake)
            run_id = run_id or store.create(sf, cfg, text)
            return run_id, R.run(sf, cfg, run_id, tmp_path, cat)

        def run(self, run_id):
            with sf() as s:
                r = s.get(ChiefRun, uuid.UUID(run_id))
                return r, [store.step_view(x) for x in store.steps(s, run_id)], [(m.role, m.kind, m.text) for m in store.messages(s, run_id)]
    w = W()
    w.sf, w.cfg, w.tmp = sf, cfg, tmp_path
    return w


def _plan(*steps):
    return {"plan": [{"tool": t, "args": a, "why": "test"} for t, a in steps]}


def test_plan_steps_then_report_with_the_run_folder(world):
    run_id, status = world.go(_plan(("echo", {"text": "hi"}), ("echo", {"text": "there"})), {"done": "Said hi and there."})
    assert status == "done"
    r, steps, talk = world.run(run_id)
    assert [s["status"] for s in steps] == ["ok", "ok"] and steps[0]["summary"] == "echoed hi" and steps[0]["files"]
    assert r.rounds == 2 and r.report == "Said hi and there." and r.model == "fake:a"
    assert talk[0] == ("you", "request", "Say hello") and talk[-1] == ("chief", "report", "Said hi and there.")
    f = pathlib.Path(r.folder)
    plan = json.loads((f / "plan.json").read_text())
    assert [p["kind"] for p in plan] == ["plan", "done"] and plan[0]["steps"][0]["args"] == {"text": "hi"}
    one = json.loads((f / "steps" / "01.json").read_text())
    assert one["tool"] == "echo" and one["ok"] and one["result"]["said"] == "hi" and one["seconds"] is not None
    assert (f / "files" / "01" / "echo.txt").read_text() == "hi"
    md = (f / "report.md").read_text()
    assert "Said hi and there." in md and "1. echo" in md and "echoed there" in md
    # the second decision saw what the first steps found
    assert "echoed hi" in world.fake.asked[1][2] and "1. echo" in world.fake.asked[1][2]


def test_ask_then_answer_goes_on(world):
    run_id, status = world.go({"ask": "Hello to whom?"})
    assert status == "asking"
    r, _, talk = world.run(run_id)
    assert r.question == "Hello to whom?" and talk[-1] == ("chief", "question", "Hello to whom?")
    with pytest.raises(ValueError):  # a run without an open question takes no answer
        R.answer(world.sf, store.create(world.sf, world.cfg, "x y"), "z")
    R.answer(world.sf, run_id, "To Ana")
    _, status = world.go(_plan(("echo", {"text": "Ana"})), {"done": "Said hello to Ana."}, run_id=run_id)
    assert status == "done"
    assert "The writer answered: To Ana" in world.fake.asked[0][2] and "You asked: Hello to whom?" in world.fake.asked[0][2]


def test_publish_ends_with_needs_you_and_runs_nothing(world):
    run_id, status = world.go(_plan(("echo", {"text": "a"}), ("publish", {"what": "the LinkedIn post"})), text="Publish the LinkedIn post")
    assert status == "needs_you"
    r, steps, _ = world.run(run_id)
    assert steps == [] and "approval in Studio" in r.report and "the LinkedIn post" in r.report
    # asked for posts, it asked to draft them on the platforms; nothing asked to go out, so it reports
    run_id, status = world.go(_plan(("publish", {"what": "the LinkedIn post"})), {"done": "The posts are written."}, text="LinkedIn posts from my article")
    r, _, _ = world.run(run_id)
    assert status == "done" and r.report.startswith("The posts are written.") and "did not ask for that" in world.fake.asked[1][2]


def test_a_failed_step_is_reported_to_the_model_and_later_steps_skipped(world):
    run_id, status = world.go(_plan(("broken", {"text": "a"}), ("echo", {"text": "b"})), {"done": "The disk is gone; nothing was made."})
    assert status == "done"
    _, steps, _ = world.run(run_id)
    assert [s["status"] for s in steps] == ["failed", "skipped"]
    assert steps[0]["error_code"] == "tool_error" and "disk gone" in steps[0]["detail"]
    assert "(tool_error: OSError: disk gone)" in world.fake.asked[1][2]


def test_refused_twice_fails_the_run_with_the_reason(world):
    run_id, status = world.go({"plan": [{"tool": "nope"}]})
    assert status == "failed"
    r, _, talk = world.run(run_id)
    assert "refused twice" in r.error and "there is no tool 'nope'" in r.error
    plan = json.loads((pathlib.Path(r.folder) / "plan.json").read_text())
    assert plan[0]["kind"] == "refused" and len(plan[0]["attempts"]) == 2


def test_no_model_fails_plainly(world):
    run_id, status = world.go(RuntimeError("model call failed for job chief_plan: vllm: server not reachable"))
    r, _, _ = world.run(run_id)
    assert status == "failed" and "server not reachable" in r.error


def test_repeats_are_dropped_and_limits_hold(world):
    run_id, status = world.go(_plan(("echo", {"text": "a"})), _plan(("echo", {"text": "a"})))
    r, steps, _ = world.run(run_id)
    assert status == "done" and len(steps) == 1 and "already run" in r.report
    run_id, status = world.go(*[_plan(("echo", {"text": str(i)})) for i in range(6)])
    r, steps, _ = world.run(run_id)
    assert status == "failed" and len(steps) == 3 and "limit of steps" in r.report


def test_stop_while_a_step_runs(world):
    GATE.clear()
    world.fake = Fake(_plan(("wait", {"text": "a"}), ("echo", {"text": "b"})), {"done": "x"})
    P._chat, old = world.fake, P._chat
    try:
        run_id = store.create(world.sf, world.cfg, "Wait a bit")
        t = R.start(world.sf, world.cfg, world.tmp, run_id, CAT)
        end = time.time() + 5
        while time.time() < end and world.run(run_id)[0].status != "running":
            time.sleep(.02)
        assert R.stop(world.sf, run_id) == "stopping"
        GATE.set()
        t.join(5)
    finally:
        P._chat = old
    r, steps, _ = world.run(run_id)
    assert r.status == "stopped" and [s["status"] for s in steps] == ["ok", "stopped"]
    with pytest.raises(ValueError):
        R.stop(world.sf, run_id)


def test_stop_an_open_question_and_recover(world):
    run_id, _ = world.go({"ask": "Which one?"})
    assert R.stop(world.sf, run_id) == "stopped"
    assert world.run(run_id)[0].status == "stopped"
    other = store.create(world.sf, world.cfg, "never started")
    assert R.recover(world.sf) == 1 and world.run(other)[0].status == "stopped"


def test_a_team_job_as_a_step(world, monkeypatch):
    """team.check runs the real orchestrator (QA only) with a fake QA model, and the step records the job and its files."""
    from team import specialists as S
    from test_team_jobs import Fake as TeamFake
    ws = world.tmp / "ws"
    ws.mkdir()
    world.cfg.update({"workspace": {"root": str(ws)}, "agents": {"attempts": 2, "qa_fix_rounds": 1}})
    monkeypatch.setattr(S, "_measured", lambda *a: "")
    monkeypatch.setattr(S, "_chat", TeamFake(agent_qa={"problems": []}))
    text = "Two crews look after the plain. They talk every morning, before the wind comes up. I like that more than any map."
    run_id, status = world.go(_plan(("team.check", {"source_text": text, "platform": "linkedin"})), {"done": "Checked."}, cat=T.CATALOGUE)
    _, steps, _ = world.run(run_id)
    assert status == "done", steps
    assert steps[0]["status"] == "ok" and "ended 'needs_you'" in steps[0]["summary"] and "QA: check text:" in steps[0]["summary"]
    assert any(f.endswith("text.md") for f in steps[0]["files"])


def test_library_search_matches_whole_words(world):
    """Whole words: "wind" never finds a note about Windows."""
    from db.materials import Material
    with world.sf() as s:
        s.add_all([Material(key="win", kind="document", title="Reinstalling Windows on an old laptop", permission="own", added_on="2026-12-01", added_by="t"),
                   Material(key="farm", kind="document", title="Wind farm crews at dawn", topics=["wind farms"], permission="own", added_on="2026-12-01", added_by="t"),
                   Material(key="mill", kind="document", title="Notes", said="The winds over the plain", permission="own", added_on="2026-12-01", added_by="t")])
        s.commit()
    c = T.Ctx(sf=world.sf, cfg=world.cfg, root=world.tmp, folder=world.tmp / "f")
    got = T.library_search(c, T.LibraryArgs(query="wind"))
    assert sorted(x["key"] for x in got.result["items"]) == ["farm", "mill"] and "whole words" in got.result["summary"]
    assert [x["key"] for x in T.library_search(c, T.LibraryArgs(query="wind farm")).result["items"]] == ["farm"]


def test_web_results_are_ranked_for_the_request():
    """A search for maintenance crews summarised a paper on conflicts between owners first."""
    found = [{"title": "A techno-economic model for conflicts of interest between owners of offshore wind farms", "snippet": "owners and investors"},
             {"title": "Maintenance crew scheduling for offshore wind farms", "snippet": "crews, vessels and weather windows"},
             {"title": "Windows 11 maintenance tips", "snippet": "update your laptop"},
             {"title": "Offshore wind O&M", "snippet": "the maintenance of offshore wind farms needs crews and vessels"}]
    got, dropped = T.rank(found, "offshore wind farm maintenance crews", "Find papers on maintenance crews for offshore wind farms")
    assert [x["title"][:20] for x in got] == ["Maintenance crew sch", "Offshore wind O&M", "A techno-economic mo"][:len(got)] and dropped >= 1
    assert all("Windows" not in x["title"] for x in got) and got[0]["score"] >= got[-1]["score"]
    assert T.rank(found, "of the", "")[1] == 0  # no real words: nothing is judged


def test_references_are_filled_in_by_code(world):
    run_id, status = world.go(_plan(("echo", {"text": "hi"}), ("echo", {"text": "$step1.said"})), {"done": "ok"})
    _, steps, _ = world.run(run_id)
    assert status == "done" and [s["args"]["text"] for s in steps] == ["hi", "hi"] and steps[1]["summary"] == "echoed hi"
    run_id, status = world.go(_plan(("echo", {"text": "hi"}), ("echo", {"text": "$step1.nothing"})), {"done": "the reference was wrong"})
    _, steps, _ = world.run(run_id)
    assert steps[1]["status"] == "failed" and steps[1]["error_code"] == "bad_reference" and "gave no nothing" in steps[1]["detail"]


def _picky(c, a):
    if a.text == "hi":
        raise ValueError("this tool does not take greetings")


def test_a_reference_the_tool_refuses_is_bad_input_not_a_bad_reference(world):
    """A video script named rightly was refused by the text repairer, and the doctor said the
    reference was wrong."""
    cat = CAT | {"picky": T.Tool("picky", "refuses greetings", "local", EchoArgs, _echo, check=_picky)}
    run_id, status = world.go(_plan(("echo", {"text": "hi"}), ("picky", {"text": "$step1.said"})), {"done": "It refused."}, cat=cat)
    r, steps, _ = world.run(run_id)
    assert steps[1]["error_code"] == "bad_input" and "does not take greetings" in steps[1]["detail"]
    assert r.doctor[-1]["code"] == "bad_input" and "Nothing ran" in r.doctor[-1]["say"]


def test_a_team_file_is_handed_on_as_text(world, monkeypatch):
    import cf_config
    job = pathlib.Path(cf_config.cf_home()) / "agents" / "jobs" / "x"
    job.mkdir(parents=True)
    (job / "linkedin.md").write_text("Two crews look after the plain.")
    c = T.Ctx(sf=world.sf, cfg=world.cfg, root=world.tmp, folder=world.tmp / "f")
    r = T._request("check", T.CheckArgs(source_path=str(job / "linkedin.md")), c)
    assert r.source_path is None and r.source_text == "Two crews look after the plain."
    with pytest.raises(ValueError):
        T._request("check", T.CheckArgs(source_path="/etc/passwd"), c)


def _qa_tool(verdict, platform="linkedin"):
    def run(c, a):
        q = [{"task": f"check {platform}", "platform": platform, "verdict": verdict, "serious": ["the number 5000 is not in the source"] if verdict == "stop" else [],
              "other": [], "file": f"/jobs/j/{platform}.md", "qa_file": f"/jobs/j/{platform}-qa.md"}]
        return T.ToolResult(ok=True, result={"job_id": "j" * 8, "qa": q, "texts": [q[0]["file"]], "summary": f"QA: {verdict}"})
    return run


QCAT = CAT | {"posts": T.Tool("posts", "writes posts", "local", EchoArgs, _qa_tool("stop"), label="Write posts"),
              "fixed": T.Tool("fixed", "repairs them", "local", EchoArgs, _qa_tool("clean"), label="Repair a text")}


def test_qa_stop_means_fix_first_not_approval(world):
    run_id, status = world.go(_plan(("posts", {"text": "a"})), {"done": "Wrote the posts."}, cat=QCAT)
    r, steps, talk = world.run(run_id)
    assert status == "fix_first" and r.report.startswith("Fix first.") and "the number 5000 is not in the source" in r.report
    assert "/jobs/j/linkedin-qa.md" in r.report and "Wrote the posts." not in r.report and talk[-1][1] == "report"
    assert "What the steps made" in r.report  # the model's own words may call the text ready, so the code writes this report
    assert steps[0]["job_id"] == "jjjjjjjj" and steps[0]["qa"][0]["verdict"] == "stop"
    run_id, status = world.go(_plan(("posts", {"text": "a"})), _plan(("publish", {"what": "the post"})), cat=QCAT, text="Write and publish a post")
    assert status == "fix_first"
    run_id, status = world.go(_plan(("posts", {"text": "a"})), _plan(("fixed", {"text": "$step1.texts[0]"})), {"done": "Repaired."}, cat=QCAT)
    r, steps, _ = world.run(run_id)
    assert status == "done" and r.report.startswith("Repaired.\n\nWhat the steps made") and steps[1]["args"]["text"] == "/jobs/j/linkedin.md"
    assert "- linkedin.md (step 1, team job jjjjjjjj): /jobs/j/linkedin.md" in r.report  # where the files are, written by code


def test_a_check_without_the_article_cannot_clear_a_stop():
    """A check without the article said "look" on a post whose numbers QA had just found wrong."""
    stop = {"n": 2, "tool": "team.posts", "args": {}, "status": "ok", "qa": [{"task": "check linkedin", "platform": "linkedin", "verdict": "stop", "serious": ["5000"]}]}
    blind = {"n": 3, "tool": "team.check", "args": {"source_path": "/j/l.md"}, "status": "ok", "qa": [{"task": "check text", "platform": "linkedin", "verdict": "look"}]}
    seen = blind | {"n": 4, "args": {"source_path": "/j/l.md", "against_path": "crews/substack/posts/a.md"}}
    assert [q["step"] for q in R.qa_stops([stop, blind])] == [2]
    assert R.qa_stops([stop, blind, seen]) == []
    assert [q["step"] for q in R.qa_stops([stop, seen, blind | {"n": 5, "qa": [{"task": "check text", "platform": "linkedin", "verdict": "stop"}]}])] == [5]
    # the repair said stop on the X thread, a check of that same file said look a minute later
    fixed = {"n": 5, "tool": "team.revise", "args": {"against_path": "a.md"}, "status": "ok",
             "qa": [{"task": "revise text", "platform": "x", "verdict": "stop", "file": "/j/r/revise-text.md"}]}
    again = {"n": 6, "tool": "team.check", "args": {"source_path": "/j/r/revise-text.md", "against_path": "a.md"}, "status": "ok",
             "qa": [{"task": "check text", "platform": "xthread", "verdict": "look", "file": "/j/c/text.md"}]}
    assert [q["step"] for q in R.qa_stops([fixed, again])] == [5]
    assert R.qa_stops([fixed, again | {"args": {"source_path": "/j/mine/x.md", "against_path": "a.md"}}]) == []  # your own corrected text


def test_the_doctor_reads_codes_and_plain_errors():
    from chief import doctor as D
    assert D.advise("tool_error", "youtube token refresh: HTTP 400: invalid_grant (Token has been expired or revoked)", platform="youtube")["code"] == "token_expired"
    a = D.advise("scope_missing", "HTTP 403: insufficient authentication scopes", platform="youtube")
    assert a["next"] == "browser" and "YouTube" in a["say"] and "Settings > Platforms" in a["say"]
    # an image search throttled by Openverse was told YouTube's reset time
    q = D.advise("tool_error", "openverse: SearchError: api.openverse.org answered 429: Request was throttled")
    assert q["code"] == "quota_hit" and q["say"].startswith("Openverse is refusing") and "YouTube" not in q["say"]
    assert D.advise("account_error", "HTTP 429 quota exceeded", platform="youtube")["code"] == "quota_hit"
    assert D.advise("browser_not_connected", "URLError")["next"] == "report"
    assert D.advise("strange_code", "something odd") == {"code": "strange_code", "next": "report", "say": "something odd"}
    got = D.from_route(["skipped server-a:model-a: server not reachable", "ollama:model-b answered in plain text, asked again with a JSON reminder"],
                       "ollama:model-b")
    assert [x["code"] for x in got] == ["model_server_down", "model_plain_text"]
    assert "server-a:model-a did not answer (server not reachable), so ollama:model-b answered instead" in got[0]["say"]


def _down(c, a):
    return T.fail("tool_error", "youtube token refresh: HTTP 401: invalid_grant")


def test_the_doctor_in_the_run_the_prompt_and_the_report(world):
    cat = CAT | {"yt": T.Tool("yt", "reads youtube", "read", EchoArgs, _down)}
    world_fake = [_plan(("yt", {"text": "a"})), {"done": "The YouTube sign-in has expired."}]
    run_id, status = world.go(*world_fake, cat=cat)
    r, steps, _ = world.run(run_id)
    assert status == "done" and r.doctor[0]["code"] == "token_expired" and r.doctor[0]["step"] == 1 and r.doctor[0]["next"] == "browser"
    assert "Doctor: The sign-in for YouTube has expired" in world.fake.asked[1][2] and "Next: browser" in world.fake.asked[1][2]
    md = (pathlib.Path(r.folder) / "report.md").read_text()
    assert "## Doctor" in md and "token_expired (step 1)" in md
    one = json.loads((pathlib.Path(r.folder) / "steps" / "01.json").read_text())
    assert one["doctor"][0]["code"] == "token_expired"


def test_model_fallbacks_are_kept_by_the_doctor(world, monkeypatch):
    run_id = store.create(world.sf, world.cfg, "x y")
    monkeypatch.setattr(P, "_chat", lambda *a: {"done": "ok", "_model": "ollama:big", "_route": ["skipped server-a:small: server not reachable"]})
    assert R.run(world.sf, world.cfg, run_id, world.tmp, CAT) == "done"
    r, _, _ = world.run(run_id)
    assert r.doctor[0]["code"] == "model_server_down" and "ollama:big answered instead" in r.doctor[0]["say"]


def test_account_and_browser_checks_are_read_only(world, monkeypatch):
    from platform_api import youtube
    from platform_api._http import ApiError
    c = T.Ctx(sf=world.sf, cfg={"browser": {"worker_host": "127.0.0.1", "worker_port": 9}}, root=world.tmp, folder=world.tmp / "f")

    def refused(pc):
        raise ApiError("HTTP 403: insufficient authentication scopes")
    monkeypatch.setattr(youtube, "check", refused)
    got = T.accounts_check(c, T.AccountArgs(platform="youtube"))
    assert not got.ok and got.error_code == "scope_missing"
    monkeypatch.setattr(youtube, "check", lambda pc: {"ok": True, "account": "Example Channel", "id": "UC1", "secret": "x"})
    got = T.accounts_check(c, T.AccountArgs(platform="youtube"))
    assert got.ok and "Example Channel" in got.result["summary"] and "secret" not in got.result
    assert T.browser_status(c, T.NoArgs()).error_code == "browser_not_connected"


def test_fix_first_for_video_scripts_points_to_the_producer():
    out = R._fix_first([{"task": "check video", "platform": "youtube", "verdict": "stop", "serious": ["banned: 'empower'"], "step": 1,
                         "file": "/j/a/video/long-script.md", "qa_file": "/j/a/video/qa.md"}])
    assert "the chief cannot repair them" in out and "ask me to repair it" not in out and "QA: /j/a/video/qa.md" in out


def test_every_error_code_a_tool_gives_has_a_doctor_entry():
    """A code without an entry leaves the chief with no next route."""
    import re
    from chief import doctor
    here = pathlib.Path(__file__).resolve().parents[1]
    given = set()
    for f in (here / "chief").glob("*.py"):
        t = f.read_text(encoding="utf-8")
        given |= set(re.findall(r'error_code=(?:None if [^"\n]+ else )?"([a-z_]+)"', t)) | set(re.findall(r'\bfail\("([a-z_]+)"', t))
    assert given and given <= set(doctor.table())


def test_report_paths_that_do_not_exist_are_named(tmp_path):
    from chief.runner import wrong_paths
    real = tmp_path / "revise-text.md"; real.write_text("x")
    assert wrong_paths(f"The text is in {real}.") == ""
    assert "do not exist: /nowhere/job/revise-text.md." in wrong_paths("Final text: /nowhere/job/revise-text.md.")
