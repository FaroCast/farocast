"""Ideas, outlines, articles and their platform versions, read from the project folders (the library scanner), the
ledger's topics, schedule entries and brainstorm sessions, and the last platform sync."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional

from workqueue.core import Ctx, Item, detector

DATED = re.compile(r"\d{4}-\d{2}-\d{2}")
LIVE_ISSUES = ("no link to the live post", "no PDF of the published page", "no images extracted")


def projects(ctx: Ctx) -> List[Dict[str, Any]]:
    """The scanned projects, less those named in work_queue.ignore_projects (folders that are not posting work)."""
    skip = set(ctx.conf.get("ignore_projects") or [])
    return [p for p in ctx.projects if p["slug"] not in skip]


def articles(ctx: Ctx) -> List[str]:
    return list(((ctx.cfg.get("layout") or {}).get("archive_platforms")) or ["medium", "substack", "linkedin_newsletter"])


def main_platform(p: Dict[str, Any], ctx: Ctx) -> str:
    """The project's main article platform: the first of layout.archive_platforms that it has a post on, else the first."""
    arts = articles(ctx)
    has = {x["platform"] for x in p.get("posts") or []}
    return next((a for a in arts if a in has), arts[0] if arts else "medium")


def want(ctx: Ctx) -> List[str]:
    """The platforms a finished project is expected to have, plus the day-0 extra posts (a LinkedIn page share)."""
    from studio_api.hub import project_platforms
    out = list(project_platforms(ctx.cfg))
    known = ctx.cfg.get("platforms") or {}
    accounts = (ctx.cfg.get("workspace_settings") or {}).get("accounts") or {}
    for r in ((ctx.cfg.get("workspace_settings") or {}).get("publishing") or {}).get("day0_extra_posts") or []:
        plat = str((r or {}).get("platform") or "")
        need = (known.get(plat) or {}).get("requires_account")
        acc = accounts.get(plat) if isinstance(accounts.get(plat), dict) else {}
        if plat in known and plat not in out and (not need or any(str(acc.get(k) or "").strip() for k in need)):
            out.append(plat)
    return out


def _live_main(p: Dict[str, Any], ctx: Ctx) -> Optional[Dict[str, Any]]:
    """The live post of the project's main article, or of its other article platform when only that one is live."""
    posts = p.get("posts") or []
    main = main_platform(p, ctx)
    for plat in [main] + [a for a in articles(ctx) if a != main]:
        live = [x for x in posts if x["platform"] == plat and x.get("live")]
        if live:
            return sorted(live, key=lambda x: x.get("date") or "")[0]
    if ((p.get("platforms") or {}).get(main) or {}).get("copies"):  # the live copy is recorded in the other article's file
        return next((x for x in posts if x["platform"] in articles(ctx) and x.get("live")), None)
    return None


def _date(x: Dict[str, Any]) -> Optional[str]:
    """A post's date when it is a real YYYY-MM-DD (front matter sometimes says "25 June 2026")."""
    d = str(x.get("date") or "")[:10]
    return d if DATED.fullmatch(d) else None


def _age_priority(ctx: Ctx, when: Optional[str], soon: int = 14, later: int = 60) -> int:
    """1 for work on an article that went live in the last two weeks, 2 up to two months, 3 older or undated."""
    d = ctx.days_since(when)
    return 3 if d is None else 1 if d <= soon else 2 if d <= later else 3


def _href(p: Dict[str, Any]) -> str:
    return f"/studio/project?slug={p['slug']}"


@detector("project.no_outline", "project.no_main")
def writing_gaps(ctx: Ctx) -> Iterable[Item]:
    arts = articles(ctx)
    for p in projects(ctx):
        if p.get("children"):  # a hub (a podcast series) holds its episodes; they are projects of their own
            continue
        posts, plats = p.get("posts") or [], p.get("platforms") or {}
        main = main_platform(p, ctx)
        if not posts and not p.get("has_outline"):
            research = (p.get("counts") or {}).get("research", 0)
            yield Item("project.no_outline", p["slug"], f"Outline {p['title']}",
                       f"The folder has {research} research file{'s' if research != 1 else ''} and no outline or post yet.",
                       "Research the idea and write outline-<project>.md (the outline job).", "agent", project=p["slug"],
                       priority=3, href=_href(p), tool="team.outline")
        elif p.get("has_outline") and not any((plats.get(a) or {}).get("posts") for a in arts):
            yield Item("project.no_main", p["slug"], f"Write the {main.title()} article of {p['title']}",
                       f"The outline is there but no {main.title()} article.",
                       f"Draft the main article in {p['slug']}/{main}/posts/ from the outline, then you read it.",
                       "agent_then_you", project=p["slug"], platform=main, priority=2, href=_href(p), tool="team.article")


