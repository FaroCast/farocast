"""Tables of the library: what was found, where its files lie, and where it was used.

A finished clip is not copied here. Its row only points to the clip log (`clip_id`), and everything the log knows is read from there.
The full-text index is made in core/materials/search.py; it can be thrown away and built again at any time.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import JSON, BigInteger, DateTime, Float, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, new_uuid

KINDS = {"film_clip": "Film clip", "drama": "Drama scene", "song": "Song", "photo": "Photo", "recording": "Recording", "finished_clip": "Finished clip",
         "web_source": "Web source", "quote": "Quote", "document": "Document", "idea": "Idea"}
PERMISSIONS = {"own": "Yours", "free": "Free to use", "credit": "Free with credit", "granted": "Allowed", "excerpt": "Borrowed, no permission",
               "held": "Held", "no": "Not allowed", "unknown": "Not checked"}
BORROWED = ("credit", "excerpt", "granted")  # somebody else's: a credit line, when there is one, must be shown
OFF = ("held", "no")                         # agents never get these
PLACE_STATES = ("seen", "missing", "not_reachable")


class Material(Base, TimestampMixin):
    __tablename__ = "materials"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    key: Mapped[str] = mapped_column(String(160), unique=True)  # the id in import files and in the output of agents
    kind: Mapped[str] = mapped_column(String(16), index=True)
    clip_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("clips.id", ondelete="RESTRICT"), unique=True)
    title: Mapped[Optional[str]] = mapped_column(String(512))   # empty only for a linked clip
    people: Mapped[Optional[List[str]]] = mapped_column(JSON)
    show: Mapped[Optional[str]] = mapped_column(String(255))
    channel: Mapped[Optional[str]] = mapped_column(String(255))
    url: Mapped[Optional[str]] = mapped_column(String(1024))
    date: Mapped[Optional[str]] = mapped_column(String(64))
    credit: Mapped[Optional[str]] = mapped_column(Text)
    permission: Mapped[str] = mapped_column(String(16), default="unknown")
    permission_note: Mapped[Optional[str]] = mapped_column(Text)
    licence: Mapped[Optional[str]] = mapped_column(String(255))
    licence_proof: Mapped[Optional[str]] = mapped_column(String(1024))
    starts: Mapped[Optional[float]] = mapped_column(Float)
    ends: Mapped[Optional[float]] = mapped_column(Float)
    said: Mapped[Optional[str]] = mapped_column(Text)
    english: Mapped[Optional[str]] = mapped_column(Text)
    shows: Mapped[Optional[str]] = mapped_column(Text)
    language: Mapped[Optional[str]] = mapped_column(String(64))
    topics: Mapped[Optional[List[str]]] = mapped_column(JSON)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    private: Mapped[bool] = mapped_column(default=False)
    checked: Mapped[bool] = mapped_column(default=False)       # a person read it, so it may support a claim
    added_on: Mapped[str] = mapped_column(String(10))
    added_by: Mapped[str] = mapped_column(String(64))
    yours: Mapped[Optional[List[str]]] = mapped_column(JSON)   # fields a person changed by hand; an import leaves them alone
    extra: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON)


class MaterialPlace(Base, TimestampMixin):
    """One file of an item. Never removed: a file that is gone stays here as missing."""

    __tablename__ = "material_places"
    __table_args__ = (UniqueConstraint("root", "path", "material_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    material_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("materials.id", ondelete="RESTRICT"), index=True)
    root: Mapped[str] = mapped_column(String(32))              # name from library.roots
    path: Mapped[str] = mapped_column(String(1024), index=True)
    role: Mapped[str] = mapped_column(String(16), default="main")
    size: Mapped[Optional[int]] = mapped_column(BigInteger)
    sha256: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    state: Mapped[str] = mapped_column(String(16), default="not_reachable")
    seen_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))


class MaterialUse(Base, TimestampMixin):
    """Where an item was used: inside another item, or in a post, a video, a job."""

    __tablename__ = "material_uses"
    __table_args__ = (UniqueConstraint("material_id", "used_in"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    material_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("materials.id", ondelete="RESTRICT"), index=True)
    used_in: Mapped[str] = mapped_column(String(512))          # "item:<key>" for another item, else plain words
    link: Mapped[Optional[str]] = mapped_column(String(1024))
    used_on: Mapped[Optional[str]] = mapped_column(String(10))


MATERIAL_TABLES = [Material, MaterialPlace, MaterialUse]
