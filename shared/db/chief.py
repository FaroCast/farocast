"""Tables of the chief agent (core/chief): your messages, its runs and every step of a run.

The full record of a run is also kept as files in its folder (plan.json, steps/NN.json, report.md), so a run can be
read without the app.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import JSON, Float, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, new_uuid


class ChiefRun(Base, TimestampMixin):
    """One request to the chief, from the first message to the report."""

    __tablename__ = "chief_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    request: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="waiting", index=True)
    # waiting, planning, running, asking (a question waits for you), needs_you (only you can do the next thing),
    # fix_first (QA found serious faults; they come before any approval), done, failed, stopped
    question: Mapped[Optional[str]] = mapped_column(Text)
    report: Mapped[Optional[str]] = mapped_column(Text)
    error: Mapped[Optional[str]] = mapped_column(Text)
    rounds: Mapped[int] = mapped_column(Integer, default=0)       # model decisions taken so far
    model: Mapped[Optional[str]] = mapped_column(String(128))
    folder: Mapped[Optional[str]] = mapped_column(String(512))
    ended_at: Mapped[Optional[dt.datetime]] = mapped_column()
    follows: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, index=True)   # the run this one follows on from (one conversation)
    doctor: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSON)     # what went wrong on the way and what to do: {code, say, step}


class ChiefStep(Base, TimestampMixin):
    """One tool call of a run, with what went in and a short account of what came out."""

    __tablename__ = "chief_steps"
    __table_args__ = (UniqueConstraint("run_id", "n"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chief_runs.id", ondelete="CASCADE"), index=True)
    n: Mapped[int] = mapped_column(Integer)
    round: Mapped[int] = mapped_column(Integer, default=1)
    tool: Mapped[str] = mapped_column(String(64))
    risk: Mapped[str] = mapped_column(String(16))
    args: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    why: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="waiting")  # waiting, running, ok, failed, stopped, skipped
    summary: Mapped[Optional[str]] = mapped_column(Text)
    files: Mapped[List[str]] = mapped_column(JSON, default=list)
    error_code: Mapped[Optional[str]] = mapped_column(String(64))
    detail: Mapped[Optional[str]] = mapped_column(Text)
    seconds: Mapped[Optional[float]] = mapped_column(Float)
    started_at: Mapped[Optional[dt.datetime]] = mapped_column()
    ended_at: Mapped[Optional[dt.datetime]] = mapped_column()
    job_id: Mapped[Optional[str]] = mapped_column(String(36))               # the team job the step ran, if any
    qa: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSON)        # QA's verdict on each text it made: {task, platform, verdict, serious, file}


class ChiefMessage(Base, TimestampMixin):
    """The conversation: what you said and what the chief said, in order."""

    __tablename__ = "chief_messages"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    run_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("chief_runs.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))   # you, chief
    kind: Mapped[str] = mapped_column(String(16))   # request, question, answer, report, note
    text: Mapped[str] = mapped_column(Text)


CHIEF_TABLES = [ChiefRun, ChiefStep, ChiefMessage]
