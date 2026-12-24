"""Tables of the writer graph: named graphs, and facts in them with a source, a date and a status."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import List, Optional

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, new_uuid


class WriterGraph(Base, TimestampMixin):
    __tablename__ = "writer_graphs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(16), default="writer")  # writer, project, domain
    owner: Mapped[str] = mapped_column(String(64))  # the only one who may write to it
    readers: Mapped[List[str]] = mapped_column(JSON, default=list)  # agent ids, other owners, or "*"


class WriterFact(Base, TimestampMixin):
    __tablename__ = "writer_facts"
    __table_args__ = (UniqueConstraint("graph_id", "key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("writer_graphs.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(64))  # hash of predicate, value and platforms: the same fact is stored once
    subject: Mapped[str] = mapped_column(String(255), default="writer")
    predicate: Mapped[str] = mapped_column(String(32), index=True)  # see PREDICATES in core/team/writer.py
    value: Mapped[str] = mapped_column(Text)
    note: Mapped[Optional[str]] = mapped_column(Text)
    url: Mapped[Optional[str]] = mapped_column(String(1024))
    platforms: Mapped[List[str]] = mapped_column(JSON, default=list)  # empty means everywhere
    strength: Mapped[str] = mapped_column(String(8), default="info")  # must, prefer, info
    private: Mapped[bool] = mapped_column(default=False)  # shown to the owner only, never to an agent or another graph
    status: Mapped[str] = mapped_column(String(16), default="proposed", index=True)  # proposed, confirmed, rejected, replaced
    source: Mapped[str] = mapped_column(String(512))
    source_date: Mapped[Optional[str]] = mapped_column(String(10))
    added_by: Mapped[str] = mapped_column(String(64))
    decided_by: Mapped[Optional[str]] = mapped_column(String(64))
    decided_at: Mapped[Optional[dt.datetime]] = mapped_column()
    replaces: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)


WRITER_TABLES = [WriterGraph, WriterFact]
