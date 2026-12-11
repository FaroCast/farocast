"""Publish one short post through the browser worker, checked first by code and by a local model.

Steps: house-rule lint (code) -> local-model review (spelling, stray characters, rule breaks) -> dry run in the
browser -> live post only with an approval -> ledger rows (item, schedule, publication) and audit events.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from agent.runtime import chat_json, session_factory, settings, worker  # noqa: E402
from content_lint import lint_text, load_config  # noqa: E402
from db import ledger  # noqa: E402

REVIEW_SYSTEM = """You review a short social post before it is published. Report only real problems:
misspelt words, stray or doubled characters, broken words, a missing space, text cut off, an emoji, an em dash.
Ellipses (...) are the author's own style and are fine. Do not rewrite for taste.
Answer with JSON only: {"ok": true|false, "issues": ["..."], "corrected": "<text with only those fixes>"}"""


def now():
    return dt.datetime.now(dt.timezone.utc)


def audit(db, actor, action, entity_type, entity_id=None, after=None, note=None):
    db.add(ledger.AuditEvent(actor=actor, action=action, entity_type=entity_type,
                             entity_id=str(entity_id) if entity_id else None, after=after, note=note))


def run(text: str, platform: str, approved_by: str | None, general: bool, topic_slug: str, live: bool,
        entry_id: str | None = None) -> dict:
    """entry_id: publish an entry already in the queue (Studio, scheduler) instead of creating a new one."""
    cfg = settings()
    root = pathlib.Path(cfg["workspace"]["root"]).expanduser()
    findings = [f for f in lint_text(text, platform, load_config(root), general=general) if f.severity == "error"]
    if findings:
        return {"stage": "lint", "ok": False, "findings": [f.message for f in findings]}

    review = chat_json("lint_rewrite", REVIEW_SYSTEM, text, cfg)
    if not review.get("ok", False):
        return {"stage": "model_review", "ok": False, "review": review}

    dry = worker(f"{platform}.dry_run", {"text": text}, cfg)
    if not (dry.get("ok") and dry["result"].get("verified")):
        return {"stage": "dry_run", "ok": False, "dry_run": dry}

    Session = session_factory(cfg)
    with Session() as db:
        entry = None
        if entry_id:
            import uuid
            entry = db.get(ledger.ScheduleEntry, uuid.UUID(entry_id))
            item = db.get(ledger.ContentItem, entry.content_item_id)
        else:
            topic = db.query(ledger.Topic).filter_by(slug=topic_slug).first() or ledger.Topic(slug=topic_slug, title=topic_slug, status="published")
            db.add(topic); db.flush()
            item = ledger.ContentItem(topic_id=topic.id, platform=platform, kind="post", status="approved" if approved_by else "draft",
                                      body_sha256=hashlib.sha256(text.encode()).hexdigest(), extra={"text": text, "general": general})
            db.add(item); db.flush()
        audit(db, f"agent:review ({review.get('_model')})", "reviewed", "content_item", item.id, after=review)
        audit(db, "agent:publish", "dry_run", "content_item", item.id, after=dry["result"])
        if not live:
            db.commit()
            return {"stage": "dry_run", "ok": True, "review": review, "dry_run": dry["result"], "item": str(item.id)}
        if not approved_by:
            db.commit()
            return {"stage": "approval", "ok": False, "note": "live posting needs an approval"}
        if entry is None:
            entry = ledger.ScheduleEntry(content_item_id=item.id, platform=platform, scheduled_for=now(), method="live",
                                         status="queued", approved_by=approved_by, approved_at=now())
            db.add(entry); db.flush()
            audit(db, approved_by, "approved", "schedule_entry", entry.id)
        db.commit()
        res = worker(f"{platform}.post", {"text": text, "approved": True}, cfg)
        if not res.get("ok"):
            entry.status, entry.error = "failed", res.get("error")
            audit(db, "agent:publish", "post_failed", "schedule_entry", entry.id, note=res.get("error"))
            db.commit()
            return {"stage": "post", "ok": False, "error": res.get("error")}
        r = res["result"]
        entry.status, entry.live_url = "posted", r.get("url")
        item.status = "published"
        if r.get("url"):
            db.add(ledger.Publication(content_item_id=item.id, platform=platform, url=r["url"], published_at=now(),
                                      platform_post_id=r["url"].rstrip("/").split("/")[-1]))
        audit(db, "agent:publish", "posted", "schedule_entry", entry.id, after=r)
        db.commit()
        return {"stage": "post", "ok": True, "result": r, "review": review}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", required=True)
    ap.add_argument("--text", required=True)
    ap.add_argument("--general", action="store_true", help="standalone post, no article link needed")
    ap.add_argument("--topic", default="general-posts")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--approved-by", default=None)
    a = ap.parse_args()
    print(json.dumps(run(a.text, a.platform, a.approved_by, a.general, a.topic, a.live), indent=1, default=str))
