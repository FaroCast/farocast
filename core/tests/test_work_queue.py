"""The work queue: each detector finds its kind of pending work from state Farocast already keeps, and the claims,
leases and ends (done, skip, snooze) hold.

Run: python -m pytest core/tests/test_work_queue.py
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import sys
import tempfile
import uuid

import pytest

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-queue-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

from agent.runtime import session_factory  # noqa: E402
from db import ledger as L  # noqa: E402
from db.agents import TeamJob, TeamLog, TeamStep  # noqa: E402
from db.chief import ChiefRun  # noqa: E402
from db.clips import Clip, ClipPosting  # noqa: E402
from studio_api import app as A  # noqa: E402
import workqueue as Q  # noqa: E402
from workqueue.core import Ctx  # noqa: E402
from workqueue.detectors import accounts, agents, audience, lists, media, posting, writing  # noqa: E402

NOW = dt.datetime(2026, 12, 27, 12, 0, tzinfo=dt.timezone.utc)


@pytest.fixture
def env(tmp_path):
    base = A.cfg()
    (tmp_path / "ws").mkdir()
    (tmp_path / "home").mkdir()
    cfg = {**base, "workspace": {**base["workspace"], "root": str(tmp_path / "ws")},
           "database": {**base["database"], "url": f"sqlite:///{tmp_path / 'q.db'}"},
           "storage": {**base["storage"], "backups_dir": str(tmp_path / "backups")},
           "work_queue": {**(base.get("work_queue") or {}), "enabled": True, "cache_seconds": 0},
           **{k: {**(base.get(k) or {}), "enabled": True} for k in ("agents", "chief", "clips", "video")}}
    Q.forget()
    return {"cfg": cfg, "sf": session_factory(cfg), "root": tmp_path / "ws", "home": tmp_path / "home"}


def ctx(env, projects=None, now=NOW, **conf) -> Ctx:
    cfg = {**env["cfg"], "work_queue": {**env["cfg"]["work_queue"], **conf}}
    return Ctx(cfg, env["sf"], env["root"], now=now, home=env["home"], projects=projects if projects is not None else [])


def kinds(items):
    return sorted(i.kind for i in items)


def post(platform, live=False, date="2026-12-10", words=900, issues=(), slug="p"):
    return {"platform": platform, "live": live, "date": date, "words": words, "issues": list(issues), "title": f"A {platform} post",
            "path": f"{slug}/{platform}/posts/{date}-a.md", "url": f"https://{platform}.example/a" if live else None}


def project(slug="p", posts=(), outline=False, research=0):
    plats = {}
    for x in posts:
        e = plats.setdefault(x["platform"], {"posts": 0, "live": 0, "urls": []})
        e["posts"] += 1
        e["live"] += int(x["live"])
    return {"slug": slug, "title": slug.replace("-", " ").title(), "posts": list(posts), "platforms": plats, "has_outline": outline,
            "counts": {"research": research}, "children": [], "issues": []}


def add(env, *rows):
    with env["sf"]() as s:
        for r in rows:
            s.add(r)
        s.commit()


def topic(env, slug="p", status="draft"):
    t = L.Topic(slug=slug, title=slug, status=status)
    add(env, t)
    return t


# ---------- writing ----------

def test_a_folder_with_research_and_nothing_else_needs_an_outline(env):
    got = list(writing.writing_gaps(ctx(env, [project("idea-one", research=3)])))
    assert kinds(got) == ["project.no_outline"] and "3 research files" in got[0].why and got[0].owner == "agent"


def test_an_outline_without_an_article_needs_the_main_article_on_the_right_platform(env):
    new = project("new", outline=True)
    old = project("old", [post("linkedin", date="2026-06-01")], outline=True)
    got = {i.project: i for i in writing.writing_gaps(ctx(env, [new, old]))}
    assert got["new"].kind == "project.no_main" and got["new"].platform == "medium"   # the first of layout.archive_platforms
    assert got["old"].platform == "medium" and got["old"].owner == "agent_then_you"
    c = ctx(env, [new])
    c.cfg["layout"] = {**(c.cfg.get("layout") or {}), "archive_platforms": ["substack", "medium"]}
    assert next(iter(writing.writing_gaps(c))).platform == "substack"


def test_an_article_written_but_not_live_waits_for_you(env):
    got = list(writing.articles_not_live(ctx(env, [project("a", [post("medium"), post("substack", live=True), post("x")]),
                                                   project("later", [post("substack", date="2027-01-04")])])))
    assert [(i.project, i.platform, i.owner) for i in got] == [("a", "medium", "you"), ("later", "substack", "you")]
    assert got[1].priority == 3 and "dated 2027-01-04" in got[1].why


def test_a_live_article_lists_missing_and_unsent_platform_versions(env):
    p = project("live", [post("substack", live=True, date="2026-12-20"), post("x", date="2026-12-21")])
    c = ctx(env, [p])
    c.cfg["workspace_settings"] = {"publishing": {"project_platforms": ["medium", "substack", "linkedin", "x"]}}
    got = list(writing.derivatives(c))
    missing = sorted(i.platform for i in got if i.kind == "project.derivative_missing")
    assert "linkedin" in missing and "medium" in missing and "x" not in missing and "substack" not in missing
    unsent = [i for i in got if i.kind == "project.derivative_unsent"]
    assert [i.platform for i in unsent] == ["x"] and unsent[0].priority == 1  # the article went live a week ago
    t = topic(env, "live")
    item = L.ContentItem(topic_id=t.id, platform="x", kind="post", status="draft")
    add(env, item)
    add(env, L.ScheduleEntry(content_item_id=item.id, platform="x", scheduled_for=NOW, status="planned"))
    assert not [i for i in writing.derivatives(c) if i.kind == "project.derivative_unsent"]


def test_no_platform_version_is_asked_before_the_article_is_live(env):
    assert not list(writing.derivatives(ctx(env, [project("d", [post("substack"), post("x")])])))


def test_scanner_issues_become_proof_mirror_and_paid_items(env):
    p = project("v", [post("youtube", live=True, issues=["live on youtube but no rumble copy recorded (rumble_url)"]),
                      post("medium", live=True, issues=["live but no PDF of the published page in pdf/"]),
                      post("substack", live=True, issues=["paid on substack but no patreon copy planned (patreon_url, or a patreon post in this project)"])])
    got = {i.kind: i for i in writing.live_issues(ctx(env, [p]))}
    assert set(got) == {"project.live_issues", "video.mirror_missing", "project.paid_pair"}
    assert got["video.mirror_missing"].platform == "rumble" and got["project.paid_pair"].owner == "you"


def test_ignored_projects_are_left_out(env):
    assert not list(writing.writing_gaps(ctx(env, [project("shared-media")], ignore_projects=["shared-media"])))


def test_an_idea_without_a_folder_needs_a_brief(env):
    topic(env, "a-new-idea", status="idea")
    topic(env, "has-folder", status="idea")
    got = list(writing.ideas_without_brief(ctx(env, [project("has-folder")])))
    assert [i.key for i in got] == ["a-new-idea"]


def test_a_researched_brainstorm_with_no_project_waits_for_a_decision(env):
    for sid, extra in (("one", {}), ("two", {"project": "made"})):
        d = env["home"] / "brainstorm" / sid
        d.mkdir(parents=True)
        (d / "session.json").write_text(json.dumps({"id": sid, "state": "ready", "title": sid, **extra}))
    got = list(writing.brainstorms(ctx(env)))
    assert [i.key for i in got] == ["one"] and got[0].owner == "you"


def test_the_last_platform_sync_gives_links_to_write_and_posts_without_files(env, monkeypatch):
    from studio_api import sync
    monkeypatch.setattr(sync, "sync_latest", lambda: {"at": "2026-12-20T10:00:00+00:00", "proposals": [{"sure": True}, {"sure": False}],
                                                      "unmatched": {"x": [1, 2, 3]}})
    got = {i.kind: i for i in writing.sync_findings(ctx(env))}
    assert got["sync.links"].count == 2 and "1 sure" in got["sync.links"].why and got["sync.unmatched"].count == 3


# ---------- posting ----------

def _entry(env, status, when, error=None, platform="x"):
    t = topic(env, f"t-{uuid.uuid4().hex[:6]}")
    item = L.ContentItem(topic_id=t.id, platform=platform, kind="post", status="draft", title="Two crews", extra={"text": "Two crews"})
    add(env, item)
    e = L.ScheduleEntry(content_item_id=item.id, platform=platform, scheduled_for=when, status=status, error=error, updated_at=NOW)
    add(env, e)
    return e


def test_schedule_entries_give_approvals_overdue_and_failed_posts(env):
    _entry(env, "planned", NOW + dt.timedelta(hours=3))
    _entry(env, "queued", NOW - dt.timedelta(hours=2))
    _entry(env, "queued", NOW + dt.timedelta(hours=2))
    _entry(env, "failed", NOW - dt.timedelta(days=1), error="LinkedIn showed a sign-in page")
    got = {i.kind: i for i in posting.schedule(ctx(env))}
    assert set(got) == {"post.approval", "post.overdue", "post.failed"}
    assert got["post.approval"].owner == "you" and got["post.approval"].priority == 1
    assert "sign-in page" in got["post.failed"].why and got["post.overdue"].owner == "agent"


def test_an_approved_item_with_no_time_needs_scheduling(env):
    t = topic(env, "old")
    add(env, L.ContentItem(topic_id=t.id, platform="facebook", kind="post", status="approved", source_path="old/facebook/posts/a.md"))
    got = list(posting.approved_items(ctx(env)))
    assert kinds(got) == ["post.approved_unscheduled"] and got[0].project == "old"


def test_a_publish_run_that_never_ended_is_stuck(env):
    add(env, L.PublishRun(platform="x", status="running", started_at=NOW - dt.timedelta(hours=2), current_step="post"))
    add(env, L.PublishRun(platform="x", status="running", started_at=NOW - dt.timedelta(minutes=5)))
    assert kinds(posting.stuck_runs(ctx(env))) == ["run.stuck"]


# ---------- agents ----------

def _job(env, status, title="Two crews", recipe="posts", at=NOW, error=None):
    j = TeamJob(recipe=recipe, title=title, request={}, status=status, error=error, created_at=at)
    add(env, j)
    return j


def test_team_jobs_give_reading_repair_failures_and_stuck_jobs(env):
    read = _job(env, "needs_you", title="Read me")
    stop = _job(env, "needs_you", title="Stopped by QA")
    add(env, TeamStep(job_id=stop.id, n=2, agent_id="qa", did="did:qa", task="check linkedin", status="ok",
                      output={"report": {"verdict": "stop", "problems": [{"serious": True}]}}))
    _job(env, "failed", title="Failed once", at=NOW - dt.timedelta(hours=1))
    _job(env, "needs_you", title="Failed once", at=NOW)          # done again later: the failure is not listed
    _job(env, "failed", title="Still failed", error="NotAllowed: a tool")
    _job(env, "running", title="Hung", at=NOW - dt.timedelta(hours=5))
    handled = _job(env, "needs_you", title="Sent already")
    add(env, TeamLog(seq=1, at=NOW.isoformat(), agent_id="qa", did="d", action="sent_to_approvals", subject=str(handled.id), data={},
                     prev_hash="0", hash="1", signature="s"))
    titles = {str(j.id): j.title for j in (read, stop, handled)}
    with env["sf"]() as s:
        titles.update({str(j.id): j.title for j in s.query(TeamJob)})
    got = {(i.kind, titles[i.key]) for i in agents.team_jobs(ctx(env))}
    assert ("team.needs_you", "Read me") in got and ("team.qa_stop", "Stopped by QA") in got
    assert ("team.failed", "Still failed") in got and not any(t == "Failed once" for k, t in got if k == "team.failed")
    assert ("team.stuck", "Hung") in got and not any(t == "Sent already" for _, t in got)


def test_chief_runs_waiting_on_a_question_or_a_fix_are_listed_and_followed_ones_are_not(env):
    asking = ChiefRun(request="Find my article", status="asking", question="Which one?")
    waiting = ChiefRun(request="Write posts", status="needs_you", ended_at=NOW)
    old = ChiefRun(request="Write posts again", status="needs_you", ended_at=NOW)
    add(env, asking, waiting, old)
    add(env, ChiefRun(request="Go on", status="done", follows=old.id),
        ChiefRun(request="Fix", status="fix_first", ended_at=NOW), ChiefRun(request="Broke", status="failed", error="no model", ended_at=NOW))
    got = {i.kind: i for i in agents.chief_runs(ctx(env))}
    assert set(got) == {"chief.asking", "chief.needs_you", "chief.fix_first", "chief.failed"}
    assert "Which one?" in got["chief.asking"].title and got["chief.needs_you"].key == str(waiting.id)


# ---------- audience ----------

def _pub(env, platform="linkedin", published=NOW - dt.timedelta(days=10)):
    t = topic(env, f"pub-{uuid.uuid4().hex[:6]}")
    item = L.ContentItem(topic_id=t.id, platform=platform, kind="post", status="published", title="A live post")
    add(env, item)
    p = L.Publication(content_item_id=item.id, platform=platform, url=f"https://{platform}.example/{uuid.uuid4().hex}", published_at=published)
    add(env, p)
    return p


def test_comments_give_unanswered_posts_ready_replies_and_flags(env):
    p = _pub(env)
    for n, extra in enumerate(({}, {}, {"reply_draft": "Thank you", "status": "seen"}, {"status": "flagged"}, {"author_is_me": True})):
        add(env, L.Comment(publication_id=p.id, platform="linkedin", external_id=str(n), author_name=f"P{n}", text="Nice",
                           first_seen_at=NOW - dt.timedelta(days=3), **{"status": "new", **extra}))
    got = {i.kind: i for i in audience.comments(ctx(env))}
    assert set(got) == {"comment.unanswered", "comment.reply_ready", "comment.flagged"}
    assert got["comment.unanswered"].count == 2 and got["comment.unanswered"].priority == 1


def test_live_posts_without_fresh_numbers_are_listed_per_platform(env):
    fresh, stale, _never = _pub(env), _pub(env), _pub(env)
    _pub(env, published=NOW - dt.timedelta(days=400))  # too old to refresh
    add(env, L.MetricSnapshot(publication_id=fresh.id, captured_at=NOW - dt.timedelta(hours=5)),
        L.MetricSnapshot(publication_id=stale.id, captured_at=NOW - dt.timedelta(days=9)))
    got = list(audience.numbers(ctx(env)))
    assert [(i.platform, i.count) for i in got] == [("linkedin", 2)] and "1 never read" in got[0].why


def test_checks_not_run_lately_and_old_advice_are_listed(env):
    add(env, L.AuditEvent(actor="t", action="comments_read", entity_type="x", at=NOW - dt.timedelta(hours=2)),
        L.AuditEvent(actor="t", action="metrics_read", entity_type="x", at=NOW - dt.timedelta(days=3)))
    assert sorted(i.key for i in audience.checks(ctx(env))) == ["live", "numbers"]
    assert kinds(audience.advice(ctx(env))) == ["insights.advice_stale"]
    (env["home"] / "insights").mkdir()
    (env["home"] / "insights" / "advice-latest.json").write_text("{}")
    assert not list(audience.advice(ctx(env, now=dt.datetime.now(dt.timezone.utc))))


# ---------- video and clips ----------

def test_video_folders_give_the_stage_that_is_missing(env):
    from video import build as B
    one = env["root"] / "proj" / "videos" / "one"
    one.mkdir(parents=True)
    (one / "script.md").write_text("# One\n\nA sentence.\n")
    two = env["root"] / "proj" / "videos" / "two"
    two.mkdir(parents=True)
    (two / "script.md").write_text("# Two\n\nA sentence.\n")
    B.write_plan(two, {"scenes": []})
    got = {i.key: i.kind for i in media.videos(ctx(env))}
    assert got == {"proj/videos/one": "video.no_plan", "proj/videos/two": "video.plan_unapproved"}
    B.approve(two, "you")
    assert {i.key: i.kind for i in media.videos(ctx(env))}["proj/videos/two"] == "video.not_built"


def test_a_video_error_with_no_later_success_is_listed(env, monkeypatch):
    from agent import activity
    rows = [{"kind": "video.error", "title": "one: build stopped", "detail": "ffmpeg missing", "at": "2026-12-26T10:00:00+00:00"},
            {"kind": "video.error", "title": "two: build stopped", "at": "2026-12-26T10:00:00+00:00"},
            {"kind": "video.done", "title": "two: build finished", "at": "2026-12-26T11:00:00+00:00"}]
    monkeypatch.setattr(activity, "recent", lambda limit=200, **k: rows[::-1])  # newest first, as the log gives them
    got = list(media.video_errors(ctx(env)))
    assert [(i.key, i.why) for i in got] == [("one", "ffmpeg missing")]


def _clip(env, n, **kw):
    c = Clip(clip_id=f"c{n}", show=kw.pop("show", "Show A"), **kw)
    add(env, c)
    return c


def test_the_clip_log_gives_decisions_cuts_covers_subtitles_checks_and_unposted_clips(env):
    _clip(env, 1, permission="open", film="f1")
    _clip(env, 2, permission="held", film="f2", condition="a link to the full episode")
    _clip(env, 3, permission="yes", film=None, cover="c.jpg")
    _clip(env, 4, permission="yes", film="f4", cover=None, language="Urdu", english_subtitles=False)
    _clip(env, 5, permission="yes", film="f5", cover="c.jpg", to_check="the name of the guest")
    ready = _clip(env, 6, permission="yes", film="f6", cover="c.jpg")
    posted = _clip(env, 7, permission="yes", film="f7", cover="c.jpg")
    add(env, ClipPosting(clip_id=posted.id, version=1, platform="youtube", account="a", posted_at=NOW, link="l", link_key="k"))
    _clip(env, 8, permission="no", film=None)
    got = {i.kind: i for i in media.clips(ctx(env))}
    assert {k: v.count for k, v in got.items() if k != "clip.film_missing"} == {
        "clip.permission": 1, "clip.held": 1, "clip.not_cut": 1, "clip.no_cover": 1, "clip.no_subtitles": 1,
        "clip.to_check": 1, "clip.unposted": 1}
    assert got["clip.unposted"].detail["clips"] == [ready.clip_id] and "full episode" in got["clip.held"].why
    assert got["clip.film_missing"].owner == "you"
    (env["root"] / "f1").mkdir()
    (env["root"] / "f1" / "clip.mp4").write_text("x")
    assert list(media.clips(ctx(env, film_sample=1))) and "clip.film_missing" not in {i.kind for i in media.clips(ctx(env, film_sample=1))}


def test_clip_postings_with_a_reading_due_are_listed(env):
    c = _clip(env, 1, permission="yes")
    add(env, ClipPosting(clip_id=c.id, version=1, platform="youtube", account="a", posted_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=2),
                         link="l", link_key="k"))
    got = list(media.clip_readings(ctx(env, now=dt.datetime.now(dt.timezone.utc))))
    assert [(i.platform, i.count) for i in got] == [("youtube", 1)] and "day 1" in got[0].why


def test_sign_ins_that_end_soon_are_listed(env):
    got = list(accounts.expiries(ctx(env, expiries=[{"name": "Example sign-in", "ends": "2026-12-20", "how": "sign in again"},
                                                    {"name": "Later", "ends": "2027-01-05"}, {"name": "Far", "ends": "2027-06-01"}])))
    assert sorted(i.key for i in got) == ["Example sign-in", "Later"]
    assert {i.key: "ended" in i.why for i in got} == {"Later": False, "Example sign-in": True}


def test_open_lines_of_the_workspace_todo_are_items_with_their_state(env):
    (env["root"] / "TODO.md").write_text("# TODO\n\n## Request of 2026-12-27\n\n- [~] E1 (2026-12-27: half done) Videos on every platform\n"
                                         "- [!] E7 Patreon set up, waits on you\n- [x] E9 done\n- [ ] Write the plan\n")
    got = list(lists.todo_files(ctx(env, todo_files=["TODO.md"])))
    assert [(i.title, i.owner) for i in got] == [("E1 Videos on every platform", "agent_then_you"),
                                                 ("E7 Patreon set up, waits on you", "you"), ("Write the plan", "agent_then_you")]
    assert got[0].key == "TODO.md:Request of 2026-12-27:E1" and got[0].priority == 2


# ---------- claims, leases and ends ----------

def _queue(env):
    _entry(env, "planned", NOW + dt.timedelta(days=2))                       # post.approval, owner you
    _entry(env, "queued", dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3))  # post.overdue, owner agent
    kw = {k: env[k] for k in ("cfg", "sf", "root")}
    items = {d["kind"]: d for d in Q.pending(**kw, fresh=True)}
    return kw, items["post.overdue"]["id"], items["post.approval"]["id"]


def test_one_agent_holds_a_claim_until_it_ends_and_dans_items_cannot_be_claimed(env):
    kw, agent_item, dan_item = _queue(env)
    got = Q.claim(agent_item, agent="a1", **kw)
    assert got["status"] == "claimed" and got["claimed_by"] == "a1"
    with pytest.raises(Q.Taken):
        Q.claim(agent_item, agent="a2", **kw)
    assert Q.claim(agent_item, agent="a1", minutes=60, **kw)["claimed_by"] == "a1"  # renewing is fine
    with pytest.raises(Q.Taken):
        Q.done(agent_item, by="a2", **kw)
    with pytest.raises(Q.NotAllowed):
        Q.claim(dan_item, agent="a1", **kw)
    assert Q.claim(dan_item, agent="studio", **kw)["claimed_by"] == "studio"
    Q.release(agent_item, by="a1", **kw)
    assert Q.claim(agent_item, agent="a2", **kw)["claimed_by"] == "a2"


def test_an_expired_lease_frees_the_item(env):
    from db.workqueue import WorkItem
    kw, agent_item, _ = _queue(env)
    Q.claim(agent_item, agent="a1", **kw)
    with env["sf"]() as s:
        s.get(WorkItem, agent_item).lease_until = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)
        s.commit()
    assert Q.get(agent_item, **kw)["status"] == "open"
    assert Q.claim(agent_item, agent="a2", **kw)["claimed_by"] == "a2"


def test_done_hides_a_detected_item_for_the_grace_time_then_it_shows_again_if_still_found(env):
    kw, agent_item, _ = _queue(env)
    Q.done(agent_item, by="a1", note="restarted the scheduler", **kw)
    assert agent_item not in {d["id"] for d in Q.pending(**kw)}
    assert Q.get(agent_item, **kw)["status"] == "done"
    kw0 = {**kw, "cfg": {**kw["cfg"], "work_queue": {**kw["cfg"]["work_queue"], "done_grace_hours": 0}}}
    back = Q.get(agent_item, **kw0)
    assert back["status"] == "open" and "still found" in back["note"]


def test_skip_needs_a_reason_and_holds_snooze_holds_until_its_time_and_manual_items_end(env):
    kw, agent_item, dan_item = _queue(env)
    with pytest.raises(Q.QueueError):
        Q.skip(agent_item, by="a1", reason=" ", **kw)
    Q.skip(agent_item, by="a1", reason="a test post", **kw)
    assert Q.get(agent_item, **kw)["status"] == "skipped"
    with pytest.raises(Q.QueueError):
        Q.snooze(dan_item, by="studio", until="2020-01-01", **kw)
    Q.snooze(dan_item, by="studio", until="2099-01-01", reason="after the trip", **kw)
    assert Q.get(dan_item, **kw)["status"] == "snoozed"
    m = Q.add("Ask Dr Juan about the figure", by="studio", owner="you", priority=1, **kw)
    assert m["manual"] and m["status"] == "open" and m in Q.pending(owner="you", **kw)
    Q.done(m["id"], by="studio", **kw)
    assert Q.get(m["id"], **kw)["status"] == "done"
    s = Q.summary(**kw)
    assert s["by_kind"]["post.overdue"]["skipped"] == 1 and s["by_kind"]["manual"]["done"] == 1 and not s["errors"]


def test_a_broken_detector_does_not_hide_the_others(env, monkeypatch):
    from workqueue import core
    def broken(ctx):
        raise RuntimeError("boom")
    monkeypatch.setattr(core, "DETECTORS", [{"name": "x.broken", "kinds": ("x",), "fn": broken}, *core.DETECTORS])
    monkeypatch.setattr(Q, "DETECTORS", core.DETECTORS)
    kw, _, _ = _queue(env)
    run = Q.detect(**kw, fresh=True)
    assert run["errors"][0]["detector"] == "x.broken" and any(i.kind == "post.overdue" for i in run["items"])


def test_the_chief_reads_takes_and_finishes_queue_items_and_gives_back_the_rest(env):
    from chief import runner as R, tools as T
    kw = {"cfg": env["cfg"], "sf": env["sf"], "root": env["root"]}
    mine = Q.add("Cover for the wind clip", by="studio", owner="agent", next="make a cover", **kw)
    left = Q.add("Captions for the talk", by="studio", owner="agent_then_you", **kw)
    Q.add("Decide on the paid plan", by="studio", owner="you", **kw)
    c = T.Ctx(sf=env["sf"], cfg=env["cfg"], root=env["root"], folder=env["home"] / "f", run_id="abcdef1234")
    got = T.queue_list(c, T.QueueListArgs(kind="manual", limit=30))
    assert got.ok and {d["id"] for d in got.result["items"]} == {mine["id"], left["id"]}   # only yours is left out
    assert T.queue_claim(c, T.QueueItemArgs(item_id=mine["id"])).ok
    assert T.queue_claim(c, T.QueueItemArgs(item_id=left["id"])).ok
    other = T.Ctx(sf=env["sf"], cfg=env["cfg"], root=env["root"], folder=env["home"] / "g", run_id="ffff0000")
    taken = T.queue_claim(other, T.QueueItemArgs(item_id=mine["id"]))
    assert not taken.ok and taken.error_code == "queue_taken" and "chief:abcdef12" in taken.detail
    assert T.queue_done(c, T.QueueItemArgs(item_id=mine["id"], note="cover made")).ok
    assert Q.get(mine["id"], **kw)["status"] == "done"
    R._give_back(env["sf"], "abcdef1234")   # the run ended: what it took and did not finish waits for nobody
    assert Q.get(left["id"], **kw)["status"] == "open"
    assert not T.queue_claim(c, T.QueueItemArgs(item_id="manual:nope")).ok
