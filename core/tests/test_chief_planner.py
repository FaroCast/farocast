"""The chief's planner: the three answer forms, the code checks (unknown tool, bad arguments, risk), one retry with the
reason fed back, then a clear stop. The model is a fake.

Run: python -m pytest core/tests/test_chief_planner.py
"""
from __future__ import annotations

import pathlib

import pytest

from chief import planner as P, tools as T


class Fake:
    """Gives the answers in turn and keeps what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def __call__(self, job, system, user, cfg, max_tokens):
        self.asked.append((job, system, user))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return {**a, "_model": "fake:a"}


@pytest.fixture
def ctx(tmp_path):
    ws = tmp_path / "ws"
    (ws / "crews" / "substack" / "posts").mkdir(parents=True)
    (ws / "crews" / "substack" / "posts" / "2026-01-01-two-crews.md").write_text("---\ntitle: Two crews\n---\n\nThe crews talk every morning.\n")
    return T.Ctx(sf=None, cfg={"chief": {"plan_steps": 2}}, root=ws, folder=tmp_path / "f")


def go(monkeypatch, ctx, *answers, request="Find sources on wind farm crews"):
    fake = Fake(*answers)
    monkeypatch.setattr(P, "_chat", fake)
    d, attempts = P.decide(request, [], [], ctx)
    return d, attempts, fake


def test_ask_done_and_plan(monkeypatch, ctx):
    d, _, fake = go(monkeypatch, ctx, {"ask": "Which platform?"})
    assert (d.kind, d.text) == ("ask", "Which platform?")
    assert fake.asked[0][0] == "chief_plan" and "web.search" in fake.asked[0][1]
    d, _, _ = go(monkeypatch, ctx, {"done": "Nothing more to do."})
    assert d.kind == "done"
    d, _, _ = go(monkeypatch, ctx, {"plan": [{"tool": "web.search", "args": {"query": "wind farm crews"}, "why": "find papers"}]})
    assert d.kind == "plan" and d.steps[0].tool.name == "web.search" and d.steps[0].args.n == 5


def test_unknown_tool_is_sent_back_once_with_the_reason(monkeypatch, ctx):
    d, attempts, fake = go(monkeypatch, ctx, {"plan": [{"tool": "google", "args": {}}]},
                           {"plan": [{"tool": "library.search", "args": {"query": "crews"}}]})
    assert d.kind == "plan" and len(attempts) == 2 and not attempts[0]["accepted"]
    assert "there is no tool 'google'" in fake.asked[1][2] and "library.search" in fake.asked[1][2]


def test_two_refusals_stop_with_a_clear_error(monkeypatch, ctx):
    with pytest.raises(P.PlanError) as e:
        go(monkeypatch, ctx, {"plan": [{"tool": "web.search", "args": {"q": "x"}}]})
    assert "refused twice" in str(e.value) and "has no argument 'q'" in str(e.value) and len(e.value.attempts) == 2


def test_bad_and_missing_arguments(monkeypatch, ctx):
    with pytest.raises(P.PlanError, match="'query' is missing"):
        P.check({"plan": [{"tool": "web.search", "args": {}}]}, ctx)
    with pytest.raises(P.PlanError, match="sources"):
        P.check({"plan": [{"tool": "web.search", "args": {"query": "x y", "sources": ["google"]}}]}, ctx)
    with pytest.raises(P.PlanError, match="exactly one"):
        P.check({"ask": "a?", "done": "b"}, ctx)
    with pytest.raises(P.PlanError, match="exactly one"):
        P.check({"thoughts": "hm"}, ctx)


def test_team_arguments_are_checked_by_the_team_itself(ctx):
    with pytest.raises(P.PlanError, match="choose an article or paste a text"):
        P.check({"plan": [{"tool": "team.posts", "args": {}}]}, ctx)
    with pytest.raises(P.PlanError, match="inside the content folder"):
        P.check({"plan": [{"tool": "team.posts", "args": {"source_path": "../etc/passwd"}}]}, ctx)
    d = P.check({"plan": [{"tool": "team.posts", "args": {"source_path": "crews/substack/posts/2026-01-01-two-crews.md", "platforms": ["linkedin"]}}]}, ctx)
    assert d.kind == "plan"


def test_publishing_stops_for_the_writer(ctx):
    d = P.check({"plan": [{"tool": "web.search", "args": {"query": "crews"}}, {"tool": "publish", "args": {"what": "the LinkedIn post"}}]}, ctx)
    assert d.kind == "gate" and d.gated == ["publish"]
    d = P.check({"plan": [{"tool": "platform.draft", "args": {"oops": 1}}]}, ctx)  # bad arguments still stop it, they do not retry
    assert d.kind == "gate"


def test_settings_cannot_let_a_public_tool_run(ctx):
    ctx.cfg["chief"]["allowed_risks"] = ["read", "local", "draft", "public"]
    assert not T.allowed(T.CATALOGUE["publish"], ctx.cfg)
    ctx.cfg["chief"]["allowed_risks"] = ["read"]
    assert P.check({"plan": [{"tool": "team.outline", "args": {"topic": "wind farm crews"}}]}, ctx).kind == "gate"


def test_long_plans_are_cut_to_the_setting(ctx):
    d = P.check({"plan": [{"tool": "web.search", "args": {"query": f"q {i}"}} for i in range(5)]}, ctx)
    assert len(d.steps) == 2 and "only the first 2" in d.note


def test_prompt_carries_answers_and_step_results(ctx):
    _, user = P.prompt("Write posts", [{"kind": "question", "text": "Which article?"}, {"kind": "answer", "text": "Two crews"}],
                       [{"n": 1, "tool": "workspace.find", "args": {"query": "crews"}, "status": "failed", "error_code": "no_workspace", "detail": "none", "summary": ""}], ctx.cfg)
    assert "You asked: Which article?" in user and "The writer answered: Two crews" in user and "(no_workspace: none)" in user


def test_workspace_find(ctx):
    got = T.workspace_find(ctx, T.FindArgs(query="two crews"))
    assert got.ok and got.result["paths"] == ["crews/substack/posts/2026-01-01-two-crews.md"]
    # a path that starts with the workspace folder, naming a file rather than a topic: found, and its topic's main article given
    by_path = T.workspace_find(ctx, T.FindArgs(query=f"{ctx.root.name}/crews/substack/posts/2026-01-01-two-crews"))
    assert by_path.result["paths"] == ["crews/substack/posts/2026-01-01-two-crews.md"] and by_path.result["main_article"]
    assert not T.workspace_find(T.Ctx(sf=None, cfg={}, root=pathlib.Path("/nonexistent"), folder=ctx.folder), T.FindArgs(query="x y")).ok


def test_library_kinds_are_the_real_ones(ctx):
    """The model asked for kind "paper", found nothing and reported that the library was empty."""
    with pytest.raises(P.PlanError, match="kind"):
        P.check({"plan": [{"tool": "library.search", "args": {"query": "wind farm", "kind": "paper"}}]}, ctx)
    assert P.check({"plan": [{"tool": "library.search", "args": {"query": "wind farm", "kind": "web_source"}}]}, ctx).kind == "plan"
    assert "web_source" in T.signature(T.CATALOGUE["library.search"])


def test_a_step_that_waits_on_an_earlier_result_is_left_for_the_next_decision(ctx):
    """The model planned workspace.find, then team.posts with source_path "<path from previous step>"."""
    d = P.check({"plan": [{"tool": "workspace.find", "args": {"query": "two crews"}},
                          {"tool": "team.posts", "args": {"source_path": "<path from previous step>", "platforms": ["linkedin"]}}]}, ctx)
    assert d.kind == "plan" and [s.tool.name for s in d.steps] == ["workspace.find"] and "next decision" in d.note
    with pytest.raises(P.PlanError):  # alone, it is still refused
        P.check({"plan": [{"tool": "team.posts", "args": {"source_path": "<path>"}}]}, ctx)


class _Said:
    def __init__(self, text):
        self.text = text


class _Model:
    """A provider that says the given texts in turn and counts what it was asked."""

    def __init__(self, *texts):
        self.texts, self.asked = list(texts), []
        self.options = {}

    def chat(self, messages, **kw):
        self.asked.append(messages[-1]["content"])
        t = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        if isinstance(t, Exception):
            raise t
        return _Said(t)


def _chain(monkeypatch, *models):
    from agent import runtime as RT

    def each(job, cfg, skipped):
        skipped.append("server-a:model-a: server not reachable")
        for i, m in enumerate(models):
            yield m, f"model{i + 1}"
    monkeypatch.setattr(RT, "_each_model", each)


def test_plain_text_is_asked_again_on_the_same_model_before_the_next(monkeypatch):
    """A model answered in prose; it is asked once more for JSON before the next model is tried."""
    first = _Model("I would search the web first and then outline it.", '{"done": "Nothing to do."}')
    backup = _Model('{"done": "from the backup"}')
    _chain(monkeypatch, first, backup)
    got = P._chat("chief_plan", "sys", "Request: x", {}, 100)
    assert got["done"] == "Nothing to do." and got["_model"] == "model1" and backup.asked == []
    assert "JSON reminder" in " ".join(got["_route"]) and "plain text" in first.asked[1] and "skipped server-a" in got["_route"][0]


def test_twice_plain_text_goes_on_to_the_next_model(monkeypatch):
    first = _Model("Plain words only.")
    backup = _Model('{"ask": "Which one?"}')
    _chain(monkeypatch, first, backup)
    got = P._chat("chief_plan", "sys", "u", {}, 100)
    assert got["_model"] == "model2" and len(first.asked) == 2 and got["ask"] == "Which one?"


def test_a_plain_text_question_is_taken_as_an_ask(monkeypatch):
    _chain(monkeypatch, _Model("Do you want the LinkedIn post or the X thread first?"))
    got = P._chat("chief_plan", "sys", "u", {}, 100)
    assert got["ask"].startswith("Do you want") and "taken as a question" in got["_route"][-1]


def test_no_model_at_all_raises_with_the_route(monkeypatch):
    _chain(monkeypatch, _Model(RuntimeError("connection refused")))
    with pytest.raises(RuntimeError) as e:
        P._chat("chief_plan", "sys", "u", {}, 100)
    assert "connection refused" in str(e.value) and any("failed" in x for x in e.value.route)


def test_decide_keeps_the_route(monkeypatch, ctx):
    _chain(monkeypatch, _Model("prose", '{"plan": [{"tool": "web.search", "args": {"query": "wind farm crews"}}]}'))
    d, _ = P.decide("Find sources", [], [], ctx)
    assert d.kind == "plan" and d.model == "model1" and any("reminder" in x for x in d.route)


def test_questions_are_capped_per_run(monkeypatch, ctx):
    talk = [{"kind": "question", "text": "Which platform?"}, {"kind": "answer", "text": "LinkedIn"},
            {"kind": "question", "text": "How long?"}, {"kind": "answer", "text": "Short"}]
    with pytest.raises(P.PlanError) as e:
        P.check({"ask": "Which tone?"}, ctx, asked=2)
    assert e.value.kind == "cap"
    monkeypatch.setattr(P, "_chat", Fake({"ask": "Which tone?"}))
    d, attempts = P.decide("Write a post", talk, [], ctx)
    assert d.kind == "done" and "Which tone?" in d.text and "after 2 questions" in d.text and len(attempts) == 2
    monkeypatch.setattr(P, "_chat", Fake({"ask": "Which tone?"}, {"plan": [{"tool": "workspace.find", "args": {"query": "two crews"}}]}))
    d, _ = P.decide("Write a post", talk, [], ctx)
    assert d.kind == "plan"
    ctx.cfg["chief"]["max_questions"] = 3
    assert P.check({"ask": "Which tone?"}, ctx, asked=2).kind == "ask"


def test_never_ask_for_what_a_tool_can_find(monkeypatch, ctx):
    """The chief asked which article to use when workspace.find would have found it."""
    with pytest.raises(P.PlanError, match="workspace.find") as e:
        P.check({"ask": "Which article should I use for the posts?"}, ctx)
    assert e.value.kind == "findable"
    found = [{"n": 1, "tool": "workspace.find", "args": {}, "status": "ok", "summary": "2 files"}]
    assert P.check({"ask": "Which article should I use for the posts?"}, ctx, done=found).kind == "ask"
    assert P.check({"ask": "Do you want a serious or a light tone?"}, ctx).kind == "ask"
    monkeypatch.setattr(P, "_chat", Fake({"ask": "Which file is it?"}))  # asked twice: let through, the heuristic may be wrong
    d, _ = P.decide("Posts from my article", [], [], ctx)
    assert d.kind == "ask"
    system, _ = P.prompt("x", [], [], ctx.cfg)
    assert "Never ask for what a tool can find" in system and "at most 2 questions" in system


def _topic(ws, name, files):
    for rel in files:
        f = ws / name / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("---\ntitle: t\n---\n\nText.\n")


def test_a_project_names_its_main_article(ctx):
    """Workspace.find listed five files of the project and the chief asked which one."""
    ws = ctx.root
    _topic(ws, "two-crews-at-sea", ["substack/posts/2026-12-05-why-crews.md", "medium/posts/2026-12-05-two-crews.md",
                                    "linkedin/posts/2026-12-05-explainer.md", "outline-x.md"])
    _topic(ws, "old-topic", ["medium/posts/2025-Aug-23-old.md", "medium/posts/2025-Aug-01-older.md"])
    _topic(ws, "only-substack", ["substack/posts/2026-12-20-only.md"])
    got = T.workspace_find(ctx, T.FindArgs(query="Two crews at sea"))
    assert got.result["main_article"] == "two-crews-at-sea/medium/posts/2026-12-05-two-crews.md"   # medium comes first by default
    assert got.result["paths"][0] == got.result["main_article"] and "main article (Medium)" in got.result["summary"]
    got = T.workspace_find(ctx, T.FindArgs(query="the Medium article in two-crews-at-sea"))
    assert got.result["main_article"].endswith("two-crews.md") and got.result["projects"][0]["name"] == "two-crews-at-sea"
    assert T.workspace_find(ctx, T.FindArgs(query="old topic")).result["main_article"] == "old-topic/medium/posts/2025-Aug-23-old.md"
    assert T.workspace_find(ctx, T.FindArgs(query="only substack")).result["main_article"].endswith("2026-12-20-only.md")
    assert T.file_date("2025-Aug-23-x.md").isoformat() == "2025-08-23" and T.file_date("notes.md") is None
    ctx.cfg["layout"] = {"archive_platforms": ["substack", "medium"]}
    assert T.main_article(ws, "two-crews-at-sea", ctx.cfg)["platform"] == "substack"
    system, _ = P.prompt("x", [], [], ctx.cfg)
    assert "main_article" in system and "the first of substack, medium" in system


def test_a_step_may_name_what_an_earlier_step_gives(ctx):
    """The planner needed a second call only to copy the path workspace.find had found."""
    d = P.check({"plan": [{"tool": "workspace.find", "args": {"query": "two crews"}},
                          {"tool": "team.posts", "args": {"source_path": "$step1.main_article", "platforms": ["linkedin", "xthread"]}}]}, ctx)
    assert d.kind == "plan" and [s.tool.name for s in d.steps] == ["workspace.find", "team.posts"] and not d.note
    with pytest.raises(P.PlanError, match="only steps before this one"):
        P.check({"plan": [{"tool": "team.posts", "args": {"source_path": "$step1.main_article"}}]}, ctx)
    ran = [{"n": 1, "tool": "workspace.find", "args": {}, "status": "failed"}]
    with pytest.raises(P.PlanError, match="did not succeed"):
        P.check({"plan": [{"tool": "team.posts", "args": {"source_path": "$step1.main_article"}}]}, ctx, done=ran)
    _, user = P.prompt("x", [], ran, ctx.cfg)
    assert "numbered from 2 on" in user
    system, _ = P.prompt("x", [], [], ctx.cfg)
    assert "$step1.main_article" in system and "gives main_article, paths" in system


def test_resolve_references():
    res = {1: {"paths": ["a.md", "b.md"], "main_article": "a.md", "summary": "x"}}
    assert T.resolve({"source_path": "$step1.paths[1]", "platforms": ["linkedin"]}, res) == {"source_path": "b.md", "platforms": ["linkedin"]}
    assert T.resolve({"source_path": "$step1.paths"}, res)["source_path"] == "a.md"
    with pytest.raises(ValueError, match="gave no files"):
        T.resolve({"source_path": "$step1.files[0]"}, res)
    with pytest.raises(ValueError, match="step 2 has no result"):
        T.resolve({"source_path": "$step2.paths[0]"}, res)
    assert T.refs_in({"q": "plain $step1 words"}) == []
    # the planner named a whole project record for the project argument
    res[1]["projects"] = [{"name": "two-crews", "main_article": "two-crews/substack/posts/a.md", "from": "substack"}]
    assert T.resolve({"project": "$step1.projects[0]", "source_path": "$step1.projects[0]"}, res) == {"project": "two-crews", "source_path": "two-crews/substack/posts/a.md"}
    assert T.resolve({"link": "$step1.projects[0].from"}, res)["link"] == "substack"
    with pytest.raises(ValueError, match="without a field"):
        T.resolve({"source_path": "$step1.paths[0].name"}, res)


def test_tool_names_become_plain_labels():
    assert T.plain("I ran team.posts and workspace.find, then team.check.") == "I ran 'write posts' and 'find files', then 'check a text'."
    assert T.plain("Nothing was published; publish stays yours.") == "Nothing was published; publish stays yours."
    assert all(t["label"] and "." not in t["label"] for t in T.listing({}))


def test_report_gets_the_values_of_step_references(tmp_path):
    """The report said "The outline text is available as $step3.texts[0]"."""
    res = {3: {"texts": [str(tmp_path / "jobs" / "a" / "outline.md"), str(tmp_path / "jobs" / "a" / "research.md")]}}
    got = T.fill_text("The outline is in $step3.texts[0]; all texts: $step3.texts. Missing: $step9.files[0].", res, tmp_path)
    assert got == "The outline is in jobs/a/outline.md; all texts: jobs/a/outline.md, jobs/a/research.md. Missing: its result."


def test_the_chief_makes_only_what_was_asked(ctx):
    """Asked for an outline, the chief went on to write the whole article."""
    assert P.wanted("Research Goodhart's law and outline a follow-up article for my project") == ["outline"]
    assert P.wanted("LinkedIn and X posts from the Substack article on crews") == ["posts"]
    assert P.wanted("Now write video scripts from the same article") == ["video"]
    assert P.wanted("Write a follow-up article and two LinkedIn posts") == ["article", "posts"]
    assert P.wanted("What did my last three posts do?") == ["posts"] and P.wanted("Find papers on wind crews") == []
    ctx.request = "Research Goodhart's law and outline a follow-up article"
    with pytest.raises(P.PlanError, match="did not ask for"):
        P.check({"plan": [{"tool": "team.article", "args": {"topic": "Goodhart"}, "why": "draft it"}]}, ctx)
    assert P.check({"plan": [{"tool": "team.outline", "args": {"topic": "Goodhart's law in AI benchmarks"}, "why": "outline"}]}, ctx).kind == "plan"
    ctx.request = "Find papers on wind crews and do what fits"
    assert P.check({"plan": [{"tool": "team.article", "args": {"topic": "small maintenance crews on wind farms"}, "why": "draft"}]}, ctx).kind == "plan"


def test_once_the_asked_work_is_made_the_chief_reports_instead_of_offering_more(monkeypatch, ctx):
    """The outline was ready, and the run sat waiting on "Would you like me to write the full article?"."""
    done = [{"n": 1, "tool": "team.outline", "args": {}, "status": "ok", "summary": "Team job 66d0b6c4 (outline) ended 'needs_you'. Files: outline.md"}]
    ctx.request = "Research Goodhart's law and outline a follow-up article"
    with pytest.raises(P.PlanError) as e:
        P.check({"ask": "Shall I write the full article?"}, ctx, done=done)
    assert e.value.kind == "finished"
    monkeypatch.setattr(P, "_chat", Fake({"ask": "Shall I write the full article?"}))
    d, _ = P.decide("Research Goodhart's law and outline a follow-up article", [], done, ctx)
    assert d.kind == "done" and "outline.md" in d.text and d.text.endswith("Shall I write the full article? Say so in a new message.")
    assert P.check({"ask": "Which tone, plain or wry?"}, ctx, done=[]).kind == "ask"  # nothing made yet: a question is fine


def test_video_scripts_are_not_sent_to_the_text_repairer(ctx):
    with pytest.raises(P.PlanError, match="not repaired by team.revise"):
        P.check({"plan": [{"tool": "team.revise", "args": {"source_path": "/home/x/agents/jobs/j/video/long-script.md", "writer": "article"}, "why": "fix"}]}, ctx)


def test_skills_load_by_the_words_of_the_request_and_the_writers_own_replace_shipped_ones(tmp_path):
    P._skill_files.cache_clear()
    cfg = {"chief": {}}
    got = [k["name"] for k in P.skills_for("Write LinkedIn posts and an X thread from my article", cfg)]
    assert got == ["social-posting"]
    assert P.skills_for("What is on the calendar?", cfg) == []
    system, _ = P.prompt("Captions for the article on crews", [], [], cfg)
    assert "Skill social-posting" in system and "against_path" in system
    own = tmp_path / "skills"
    own.mkdir()
    (own / "x.md").write_text("---\nname: social-posting\nwords: [post]\n---\nMy own posting steps.\n")
    mine = {"chief": {"skills_dir": str(own)}}
    assert [k["text"] for k in P.skills_for("a post", mine)] == ["My own posting steps."]
    P._skill_files.cache_clear()


def test_every_shipped_skill_names_only_tools_the_chief_has_and_the_clip_and_numbers_skills_load():
    from chief import tools as T
    P._skill_files.cache_clear()
    have = set(T._tools())
    for k in P._skill_files(""):
        assert set(k.get("tools") or []) <= have, k["name"]
    assert P.skills_for("Which clips should go out this week?", {"chief": {}})[0]["name"] == "clip-posts"
    assert P.skills_for("How did my posts perform this month?", {"chief": {}})[0]["name"] == "numbers-review"
    with pytest.raises(Exception):   # a made-up permission found no clips and read as "none may go out"
        T.ClipsArgs(permission="public")
    assert "yes|open" in T.signature(T._tools()["clips.list"])


def test_insights_read_judges_per_platform_and_keeps_empty_figures_empty(monkeypatch):
    from chief import tools as T
    from studio_api import insights as I
    rows = [{"platform": "x", "title": f"p{i}", "url": "", "published_at": "2026-12-01", "impressions": 5, "reactions": None,
             "comments": 0, "reposts": 0, "read_at": "x"} for i in range(10)] + [
            {"platform": "substack", "title": "s", "url": "", "published_at": "2026-12-02", "impressions": None, "reactions": 1,
             "comments": 0, "reposts": 0, "read_at": "x"}]
    monkeypatch.setattr(I, "posts_with_numbers", lambda: rows)
    got = T.insights_read(None, T.InsightsArgs(limit=30)).result["summary"]
    assert "substack 1 posts, too early to rank" in got and "x 10 posts, may be ranked within itself" in got
    assert "no impressions figure" in got and "no reactions figure" in got


def test_a_question_already_answered_is_refused(ctx):
    talk = [{"kind": "question", "text": "Which of the listed clips have their full videos already live?"},
            {"kind": "answer", "text": "Not known, list it as a check"}]
    with pytest.raises(P.PlanError, match="Not known, list it as a check") as e:
        P.check({"ask": "Do you know which clips have their full videos already live?"}, ctx, talk=talk)
    assert e.value.kind == "repeat"
    assert P.check({"ask": "Should the posts be in Urdu as well?"}, ctx, talk=talk).kind == "ask"


def test_one_bare_step_is_read_as_a_plan_of_one():
    from chief import tools as T
    ctx = T.Ctx(sf=None, cfg={"chief": {}}, root=None, folder=pathlib.Path("/tmp"), request="find my article on wind")
    d = P.check({"tool": "workspace.find", "args": {"query": "wind"}, "why": "find it", "_model": "m"}, ctx)
    assert d.kind == "plan" and d.steps[0].tool.name == "workspace.find"
