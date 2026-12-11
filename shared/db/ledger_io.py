"""CSV export of every ledger table, and import from an existing content folder.

The import reads the "topic folders" layout (one folder per topic,
`<platform>/posts/*.md` with YAML frontmatter, an `audit-catalogue-posts.csv` and a
`content-calendar.csv` at the root). Other users point it at their own folder; a missing
file is skipped, never invented.
"""

from __future__ import annotations

import os

import csv
import hashlib
import pathlib
import re
import uuid
from datetime import datetime, timezone
from typing import Dict, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .ledger import (
    AuditEvent,
    ContentItem,
    ContentStore,
    MetricSnapshot,
    Publication,
    PublishingSettings,
    ScheduleEntry,
    Topic,
)

LEDGER_TABLES = (ContentStore, Topic, ContentItem, ScheduleEntry, Publication, MetricSnapshot, AuditEvent, PublishingSettings)

# Catalogue platform label -> (platform key, platform folder, default kind)
PLATFORMS: Dict[str, tuple] = {
    "medium": ("medium", "medium", "article"),
    "substack": ("substack", "substack", "article"),
    "linkedin newsletter": ("linkedin_newsletter", "linkedin/newsletter", "newsletter"),
    "linkedin": ("linkedin", "linkedin", "post"),
    "twitter": ("x", "twitter", "post"),
    "x": ("x", "twitter", "post"),
    "facebook": ("facebook", "facebook", "post"),
    "instagram": ("instagram", "instagram", "post"),
    "tiktok": ("tiktok", "tiktok", "video"),
    "youtube": ("youtube", "youtube", "video"),
    "youtube shorts": ("youtube", "youtube", "short"),
    "youtube long-form": ("youtube", "youtube", "video"),
}

# Frontmatter keys that hold a post's own live URL, per platform, in order of preference.
# Derivative posts also carry the article URLs they point to (substack_url, medium_url), which
# must never be taken as the post's own URL.
OWN_URL_KEYS: Dict[str, tuple] = {
    "medium": ("medium_url", "canonical_url", "url"),
    "substack": ("substack_url", "url"),
    "linkedin_newsletter": ("linkedin_newsletter_url", "newsletter_url", "linkedin_url"),
    "linkedin": ("linkedin_post_url", "linkedin_url", "post_url"),
    "x": ("x_thread_url", "x_url", "twitter_url", "tweet_url", "thread_url"),
    "facebook": ("facebook_url", "post_url"),
    "instagram": ("instagram_url", "post_url"),
    "tiktok": ("tiktok_url",),
    "youtube": ("youtube_url", "video_url"),
}

_URL_KEYS = re.compile(r"^([a-z_]*url[a-z_]*)\s*:\s*[\"']?(https?://[^\s\"']+)", re.M)


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        import json

        return json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def export_table_csv(session: Session, model, path: pathlib.Path) -> int:
    """Write one table to CSV (UTF-8, LF line endings). Returns the row count."""
    cols = [c.name for c in model.__table__.columns]
    rows = session.execute(select(model)).scalars().all()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow([_cell(getattr(r, c)) for c in cols])
    return len(rows)


def export_all(session: Session, out_dir: pathlib.Path) -> Dict[str, int]:
    return {m.__tablename__: export_table_csv(session, m, out_dir / f"{m.__tablename__}.csv") for m in LEDGER_TABLES}


def audit(session: Session, actor: str, action: str, entity_type: str, entity_id=None, before=None, after=None, note=None):
    session.add(AuditEvent(actor=actor, action=action, entity_type=entity_type,
                           entity_id=str(entity_id) if entity_id else None, before=before, after=after, note=note))


def _frontmatter_urls(md: pathlib.Path) -> Dict[str, str]:
    text = md.read_text(encoding="utf-8", errors="ignore")
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    head = text[3:end] if end > 0 else ""
    return {k: v for k, v in _URL_KEYS.findall(head)}


_DATE_KEYS = re.compile(r"^(published_at|published|publish_date|date_published|date)\s*:\s*['\"]?(\d{4}-\d{2}-\d{2})", re.M)
_NAME_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})-")


def _published_date(md: Optional[pathlib.Path]):
    """Publish date from front matter (published_at, published, date ...) or the yyyy-mm-dd file-name prefix."""
    if md is None:
        return None
    text = md.read_text(encoding="utf-8", errors="ignore")
    head = text[3:text.find("\n---", 3)] if text.startswith("---") else ""
    found = {k: v for k, v in _DATE_KEYS.findall(head)}
    day = next((found[k] for k in ("published_at", "published", "publish_date", "date_published", "date") if k in found), None)
    if not day:
        m = _NAME_DATE.match(md.name)
        day = m.group(1) if m else None
    try:
        return datetime.strptime(day, "%Y-%m-%d").replace(hour=12, tzinfo=timezone.utc) if day else None
    except ValueError:
        return None


def _find_post(root: pathlib.Path, topic: str, folder: str, slug: str) -> Optional[pathlib.Path]:
    base = root / topic / folder / "posts"
    for cand in (base / f"{slug}.md", *sorted(base.glob(f"*{slug}*.md"))):
        if cand.is_file():
            return cand
    return None


