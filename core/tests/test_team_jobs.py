"""Jobs: the steps of a recipe, results handed on, one retry, the pause on serious faults, stop and go on. The model is a fake.

Run: python -m pytest core/tests/test_team_jobs.py
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from db.agents import AGENT_TABLES, TeamJob, TeamLog, TeamStep
from db.base import Base
from db.clips import CLIP_TABLES
from db.materials import MATERIAL_TABLES
from db.writer import WRITER_TABLES
from team import log, orchestrator as O, specialists as S, writer as W
from team.contracts import JobRequest

LINK = "https://example.org/article"
BODY = "The farm has 1,200 turbines and two crews. " * 6
SECTION = ("The farm has 1,200 turbines, and two crews look after them all year [1]. Nobody planned it that way. "
           "The crews learned the routes by walking them, and the maps came later. It works because they talk to each other every morning.")


class Fake:
    """Answers per job name from models.yaml; each value is a dict, a list of dicts used in turn, or a function."""

    def __init__(self, **answers):
        self.answers, self.asked = answers, []

    def __call__(self, job, system, user, cfg, max_tokens):
        self.asked.append((job, system, user))
        a = self.answers[job]
        if isinstance(a, list):
            a = a.pop(0) if len(a) > 1 else a[0]
        if callable(a):
            a = a(system, user)
        if isinstance(a, Exception):
            raise a
        return {**a, "_model": "fake:" + ("b" if job == "agent_qa" else "a")}


def _sections(n=3):
    return [{"heading": f"Part {w} of the farm", "point": "what the crews do there", "sources": [1]} for w in "ABCDEFGH"[:n]]


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("FAROCAST_HOME", str(tmp_path / "home"))
    e = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    Base.metadata.create_all(e, tables=[t.__table__ for t in (*AGENT_TABLES, *WRITER_TABLES, *CLIP_TABLES, *MATERIAL_TABLES)])
    sf = sessionmaker(e, expire_on_commit=False)
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.md").write_text(f"---\ntitle: Two crews\nsubstack_url: {LINK}\n---\n\n{BODY}\n")
    cfg = {"workspace": {"root": str(ws)}, "agents": {"attempts": 2, "qa_fix_rounds": 1, "research_queries": 1}, "writer": {"private_words": {"health": ["my surgery"]}},
           "brainstorm": {"sources": ["openalex"]}}
    from studio_api import brainstorm as B
    monkeypatch.setitem(B.TOOLS, "openalex", lambda q, n, d, tag: [
        {"kind": "paper", "title": "Crews on wind farms", "year": 2021, "authors": ["A. Example"], "venue": "J", "url": "https://doi.org/10.1/x", "snippet": "1,200 turbines, two crews"},
        {"kind": "discussion", "title": "A thread", "year": 2024, "authors": [], "venue": "HN", "url": "https://h.n/1", "snippet": ""}])
    monkeypatch.setattr(S, "_measured", lambda *a: "")

    class World:
        def go(self, fake, job=None, **req):
            monkeypatch.setattr(S, "_chat", fake)
            job = job or O.create(sf, JobRequest(**req), ws, cfg)
            return job, O.run(sf, cfg, job, ws)

        def steps(self, job):
            import uuid
            with sf() as s:
                return {x.task: x for x in s.query(TeamStep).filter_by(job_id=uuid.UUID(job)).order_by(TeamStep.n)}

        def job(self, job):
            import uuid
            with sf() as s:
                return s.get(TeamJob, uuid.UUID(job))
    w = World()
    w.sf, w.ws, w.cfg, w.home = sf, ws, cfg, tmp_path / "home"
    return w


def _whole(**more):
    return Fake(**{"agent_research": [{"queries": ["wind crews"]}, {"findings": [{"text": "Two crews look after 1,200 turbines.", "sources": [1]}, {"text": "People on a forum like it.", "sources": [2]},
                                                                              {"text": "Made up without any source.", "sources": [9]}], "gaps": []}],
                   "agent_outline": {"title": "Two crews are enough", "angle": "Small crews that talk beat large ones.", "sections": _sections()},
                   "agent_article": [{"text": o + SECTION} for o in ("", "On most days it is quiet. ", "Nobody expected this. ")], "agent_qa": {"problems": []},
                   "agent_post": {"parts": [f"Two crews look after 1,200 turbines.\n\n{LINK}"]}, **more})


def test_an_article_goes_from_idea_to_checked_draft(world):
    job, status = world.go(_whole(), recipe="article", topic="crews on wind farms")
    st = world.steps(job)
    assert status == "needs_you" and list(st) == ["research", "outline", "article", "check article"] and {x.status for x in st.values()} == {"ok"}
    assert [f["text"] for f in st["research"].output["findings"]] == ["Two crews look after 1,200 turbines."] and len(st["research"].output["left_out"]) == 2
    text = st["article"].output["parts"][0]
    assert text.count("## Part") == 3 and "## References\n\n1. A. Example (2021). Crews on wind farms. J. https://doi.org/10.1/x" in text
    assert st["check article"].output["report"]["verdict"] == "clean", st["check article"].output["report"]
    assert (world.home / "agents" / "jobs" / job / "article.md").exists()
    assert log.verify(world.sf)["ok"]


def test_posts_are_written_from_the_file_and_never_published(world):
    fake = _whole()
    job, status = world.go(fake, recipe="posts", source_path="a.md", options={"platforms": ["linkedin", "xthread"]})
    st = world.steps(job)
    assert status == "needs_you" and list(st) == ["linkedin", "check linkedin", "xthread", "check xthread"]
    assert st["linkedin"].output["link"] == LINK and "The farm has 1,200" in next(u for j, _, u in fake.asked if j == "agent_post")
    with world.sf() as s:
        assert not [r.action for r in s.query(TeamLog) if "publish" in r.action or "queue" in r.action]


def test_a_wrong_answer_is_sent_back_once_with_the_reason(world):
    fake = _whole(agent_post=[{"wrong": 1}, {"parts": [f"Two crews, 1,200 turbines. {LINK}"]}])
    job, status = world.go(fake, recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]})
    assert status == "needs_you" and world.steps(job)["linkedin"].attempts == 2
    assert "could not be used" in [u for j, _, u in fake.asked if j == "agent_post"][1]


def test_after_two_wrong_answers_the_job_stops_and_can_go_on(world):
    fake = _whole(agent_post={"wrong": 1})
    job, status = world.go(fake, recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]})
    assert status == "failed" and "no usable answer after 2 tries" in world.job(job).error and len(fake.asked) == 2
    _, status = world.go(_whole(), job=job)
    assert status == "needs_you" and world.job(job).error is None


def test_no_model_at_all_says_so(world):
    job, status = world.go(_whole(agent_post=RuntimeError("server not reachable")), recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]})
    assert status == "failed" and "server not reachable" in world.job(job).error


def test_what_qa_finds_goes_back_to_the_writer_of_the_text(world):
    bad, good = f"Nine crews look after 5,000 turbines.\n\n{LINK}", f"Two crews look after 1,200 turbines.\n\n{LINK}"
    fake = _whole(agent_post=[{"parts": [bad]}, {"parts": [good]}])
    job, _ = world.go(fake, recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]})
    out = world.steps(job)["check linkedin"].output
    assert out["draft"]["parts"] == [good] and out["draft"]["written_by"] == "linkedin" and out["report"]["verdict"] == "clean"
    assert any("reworded by the LinkedIn agent" in f["what"] for f in out["report"]["fixes"])
    assert "the number 5000 is not in the source" in [u for j, _, u in fake.asked if j == "agent_post"][1]


def test_a_repair_that_is_worse_is_not_taken(world):
    first = f"Two crews look after 5,000 turbines.\n\n{LINK}"
    fake = _whole(agent_post=[{"parts": [first]}, {"parts": ["Seven crews, 8,000 turbines and 900 boats."]}])
    job, _ = world.go(fake, recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]})
    out = world.steps(job)["check linkedin"].output
    assert out["draft"]["parts"] == [first] and out["report"]["verdict"] == "stop" and "first version stays" in out["report"]["note"]


def test_without_a_model_for_qa_a_text_is_never_called_clean(world):
    job, status = world.go(_whole(agent_qa=RuntimeError("off")), recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]})
    r = world.steps(job)["check linkedin"].output["report"]
    assert status == "needs_you" and r["verdict"] == "look" and not r["checked_by_model"] and "only the rules" in r["note"]


def test_the_same_model_for_writing_and_checking_is_said(world):
    f = _whole(agent_post=[{"parts": [f"Two crews and 7,000 turbines. {LINK}"]}, {"parts": [f"Two crews. {LINK}"]}])

    def same(*a):
        return {**f(*a), "_model": "one"}
    job, _ = world.go(same, recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]})
    assert "same model wrote and checked" in world.steps(job)["check linkedin"].output["report"]["note"]


def test_a_faulty_article_pauses_before_the_posts(world):
    bad = SECTION.replace("1,200", "4,444")
    fake = _whole(agent_article={"text": bad}, agent_post=[{"nothing": 1}])
    job, status = world.go(fake, recipe="article_and_posts", topic="crews on wind farms", options={"platforms": ["linkedin"]})
    assert status == "paused" and "linkedin" not in world.steps(job)
    _, status = world.go(_whole(), job=job)  # you read it and chose to go on
    assert status == "needs_you" and world.steps(job)["linkedin"].status == "ok"


def test_stop_and_restart(world):
    def stop_now(system, user):
        O.stop(job_id[0])
        return {"parts": [f"Two crews. {LINK}"]}
    job_id = [O.create(world.sf, JobRequest(recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]}), world.ws)]
    _, status = world.go(_whole(agent_post=stop_now), job=job_id[0])
    assert status == "stopped" and world.steps(job_id[0])["linkedin"].status == "ok"
    with world.sf() as s:
        import uuid
        s.get(TeamJob, uuid.UUID(job_id[0])).status = "running"
        s.commit()
    assert O.recover(world.sf) == 1 and world.job(job_id[0]).status == "stopped"
    _, status = world.go(_whole(), job=job_id[0])
    assert status == "needs_you"


@pytest.mark.parametrize("req", [dict(recipe="nothing"), dict(recipe="article", topic="x"), dict(recipe="posts"), dict(recipe="posts", source_path="../t.db"),
                                 dict(recipe="posts", source_text="abc", options={"platforms": ["fax"]})])
def test_requests_that_cannot_work_are_refused(world, req):
    with pytest.raises(ValueError):
        O.create(world.sf, JobRequest(**req), world.ws)


def test_agents_get_the_confirmed_profile_and_private_topics(world):
    with world.sf() as s:
        g = W.graph(s)
        W.add(s, g, "writer", "voice_rule", "Write about turbines as if they were ships.", "you", status="confirmed", strength="must")
        W.add(s, g, "writer", "voice_rule", "An idea nobody confirmed.", "you")
        W.add(s, g, "writer", "private_topic", "health", "you", status="confirmed")
        s.commit()
    fake = _whole()
    job, _ = world.go(fake, recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]})
    system = next(sy for j, sy, _ in fake.asked if j == "agent_post")
    assert "as if they were ships" in system and "- health" in system and "nobody confirmed" not in system
    assert len(world.steps(job)["linkedin"].output["profile_facts"]) == 2


def test_maintenance_reads_and_changes_nothing(world):
    f = world.ws / "b.md"
    f.write_text("---\ntitle: B\n---\n\nAfter my surgery I wrote this.  \n")
    before = f.read_bytes()
    out = O.maintain(world.sf, world.cfg, world.ws, [(f, "linkedin"), (world.ws / "a.md", "medium")])
    assert [x["path"] for x in out] == ["b.md"] and out[0]["problems"][0]["kind"] == "private" and f.read_bytes() == before


def test_a_revise_job_lets_the_writer_repair_what_qa_found(world):
    """The chief asks for this when QA said stop on a text."""
    bad, good = f"Nine crews look after 5,000 turbines.\n\n{LINK}", f"Two crews look after 1,200 turbines.\n\n{LINK}"
    fake = _whole(agent_post={"parts": [good]})
    job, status = world.go(fake, recipe="revise", source_text=bad, options={"writer": "linkedin", "against": f"{BODY} {LINK}"})
    out = world.steps(job)["revise text"].output
    assert status == "needs_you" and out["draft"]["parts"] == [good] and out["draft"]["written_by"] == "linkedin" and out["report"]["verdict"] == "clean"
    assert (world.home / "agents" / "jobs" / job / "revise-text.md").read_text().startswith("Two crews")
    assert "the number 5000 is not in the source" in next(u for j, _, u in fake.asked if j == "agent_post")
    with pytest.raises(ValueError, match="who writes"):
        O.plan(JobRequest(recipe="revise", source_text=bad, options={"writer": "qa"}))


def test_an_outline_job_leaves_files_and_research_keeps_to_the_topic(world, monkeypatch):
    """An outline job left only raw search answers, and sources on other subjects (telecom law,
    voice privacy) reached the model."""
    from studio_api import brainstorm as B
    monkeypatch.setattr(B, "TOOLS", {"openalex": lambda *a: [
        {"kind": "paper", "title": "Crews on wind farms", "year": 2021, "authors": ["A. Example"], "venue": "J", "url": "https://doi.org/10.1/x", "snippet": "two crews"},
        {"kind": "paper", "title": "Voice privacy challenge", "year": 2024, "authors": [], "venue": "X", "url": "https://doi.org/10.1/v", "snippet": "speaker anonymisation"}]})
    cited = _sections()
    cited[0]["point"] = "what the crews do there [1]."
    job, status = world.go(_whole(agent_outline={"title": "Two crews are enough", "angle": "Small crews that talk beat large ones.", "sections": cited}),
                           recipe="outline", topic="crews on wind farms")
    st = world.steps(job)
    assert status == "needs_you" and [s["title"] for s in st["research"].output["sources"]] == ["Crews on wind farms"]
    assert any("off the topic" in g for g in st["research"].output["gaps"])
    folder = world.home / "agents" / "jobs" / job
    assert (folder / "outline.md").read_text().startswith("# Two crews are enough\n\nAngle: Small crews")
    assert "[1]. [1]" not in (folder / "outline.md").read_text()
    assert "1. Crews on wind farms (2021, paper) https://doi.org/10.1/x" in (folder / "research.md").read_text()


def test_a_file_named_as_topic_reads_as_its_heading(tmp_path):
    from team.orchestrator import _title
    (tmp_path / "2026-12-05-why-machines.md").write_text("---\nx: 1\n---\n# Why I Want Machines\n\nText", encoding="utf-8")
    assert _title(str(tmp_path / "2026-12-05-why-machines.md"), None) == "Why I Want Machines"
    assert _title("2026-12-05-why-machines.md", tmp_path) == "Why I Want Machines"
    assert _title("/gone/2026-12-12-a-publishing-desk.md", None) == "A publishing desk"
    assert _title("Goodhart's law in AI benchmarks", None) == "Goodhart's law in AI benchmarks"


def test_front_matter_title_comes_first(tmp_path):
    from team.orchestrator import _title
    (tmp_path / "a.md").write_text('---\ntitle: "Why I Want Meaning"\ndate: 2026-12-05\n---\nNo heading here', encoding="utf-8")
    assert _title(str(tmp_path / "a.md"), None) == "Why I Want Meaning"


def test_a_draft_of_another_job_carries_that_jobs_title(world):
    first = O.create(world.sf, JobRequest(recipe="posts", source_path="a.md", options={"platforms": ["linkedin"]}), world.ws)
    draft = f"/home/x/.local/share/farocast/agents/jobs/{first}/linkedin.md"
    second = O.create(world.sf, JobRequest(recipe="posts", source_path="a.md", topic=draft, options={"platforms": ["linkedin"]}), world.ws)
    assert world.job(second).title == f"{world.job(first).title}, linkedin"
    third = O.create(world.sf, JobRequest(recipe="posts", source_text="Two crews went out.", options={"platforms": ["linkedin"], "made_from": draft}), world.ws)
    assert world.job(third).title == f"{world.job(first).title}, linkedin"


def test_a_placeholder_is_no_link():
    from team.orchestrator import _real_link
    assert _real_link("[SUBSTACK LINK]", "https://x.substack.com/p/a") == "https://x.substack.com/p/a"
    assert _real_link(None, "[MEDIUM LINK]") is None