@detector("project.article_not_live")
def articles_not_live(ctx: Ctx) -> Iterable[Item]:
    arts = articles(ctx)
    for p in projects(ctx):
        for x in p.get("posts") or []:
            if x["platform"] not in arts or x.get("live") or ((p.get("platforms") or {}).get(x["platform"]) or {}).get("live"):
                continue
            date = _date(x)
            future = bool(date) and date > ctx.today()
            old = ctx.days_since(date)
            yield Item("project.article_not_live", f"{p['slug']}:{x['platform']}", f"Publish {x['title']} on {x['platform']}",
                       f"The {x['platform']} article is written ({x.get('words', 0)} words) and no live link is recorded"
                       + (f"; it is dated {date}." if future else "."),
                       "If it is live already, record its link (the platform check proposes the match); otherwise you "
                       "reads it and publishes it, after an agent has put it on the platform as a draft.",
                       "you", project=p["slug"], platform=x["platform"],
                       priority=3 if future or old is None or old > 90 else 2,
                       since=date, href=_href(p), detail={"path": x["path"]})


def _sent(ctx: Ctx) -> Dict[str, set]:
    """Platforms with a schedule entry (planned, approved, posted or failed) per project."""
    from db import ledger as L
    out: Dict[str, set] = {}
    with ctx.sf() as s:
        q = s.query(L.Topic.slug, L.ScheduleEntry.platform).join(L.ContentItem, L.ContentItem.topic_id == L.Topic.id) \
            .join(L.ScheduleEntry, L.ScheduleEntry.content_item_id == L.ContentItem.id) \
            .filter(L.ScheduleEntry.status.in_(["planned", "queued", "posted", "failed"]))
        for slug, plat in q:
            out.setdefault(slug, set()).add(plat)
    return out


@detector("project.derivative_missing", "project.derivative_unsent")
def derivatives(ctx: Ctx) -> Iterable[Item]:
    wanted, arts, sent = want(ctx), articles(ctx), None
    since = str(ctx.conf.get("derivatives_from") or "")
    for p in projects(ctx):
        live = _live_main(p, ctx)
        if not live or (since and str(_date(live) or "") < since):
            continue
        plats = p.get("platforms") or {}
        pri = _age_priority(ctx, _date(live))
        for plat in wanted:
            if (plats.get(plat) or {}).get("posts"):
                continue
            yield Item("project.derivative_missing", f"{p['slug']}:{plat}", f"{plat} post for {p['title']}",
                       f"The article went live on {live['platform']} ({_date(live) or 'no date'}); nothing is written for {plat}.",
                       f"Write the {plat} version from the live article (its own adaptation, with the article link), then send it for approval.",
                       "agent_then_you", project=p["slug"], platform=plat, priority=pri, since=_date(live),
                       href=_href(p), tool="team.posts", detail={"article": live.get("url"), "article_file": live.get("path")})
        for x in p.get("posts") or []:
            if x["platform"] in arts or x.get("live"):
                continue
            if sent is None:
                sent = _sent(ctx)
            if x["platform"] in sent.get(p["slug"], set()):
                continue
            yield Item("project.derivative_unsent", f"{p['slug']}:{x['path']}", f"Send the {x['platform']} post of {p['title']} for approval",
                       f"{x['path']} is written but not live and not in Approvals.",
                       "Check it against the rules, put in the live article link, then send it for approval with a time.",
                       "agent_then_you", project=p["slug"], platform=x["platform"], priority=pri, since=_date(x),
                       href=_href(p), detail={"path": x["path"]})


