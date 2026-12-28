"""Approvals and posting, read from the ledger: schedule entries, publish runs, content items and publications."""
from __future__ import annotations

import datetime as dt
from typing import Iterable

from workqueue.core import Ctx, Item, as_time, detector, iso


def _title(item, text: str) -> str:
    t = (item.title if item is not None and item.title else None) or (text[:80] if text else "A post")
    return t if len(t) <= 90 else t[:87] + "..."


@detector("post.approval", "post.overdue", "post.failed")
def schedule(ctx: Ctx) -> Iterable[Item]:
    from db import ledger as L
    hub = (ctx.cfg.get("studio") or {}).get("hub") or {}
    failed_days = int(hub.get("failed_days", 14))
    overdue = dt.timedelta(minutes=int(ctx.conf.get("overdue_minutes", 30)))
    with ctx.sf() as s:
        rows = s.query(L.ScheduleEntry, L.ContentItem, L.Topic).outerjoin(L.ContentItem, L.ContentItem.id == L.ScheduleEntry.content_item_id) \
            .outerjoin(L.Topic, L.Topic.id == L.ContentItem.topic_id) \
            .filter(L.ScheduleEntry.status.in_(["planned", "queued", "failed"])).all()
    for e, item, topic in rows:
        text = str(((item.extra or {}).get("text") if item is not None else None) or "")
        title, slug = _title(item, text), (topic.slug if topic is not None else None)
        when = as_time(e.scheduled_for)
        if e.status == "planned":
            soon = when is not None and when - ctx.now <= dt.timedelta(hours=24)
            yield Item("post.approval", str(e.id), f"Approve the {e.platform} post: {title}",
                       "It waits for your approval" + (f"; it is set for {iso(when)[:16].replace('T', ' ')} UTC." if when else "."),
                       "Read it in Approvals, then approve, change or cancel it.", "you", project=slug, platform=e.platform,
                       priority=1 if soon else 2, since=iso(e.created_at), href="/studio/approvals")
        elif e.status == "queued" and when is not None and ctx.now - when > overdue:
            yield Item("post.overdue", str(e.id), f"Approved {e.platform} post did not go out: {title}",
                       f"It was approved for {iso(when)[:16].replace('T', ' ')} UTC and has not been posted.",
                       "Find out why the scheduler did not take it (Runs, Logs) and fix that; it stays approved.", "agent",
                       project=slug, platform=e.platform, priority=1, since=iso(when), href="/studio/logs")
        elif e.status == "failed" and e.updated_at and ctx.now - as_time(e.updated_at) < dt.timedelta(days=failed_days):
            yield Item("post.failed", str(e.id), f"{e.platform} post failed: {title}", (e.error or "The run stopped.")[:300],
                       "Read the run's steps and the doctor's advice, fix the cause, then press publish again.",
                       "agent_then_you", project=slug, platform=e.platform, priority=1, since=iso(e.updated_at),
                       href="/studio/approvals", fp=str(e.error or ""))


@detector("post.approved_unscheduled")
def approved_items(ctx: Ctx) -> Iterable[Item]:
    from db import ledger as L
    with ctx.sf() as s:
        busy = {r[0] for r in s.query(L.ScheduleEntry.content_item_id).filter(
            L.ScheduleEntry.status.in_(["planned", "queued", "posted"])) if r[0]}
        live = {r[0] for r in s.query(L.Publication.content_item_id) if r[0]}
        rows = s.query(L.ContentItem, L.Topic).join(L.Topic, L.Topic.id == L.ContentItem.topic_id) \
            .filter(L.ContentItem.status == "approved").all()
    for item, topic in rows:
        if item.id in busy or item.id in live:
            continue
        yield Item("post.approved_unscheduled", str(item.id), f"Schedule the approved {item.platform} post of {topic.title or topic.slug}",
                   f"{item.source_path or 'The post'} is marked approved but has no time and is not live.",
                   "Pick a slot after its article is live and send it to Approvals with that time.", "agent_then_you",
                   project=topic.slug, platform=item.platform, priority=3, since=iso(item.updated_at),
                   href=f"/studio/project?slug={topic.slug}", detail={"path": item.source_path})


@detector("run.stuck")
def stuck_runs(ctx: Ctx) -> Iterable[Item]:
    from db import ledger as L
    cut = ctx.now - dt.timedelta(minutes=int(ctx.conf.get("stuck_minutes", 30)))
    with ctx.sf() as s:
        rows = s.query(L.PublishRun).filter(L.PublishRun.status == "running").all()
    for r in rows:
        if as_time(r.started_at) < cut:
            yield Item("run.stuck", str(r.id), f"{r.platform} publish run has been running since {iso(r.started_at)[:16].replace('T', ' ')}",
                       f"It is at step {r.current_step or 'unknown'} and has not ended.",
                       "Look at its steps and the browser worker, then stop it; the entry stays as it was.", "agent",
                       platform=r.platform, priority=1, since=iso(r.started_at), href=f"/studio/run?id={r.id}")
