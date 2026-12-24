"""Tables of the clip log: clips and their versions, where and when each was posted, and what it reached at which age."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, Dict, Optional

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, new_uuid

PERMISSIONS = ("open", "yes", "no", "held")  # open: nobody has decided yet. Only yes lets a clip be posted.
CLAIMS = ("none", "claimed", "blocked")


class Clip(Base, TimestampMixin):
    __tablename__ = "clips"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    clip_id: Mapped[str] = mapped_column(String(160), unique=True)
    kind: Mapped[Optional[str]] = mapped_column(String(16), index=True)
    shape: Mapped[Optional[str]] = mapped_column(String(32))
    seconds: Mapped[Optional[float]] = mapped_column(Float)
    title: Mapped[Optional[str]] = mapped_column(String(512))
    second_line: Mapped[Optional[str]] = mapped_column(String(512))
    mood: Mapped[Optional[str]] = mapped_column(String(32))
    hook_type: Mapped[Optional[str]] = mapped_column(String(32))
    speaker: Mapped[Optional[str]] = mapped_column(String(128))
    language: Mapped[Optional[str]] = mapped_column(String(64))
    english_subtitles: Mapped[Optional[bool]] = mapped_column()
    show: Mapped[Optional[str]] = mapped_column(String(255))
    recorded: Mapped[Optional[str]] = mapped_column(String(64))
    place_in_recording: Mapped[Optional[str]] = mapped_column(Text)
    full_show: Mapped[Optional[str]] = mapped_column(String(1024))
    article_substack: Mapped[Optional[str]] = mapped_column(String(1024))
    article_medium: Mapped[Optional[str]] = mapped_column(String(1024))
    other_links: Mapped[Optional[str]] = mapped_column(Text)
    music: Mapped[Optional[str]] = mapped_column(String(255))
    music_starts_at: Mapped[Optional[float]] = mapped_column(Float)
    music_credit: Mapped[Optional[str]] = mapped_column(Text)
    first_words: Mapped[Optional[str]] = mapped_column(Text)
    question: Mapped[Optional[str]] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)
    film: Mapped[Optional[str]] = mapped_column(String(1024))
    cover: Mapped[Optional[str]] = mapped_column(String(1024))
    post_text: Mapped[Optional[str]] = mapped_column(String(1024))
    to_check: Mapped[Optional[str]] = mapped_column(Text)
    permission: Mapped[str] = mapped_column(String(8), default="open", index=True)
    condition: Mapped[Optional[str]] = mapped_column(Text)  # what a yes depends on, e.g. a link to the full episode
    permission_by: Mapped[Optional[str]] = mapped_column(String(64))  # set once a person decided in Farocast
    permission_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))


class ClipVersion(Base, TimestampMixin):
    """One finished film of a clip. New music or a new cut is a new version; the old row stays."""

    __tablename__ = "clip_versions"
    __table_args__ = (UniqueConstraint("clip_id", "version", "sha256"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    clip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clips.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    seconds: Mapped[Optional[float]] = mapped_column(Float)
    size_mb: Mapped[Optional[float]] = mapped_column(Float)
    film: Mapped[Optional[str]] = mapped_column(String(1024))
    music: Mapped[Optional[str]] = mapped_column(String(255))


class ClipPosting(Base, TimestampMixin):
    __tablename__ = "clip_postings"
    __table_args__ = (UniqueConstraint("platform", "link_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    clip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clips.id", ondelete="RESTRICT"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    platform: Mapped[str] = mapped_column(String(50), index=True)
    account: Mapped[str] = mapped_column(String(128))
    posted_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)  # the real time, in UTC
    link: Mapped[str] = mapped_column(String(1024))
    link_key: Mapped[str] = mapped_column(String(512))
    platform_id: Mapped[Optional[str]] = mapped_column(String(128))
    title_as_posted: Mapped[Optional[str]] = mapped_column(Text)
    article_link: Mapped[Optional[str]] = mapped_column(String(1024))
    status: Mapped[str] = mapped_column(String(16), default="posted")  # posted, taken_down
    claim: Mapped[str] = mapped_column(String(16), default="none")
    claim_by: Mapped[Optional[str]] = mapped_column(String(255))
    note: Mapped[Optional[str]] = mapped_column(Text)


class ClipReading(Base, TimestampMixin):
    """The numbers of one posting at one moment. Never overwritten."""

    __tablename__ = "clip_readings"
    __table_args__ = (UniqueConstraint("posting_id", "source", "read_on"), UniqueConstraint("posting_id", "slot"))

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    posting_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clip_postings.id", ondelete="CASCADE"), index=True)
    read_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    read_on: Mapped[str] = mapped_column(String(10))  # the day, so that the same file read twice adds nothing
    age_days: Mapped[float] = mapped_column(Float)
    slot: Mapped[Optional[int]] = mapped_column(Integer)  # 1, 3, 7, 28 or 90: which due reading this is; empty for extra ones
    source: Mapped[str] = mapped_column(String(64))
    views: Mapped[Optional[int]] = mapped_column(Integer)
    engaged_views: Mapped[Optional[int]] = mapped_column(Integer)
    reach: Mapped[Optional[int]] = mapped_column(Integer)
    cover_click_rate: Mapped[Optional[float]] = mapped_column(Float)
    avg_seconds: Mapped[Optional[float]] = mapped_column(Float)
    watched_share: Mapped[Optional[float]] = mapped_column(Float)
    skipped_3s: Mapped[Optional[float]] = mapped_column(Float)
    likes: Mapped[Optional[int]] = mapped_column(Integer)
    comments: Mapped[Optional[int]] = mapped_column(Integer)
    shares: Mapped[Optional[int]] = mapped_column(Integer)
    saves: Mapped[Optional[int]] = mapped_column(Integer)
    follows: Mapped[Optional[int]] = mapped_column(Integer)
    article_clicks: Mapped[Optional[int]] = mapped_column(Integer)
    raw: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON)


CLIP_TABLES = [Clip, ClipVersion, ClipPosting, ClipReading]
COUNTS = ("views", "engaged_views", "reach", "likes", "comments", "shares", "saves", "follows", "article_clicks")
SHARES = ("cover_click_rate", "avg_seconds", "watched_share", "skipped_3s")