@detector("project.live_issues", "video.mirror_missing", "project.paid_pair")
def live_issues(ctx: Ctx) -> Iterable[Item]:
    for p in projects(ctx):
        proof, mirrors, paid = [], [], []
        for x in p.get("posts") or []:
            for i in x.get("issues") or []:
                q = {"platform": x["platform"], "path": x["path"], "issue": i}
                if "copy recorded" in i:
                    mirrors.append(q)
                elif i.startswith("paid on"):
                    paid.append(q)
                elif any(k in i for k in LIVE_ISSUES):
                    proof.append(q)
        if proof:
            yield Item("project.live_issues", p["slug"], f"Archive the proof of {p['title']}",
                       "; ".join(f"{q['platform']}: {q['issue']}" for q in proof[:4]) + (f" and {len(proof) - 4} more" if len(proof) > 4 else ""),
                       "Save the PDF of each published page into pdf/, extract its images into images/, record the live link.",
                       "agent", project=p["slug"], priority=3, href=_href(p), count=len(proof), detail={"issues": proof})
        for q in mirrors:
            m = re.search(r"no (\w+) copy recorded", q["issue"])
            mirror = m.group(1) if m else "mirror"
            yield Item("video.mirror_missing", f"{p['slug']}:{q['path']}:{mirror}", f"{mirror} copy of {p['title']}",
                       q["issue"], f"Upload the same video to {mirror} (privately first), then record its link in {q['path']}.",
                       "agent_then_you", project=p["slug"], platform=mirror, priority=2, href=_href(p), detail=q)
        for q in paid:
            yield Item("project.paid_pair", f"{p['slug']}:{q['path']}", f"Paid copy of {p['title']}", q["issue"],
                       "Post the paid piece on its partner platform by hand and record the link.", "you",
                       project=p["slug"], platform=q["platform"], priority=2, href=_href(p), detail=q)


@detector("idea.no_brief")
def ideas_without_brief(ctx: Ctx) -> Iterable[Item]:
    from db import ledger as L
    have = {p["slug"] for p in ctx.projects}
    with ctx.sf() as s:
        rows = s.query(L.Topic).filter(L.Topic.status == "idea").all()
    for t in rows:
        if t.slug in have or t.slug == "general-posts":
            continue
        yield Item("idea.no_brief", t.slug, f"Brief for the idea {t.title or t.slug}",
                   "The idea is saved but has no folder, brief or outline yet.",
                   "Write the research brief (Ideas, Brief), or research and outline it.", "agent", project=t.slug,
                   priority=3, since=t.created_at.isoformat() if t.created_at else None, href="/studio/brainstorm",
                   tool="team.outline")


@detector("idea.researched")
def brainstorms(ctx: Ctx) -> Iterable[Item]:
    d = ctx.home / "brainstorm"
    for f in sorted(d.glob("*/session.json")) if d.is_dir() else []:
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if s.get("state") != "ready" or s.get("project"):
            continue
        yield Item("idea.researched", str(s.get("id") or f.parent.name), f"Decide on the idea {s.get('title') or s.get('idea')}",
                   "It was researched in Ideas and has an outline, but no project was made from it.",
                   "Make it a project (Ideas, Create) or drop it.", "you", priority=3, since=s.get("ended") or s.get("created"),
                   href="/studio/brainstorm", detail={"angle": s.get("angle")})


@detector("sync.links", "sync.unmatched")
def sync_findings(ctx: Ctx) -> Iterable[Item]:
    from studio_api import sync
    latest = sync.sync_latest()
    if not latest:
        return
    props = latest.get("proposals") or []
    if props:
        sure = sum(1 for x in props if x.get("sure"))
        yield Item("sync.links", "latest", f"Write {len(props)} live link{'s' if len(props) != 1 else ''} into the files",
                   f"The platform check of {str(latest.get('at'))[:10]} found live posts that match files ({sure} sure matches).",
                   "Accept the sure matches; look at the others one by one.", "agent", priority=2, since=latest.get("at"),
                   href="/studio/projects#sync", count=len(props))
    unmatched = sum(len(v) for v in (latest.get("unmatched") or {}).values())
    if unmatched:
        yield Item("sync.unmatched", "latest", f"{unmatched} live posts have no file",
                   "Found by the last platform check; mostly older posts written straight on the platform.",
                   "Import them as archive files in their projects (or general-posts).", "agent", priority=3,
                   since=latest.get("at"), href="/studio/projects#sync", count=unmatched)