def _topic(session: Session, slug: str, store: ContentStore, creator_id) -> Topic:
    t = session.execute(select(Topic).where(Topic.slug == slug, Topic.creator_id == creator_id)).scalar_one_or_none()
    if t is None:
        t = Topic(slug=slug, store_id=store.id, creator_id=creator_id, status="draft")
        session.add(t)
        session.flush()
    return t


def import_catalogue(session: Session, root: pathlib.Path, *, creator_id: Optional[uuid.UUID] = None,
                     actor: str = "importer") -> Dict[str, int]:
    """Import `audit-catalogue-posts.csv` under `root` into topics, content items and publications."""
    root = pathlib.Path(root)
    store = session.execute(select(ContentStore).where(ContentStore.uri == str(root))).scalar_one_or_none()
    if store is None:
        store = ContentStore(name=root.name, kind="git" if (root / ".git").exists() else "local", uri=str(root),
                             creator_id=creator_id)
        session.add(store)
        session.flush()
    counts = {"rows": 0, "items": 0, "publications": 0, "unknown_platform": 0, "missing_file": 0}
    cat = root / "audit-catalogue-posts.csv"
    if not cat.exists():
        return counts
    with cat.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            counts["rows"] += 1
            label = (row.get("Platform") or "").strip().lower()
            if label not in PLATFORMS:
                counts["unknown_platform"] += 1
                continue
            platform, folder, kind = PLATFORMS[label]
            topic = _topic(session, row["Topic"].strip(), store, creator_id)
            slug = (row.get("Post Slug") or "").strip()
            md = _find_post(root, topic.slug, folder, slug) if slug else None
            if md is None:
                counts["missing_file"] += 1
            urls = _frontmatter_urls(md) if md else {}
            url_cell = (row.get("URL Recorded in MD") or "").strip()
            own = next((urls[k] for k in OWN_URL_KEYS.get(platform, ()) if k in urls), None)
            live_url = url_cell if url_cell.startswith("http") else own
            published = (row.get("PDF Present") or "").strip().lower() == "yes" and bool(live_url)
            # A file is matched by its path (the Library check gives it its real title later); a row with no file by its slug.
            same = (ContentItem.source_path == str(md.relative_to(root))) if md else \
                ((ContentItem.source_path.is_(None)) & (ContentItem.title == slug))
            exists = session.execute(select(ContentItem).where(
                ContentItem.topic_id == topic.id, ContentItem.platform == platform, same)).scalars().first()
            if exists:
                pub = session.execute(select(Publication).where(Publication.content_item_id == exists.id)).scalar_one_or_none()
                if pub is not None and pub.published_at is None:  # backfill dates on a re-scan
                    pub.published_at = _published_date(md)
                continue
            item = ContentItem(
                topic_id=topic.id, platform=platform, kind=kind, title=slug,
                status="published" if published else "draft",
                source_path=str(md.relative_to(root)) if md else None,
                body_sha256=hashlib.sha256(md.read_bytes()).hexdigest() if md else None,
                extra={"catalogue": row, "frontmatter_urls": urls},
            )
            session.add(item)
            session.flush()
            counts["items"] += 1
            if published and live_url:
                dup = session.execute(select(Publication).where(
                    Publication.platform == platform, Publication.url == live_url)).scalar_one_or_none()
                if dup is None:
                    session.add(Publication(content_item_id=item.id, platform=platform, url=live_url,
                                            published_at=_published_date(md)))
                    session.flush()
                    counts["publications"] += 1
    audit(session, actor, "import_catalogue", "content_store", store.id, after=counts)
    return counts


def import_calendar(session: Session, csv_path: pathlib.Path, *, actor: str = "importer") -> int:
    """Import `content-calendar.csv` rows (date, time_cet, platform, topic, post_file, link_target, status, live_url)."""
    from zoneinfo import ZoneInfo

    csv_path = pathlib.Path(csv_path)
    if not csv_path.exists():
        return 0
    n = 0
    with csv_path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if not row.get("date"):
                continue
            tz = ZoneInfo(os.environ.get("FAROCAST_TIMEZONE") or "UTC") if os.environ.get("FAROCAST_TIMEZONE") else \
                datetime.now().astimezone().tzinfo  # the calendar's times are local to whoever wrote it
            when = datetime.fromisoformat(f"{row['date']}T{row.get('time') or row.get('time_cet') or '09:00'}").replace(tzinfo=tz)
            status = (row.get("status") or "planned").strip().lower()
            session.add(ScheduleEntry(platform=row.get("platform") or "", scheduled_for=when.astimezone(timezone.utc),
                                      status=status if status in ("planned", "queued", "posted", "failed", "cancelled")
                                      else "planned", live_url=row.get("live_url") or None))
            n += 1
    audit(session, actor, "import_calendar", "schedule_entries", None, after={"rows": n, "file": str(csv_path)})
    return n


def iter_rows(session: Session, model) -> Iterable:
    return session.execute(select(model)).scalars()
