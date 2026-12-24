"""Publishing ledger: the whole record of a creator's content, from idea to metrics.

One SQL record replaces the spreadsheets a self-hosted creator keeps by hand (a content
calendar, a catalogue of posts, a changelog). Every table exports to CSV
(`shared/db/ledger_io.py`), so nothing is locked in.

Statuses are plain strings checked by constraints rather than Postgres enums, so a new
platform or status needs no enum migration and SQLite works for tests.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, new_uuid

ITEM_STATUSES = ("idea", "outline", "draft", "approved", "scheduled", "published", "shared", "withdrawn")
SCHEDULE_STATUSES = ("planned", "queued", "posted", "failed", "cancelled")
SCHEDULE_METHODS = ("native_scheduler", "live", "api", "manual")
STORE_KINDS = ("local", "git", "s3", "do_spaces", "minio")


def _in(column: str, values: tuple) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ContentStore(Base, TimestampMixin):
    """Where drafts, images and archives live: a local folder, a git repo or object storage."""

    __tablename__ = "content_stores"
    __table_args__ = (CheckConstraint(_in("kind", STORE_KINDS), name="ck_content_stores_kind"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    creator_id: Mapped[Optional[uuid.UUID]] = mapped_column(nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))
    uri: Mapped[str] = mapped_column(String(1024))
    options: Mapped[dict] = mapped_column(JSON, default=dict)


class Topic(Base, TimestampMixin):
    __tablename__ = "topics"
    __table_args__ = (UniqueConstraint("creator_id", "slug", name="uq_topics_creator_slug"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    creator_id: Mapped[Optional[uuid.UUID]] = mapped_column(nullable=True)
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("content_stores.id"), nullable=True)
    slug: Mapped[str] = mapped_column(String(300))
    title: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="idea")
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class ContentItem(Base, TimestampMixin):
    """One piece for one platform: an article, a newsletter edition, a post, a thread, a carousel."""

    __tablename__ = "content_items"
    __table_args__ = (CheckConstraint(_in("status", ITEM_STATUSES), name="ck_content_items_status"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    topic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(50))
    kind: Mapped[str] = mapped_column(String(50))
    title: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    source_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    body_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    link_target: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    day_offset: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    extra: Mapped[dict] = mapped_column(JSON, default=dict)


class ScheduleEntry(Base, TimestampMixin):
    __tablename__ = "schedule_entries"
    __table_args__ = (
        CheckConstraint(_in("status", SCHEDULE_STATUSES), name="ck_schedule_entries_status"),
        CheckConstraint(_in("method", SCHEDULE_METHODS), name="ck_schedule_entries_method"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    content_item_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("content_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    platform: Mapped[str] = mapped_column(String(50))
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    method: Mapped[str] = mapped_column(String(30), default="native_scheduler")
    status: Mapped[str] = mapped_column(String(20), default="planned")
    approved_by: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    live_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class Publication(Base, TimestampMixin):
    __tablename__ = "publications"
    __table_args__ = (UniqueConstraint("platform", "url", name="uq_publications_platform_url"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    content_item_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("content_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    platform: Mapped[str] = mapped_column(String(50))
    url: Mapped[str] = mapped_column(String(1024))
    platform_post_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    pdf_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)


class MetricSnapshot(Base):
    """Counters for one publication at one moment; a time series, never overwritten."""

    __tablename__ = "metric_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    publication_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("publications.id", ondelete="CASCADE"), index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    impressions: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    reactions: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    comments: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    reposts: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    shares: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    clicks: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    saves: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    followers_gained: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Plays or views, which video hosts count instead of impressions (added to older files by db/migrate.py).
    views: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(50), default="browser")  # api, browser or manual: the path that read it
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


class AuditEvent(Base):
    """Every action on the ledger: who did what to which record, with before and after."""

    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(100))
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    before: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    after: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class PublishingSettings(Base, TimestampMixin):
    """Per-creator day-0 article set and the cadence template that follows it."""

    __tablename__ = "publishing_settings"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    creator_id: Mapped[Optional[uuid.UUID]] = mapped_column(nullable=True, unique=True)
    day0_platforms: Mapped[list] = mapped_column(JSON, default=lambda: ["substack", "medium", "linkedin_newsletter"])
    day0_extra_posts: Mapped[list] = mapped_column(JSON, default=lambda: [{"platform": "x", "kind": "post", "link": "substack"}])
    cadence_template: Mapped[list] = mapped_column(JSON, default=list)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")


RUN_STATUSES = ("running", "ok", "failed", "stopped")


class PublishRun(Base):
    """One attempt to publish a schedule entry, step by step, so the UI can show where it is and where it stopped.

    `steps` is a list of {name, status, started_at, ended_at, ms, detail, log[], data}. Only one run per entry may be
    `running` at a time; that is the lock against double posting when the scheduler and a click meet.
    """

    __tablename__ = "publish_runs"
    __table_args__ = (CheckConstraint(_in("status", RUN_STATUSES), name="ck_publish_runs_status"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    schedule_entry_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("schedule_entries.id", ondelete="CASCADE"), index=True, nullable=True)
    platform: Mapped[str] = mapped_column(String(50))
    trigger: Mapped[str] = mapped_column(String(50), default="manual")  # manual, scheduler, cli
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    current_step: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    result: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


COMMENT_STATUSES = ("new", "seen", "replied", "ignored", "flagged")


class Comment(Base, TimestampMixin):
    """One comment or reply under a live post, read from the platform. The owner's own replies are kept too
    (`author_is_me`), so the inbox can show which threads are answered.

    `external_id` is the platform's comment id, or a stable hash of author, text and time when the page has none.
    A comment read again only updates `last_seen_at` (and `text` if it was edited); a status the owner set stays.
    """

    __tablename__ = "comments"
    __table_args__ = (
        UniqueConstraint("platform", "external_id", name="uq_comments_platform_external_id"),
        CheckConstraint(_in("status", COMMENT_STATUSES), name="ck_comments_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    publication_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("publications.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(50))
    external_id: Mapped[str] = mapped_column(String(255))
    url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    parent_external_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    author_name: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    author_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    author_is_me: Mapped[bool] = mapped_column(default=False)
    text: Mapped[str] = mapped_column(Text, default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)
    reply_draft: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reply_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    replied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


# ---------- the writer's graph: what the posts contain, proposed by the local model and confirmed by the owner ----------

KG_NODE_TYPES = ("topic", "post", "story", "theme", "entity", "claim", "source")
# A closed list: post covers topic, post tells story, post makes claim, claim rests on source, post mentions entity,
# post has theme, topic belongs to theme, post derived from post.
KG_EDGE_TYPES = ("covers", "tells", "makes", "rests_on", "mentions", "has_theme", "belongs_to", "derived_from")
KG_STATUSES = ("proposed", "confirmed", "rejected", "retired")
KG_VISIBILITY = ("private", "public")


class KgNode(Base, TimestampMixin):
    """One thing in the writer's graph. `key` is the normalised label, unique per type, so the same person or theme
    found in two posts is one node. Stories start private: the owner decides, and the decision and its date are kept."""

    __tablename__ = "kg_nodes"
    __table_args__ = (
        UniqueConstraint("type", "key", name="uq_kg_nodes_type_key"),
        CheckConstraint(_in("type", KG_NODE_TYPES), name="ck_kg_nodes_type"),
        CheckConstraint(_in("status", KG_STATUSES), name="ck_kg_nodes_status"),
        CheckConstraint(_in("visibility", KG_VISIBILITY), name="ck_kg_nodes_visibility"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    type: Mapped[str] = mapped_column(String(20), index=True)
    key: Mapped[str] = mapped_column(String(300))
    label: Mapped[str] = mapped_column(String(500))
    attrs: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="proposed", index=True)
    visibility: Mapped[str] = mapped_column(String(20), default="public")
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)


class KgEdge(Base, TimestampMixin):
    """A typed link between two nodes, with the quote from the post that shows it (checked against the post text)."""

    __tablename__ = "kg_edges"
    __table_args__ = (
        UniqueConstraint("type", "src_id", "dst_id", name="uq_kg_edges_type_src_dst"),
        CheckConstraint(_in("type", KG_EDGE_TYPES), name="ck_kg_edges_type"),
        CheckConstraint(_in("status", KG_STATUSES), name="ck_kg_edges_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_uuid)
    type: Mapped[str] = mapped_column(String(20), index=True)
    src_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("kg_nodes.id", ondelete="CASCADE"), index=True)
    dst_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("kg_nodes.id", ondelete="CASCADE"), index=True)
    evidence: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="proposed", index=True)
