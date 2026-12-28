"""Comments, numbers and the checks behind them, read from the ledger and the insights folder."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Iterable

from sqlalchemy import func

from workqueue.core import Ctx, Item, as_time, detector, iso

CHECKS = {"platform_sync": ("live", "What is live on each platform"), "comments_read": ("comments", "Comments"),
          "metrics_read": ("numbers", "Numbers on your posts")}


def _post_names(s, L, pub_ids):
    out = {}
    for pub, item, topic in s.query(L.Publication, L.ContentItem, L.Topic).outerjoin(
            L.ContentItem, L.ContentItem.id == L.Publication.content_item_id).outerjoin(
            L.Topic, L.Topic.id == L.ContentItem.topic_id).filter(L.Publication.id.in_(list(pub_ids))):
        name = (item.title if item is not None and item.title else None) or (topic.title if topic is not None else None) or pub.url
        out[pub.id] = (name, topic.slug if topic is not None else None, pub.url)
    return out


@detector("comment.unanswered", "comment.reply_ready", "comment.flagged")
def comments(ctx: Ctx) -> Iterable[Item]:
    from db import ledger as L
    with ctx.sf() as s:
        rows = s.query(L.Comment).filter(L.Comment.author_is_me.is_(False),
                                         L.Comment.status.in_(["new", "seen", "flagged"])).all()
        names = _post_names(s, L, {c.publication_id for c in rows})
    new = defaultdict(list)
    for c in rows:
        name, slug, url = names.get(c.publication_id, ("a post", None, None))
        if c.reply_draft and c.status != "replied":
            yield Item("comment.reply_ready", str(c.id), f"Post the drafted reply to {c.author_name or 'a comment'}",
                       f"On {name}: \"{(c.text or '')[:120]}\". A reply is drafted and not posted.",
                       "Read the draft in Comments and post it (or change it).", "you", project=slug, platform=c.platform,
                       priority=2, since=iso(c.first_seen_at), href=f"/studio/comments?post={c.publication_id}")
        elif c.status == "flagged":
            yield Item("comment.flagged", str(c.id), f"Flagged comment from {c.author_name or 'someone'}",
                       f"On {name}: \"{(c.text or '')[:120]}\"", "Decide what to do with it.", "you", project=slug,
                       platform=c.platform, priority=2, since=iso(c.first_seen_at), href=f"/studio/comments?post={c.publication_id}")
        elif c.status == "new":
            new[c.publication_id].append(c)
    for pid, cs in new.items():
        name, slug, url = names.get(pid, ("a post", None, None))
        first = min((as_time(c.first_seen_at) for c in cs if c.first_seen_at), default=None)
        who = ", ".join(dict.fromkeys(c.author_name or "someone" for c in cs))
        old = first is not None and ctx.now - first > dt.timedelta(days=2)
        yield Item("comment.unanswered", str(pid), f"{len(cs)} new comment{'s' if len(cs) != 1 else ''} on {name}",
                   f"From {who}; not answered or marked yet.",
                   "Draft a reply to each (Comments, Draft), then you post them; or mark them seen.", "agent_then_you",
                   project=slug, platform=cs[0].platform, priority=1 if old else 2, since=iso(first), count=len(cs),
                   href=f"/studio/comments?post={pid}", detail={"url": url})


@detector("insights.numbers_stale")
def numbers(ctx: Ctx) -> Iterable[Item]:
    from db import ledger as L
    m = ctx.cfg.get("metrics") or {}
    read = set(m.get("platforms") or [])
    manual = {p for p, v in (m.get("read_method") or {}).items() if v == "manual"}
    young = ctx.now - dt.timedelta(days=int(m.get("max_age_days", 120)))
    stale = ctx.now - dt.timedelta(days=float(ctx.conf.get("numbers_stale_days", 3)))
    with ctx.sf() as s:
        last = dict(s.query(L.MetricSnapshot.publication_id, func.max(L.MetricSnapshot.captured_at))
                    .group_by(L.MetricSnapshot.publication_id).all())
        pubs = s.query(L.Publication).filter(L.Publication.published_at.isnot(None)).all()
    per = defaultdict(list)
    for p in pubs:
        if p.platform not in read or p.platform in manual or as_time(p.published_at) < young:
            continue
        t = as_time(last.get(p.id))
        if t is None or t < stale:
            per[p.platform].append(t)
    for plat, ts in per.items():
        never = sum(1 for t in ts if t is None)
        oldest = min((t for t in ts if t), default=None)
        yield Item("insights.numbers_stale", plat, f"Read the numbers of {len(ts)} {plat} post{'s' if len(ts) != 1 else ''}",
                   (f"{never} never read" if never else "") + (", " if never and oldest else "")
                   + (f"oldest reading from {oldest.date().isoformat()}" if oldest else "") + ".",
                   "Run Update, Numbers (reads through the API).", "agent", platform=plat,
                   priority=3, since=iso(oldest), count=len(ts), href="/studio/insights", fp=str(len(ts)))


@detector("checks.stale")
def checks(ctx: Ctx) -> Iterable[Item]:
    from db import ledger as L
    hours = float(ctx.conf.get("checks_stale_hours", 24))
    with ctx.sf() as s:
        last = dict(s.query(L.AuditEvent.action, func.max(L.AuditEvent.at)).filter(L.AuditEvent.action.in_(list(CHECKS)))
                    .group_by(L.AuditEvent.action).all())
    for action, (step, label) in CHECKS.items():
        t = as_time(last.get(action))
        if t is None or ctx.now - t > dt.timedelta(hours=hours):
            yield Item("checks.stale", step, f"Check again: {label.lower()}",
                       f"Last done {t.date().isoformat() if t else 'never'}.",
                       f"Run Update ({step}) from the top bar; it uses the browser worker one check at a time.", "agent",
                       priority=3, since=iso(t), href="/studio/logs", fp=step)


@detector("insights.advice_stale")
def advice(ctx: Ctx) -> Iterable[Item]:
    f = ctx.home / "insights" / "advice-latest.json"
    days = float(ctx.conf.get("advice_stale_days", 7))
    t = dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc) if f.exists() else None
    if t is None or ctx.now - t > dt.timedelta(days=days):
        yield Item("insights.advice_stale", "latest", "Ask for new advice on the numbers",
                   f"The last advice is from {t.date().isoformat() if t else 'never'}.",
                   "Run Insights, Advice (local model); you read it.", "agent", priority=3, since=iso(t),
                   href="/studio/insights", fp="advice")
