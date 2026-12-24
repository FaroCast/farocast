"""Tables of guest profiles and of graphs imported from another Farocast.

A guest is a person who appears in the owner's shows and clips. Like the writer graph, every fact has a source and a
status, and the owner decides: what the clip log states (an appearance) comes in confirmed, what is read from transcripts
or posts (quotes, topics, links) comes in proposed. Links are the person's own public pages as found in a source or typed
by the owner, never guessed. A guest is shared with nobody until the owner adds readers.

An imported graph is kept in its own rows under its own name and is never merged into the owner's graphs; a search
across graphs tags every answer with the graph it came from.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import List, Optional

from sqlalchemy import JSON, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, new_uuid

GUEST_FACT_KINDS = ("topic", "quote", "appearance", "link")
GUEST_STATUSES = ("proposed", "confirmed", "rejected")


class GuestProfile(Base, TimestampMixin):
    __tablename__ = "guest_profiles"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    key: Mapped[str] = mapped_column(String(160), unique=True)  # the name, lower case with hyphens: one row per person
    name: Mapped[str] = mapped_column(String(300))
    aliases: Mapped[List[str]] = mapped_column(JSON, default=list)  # other spellings and the short name used in transcripts
    note: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="proposed", index=True)
    readers: Mapped[List[str]] = mapped_column(JSON, default=list)  # empty: the owner only; "*": anyone the export goes to
    source: Mapped[str] = mapped_column(String(512), default="you")
    added_by: Mapped[str] = mapped_column(String(64), default="studio")
    decided_by: Mapped[Optional[str]] = mapped_column(String(64))
    decided_at: Mapped[Optional[dt.datetime]] = mapped_column()


class GuestFact(Base, TimestampMixin):
    __tablename__ = "guest_facts"
    __table_args__ = (UniqueConstraint("guest_id", "key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    guest_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("guest_profiles.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(64))  # hash of kind, value and reference: the same fact is stored once
    kind: Mapped[str] = mapped_column(String(16), index=True)  # topic, quote, appearance, link
    value: Mapped[str] = mapped_column(Text)
    url: Mapped[Optional[str]] = mapped_column(String(1024))
    ref: Mapped[Optional[str]] = mapped_column(String(255))  # clip:<clip_id> or publication:<id>, for performance
    at: Mapped[Optional[str]] = mapped_column(String(64))  # where in the recording, as the source writes it
    source: Mapped[str] = mapped_column(String(512))
    note: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="proposed", index=True)
    added_by: Mapped[str] = mapped_column(String(64), default="studio")
    decided_by: Mapped[Optional[str]] = mapped_column(String(64))
    decided_at: Mapped[Optional[dt.datetime]] = mapped_column()


class ImportedGraph(Base, TimestampMixin):
    """Another Farocast's export, kept whole under its own name."""

    __tablename__ = "imported_graphs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(String(255))
    source_instance: Mapped[Optional[str]] = mapped_column(String(255))  # fc:exportedBy of the file
    source_name: Mapped[Optional[str]] = mapped_column(String(255))
    exported_at: Mapped[Optional[str]] = mapped_column(String(40))
    nodes: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # the file as it came


class ImportedNode(Base):
    """One node of an imported graph, flattened for the search; `props` holds the node as it came."""

    __tablename__ = "imported_nodes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("imported_graphs.id", ondelete="CASCADE"), index=True)
    subgraph: Mapped[Optional[str]] = mapped_column(String(512))
    node_id: Mapped[str] = mapped_column(String(512))
    types: Mapped[List[str]] = mapped_column(JSON, default=list)
    label: Mapped[Optional[str]] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text, default="")
    props: Mapped[dict] = mapped_column(JSON, default=dict)


GUEST_TABLES = [GuestProfile, GuestFact, ImportedGraph, ImportedNode]
