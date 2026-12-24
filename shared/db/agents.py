"""Tables of the agent team: who the agents are, the signed log of what they did, and the jobs they ran.

Private keys are never in here; they are files in the data folder (core/team/keys.py).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import JSON, Float, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, new_uuid


class TeamAgent(Base, TimestampMixin):
    """One identity of one agent. A new key means a new row; the old row stays as `replaced`."""

    __tablename__ = "team_agents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    did: Mapped[str] = mapped_column(String(128), unique=True)
    role: Mapped[str] = mapped_column(String(128))
    version: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active, replaced, retired
    parent_did: Mapped[Optional[str]] = mapped_column(String(128))
    replaces_did: Mapped[Optional[str]] = mapped_column(String(128))
    card: Mapped[Dict[str, Any]] = mapped_column(JSON)
    credential: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON)


class TeamLog(Base):
    """Hash-chained, signed entries. Texts are not kept here, only their hashes."""

    __tablename__ = "team_log"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    at: Mapped[str] = mapped_column(String(40))  # kept as text: it is part of what is signed
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    did: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(64))
    subject: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    data: Mapped[Dict[str, Any]] = mapped_column(JSON)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
    signature: Mapped[str] = mapped_column(String(128))


class TeamJob(Base, TimestampMixin):
    __tablename__ = "team_jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    recipe: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(255))
    request: Mapped[Dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="waiting", index=True)
    # waiting, running, needs_you (finished, a person decides), failed, stopped
    plan: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list)
    error: Mapped[Optional[str]] = mapped_column(Text)
    folder: Mapped[Optional[str]] = mapped_column(String(512))
    ended_at: Mapped[Optional[dt.datetime]] = mapped_column()


class TeamStep(Base, TimestampMixin):
    __tablename__ = "team_steps"
    __table_args__ = (UniqueConstraint("job_id", "n"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("team_jobs.id", ondelete="CASCADE"), index=True)
    n: Mapped[int] = mapped_column(Integer)
    agent_id: Mapped[str] = mapped_column(String(64))
    did: Mapped[str] = mapped_column(String(128))
    task: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="running")  # running, ok, failed, skipped
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    model: Mapped[Optional[str]] = mapped_column(String(128))
    seconds: Mapped[Optional[float]] = mapped_column(Float)
    output: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON)
    error: Mapped[Optional[str]] = mapped_column(Text)


class TeamConsent(Base, TimestampMixin):
    """A person's yes to the use of their voice or face. Without one the video producer hands nothing over."""

    __tablename__ = "team_consents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    person: Mapped[str] = mapped_column(String(128), index=True)
    use: Mapped[str] = mapped_column(String(16))  # voice, face
    given_by: Mapped[str] = mapped_column(String(128))  # the person, or who may speak for them
    given_on: Mapped[str] = mapped_column(String(10))
    proof: Mapped[str] = mapped_column(Text)  # where the written or recorded yes is kept
    limits: Mapped[Optional[str]] = mapped_column(Text)
    withdrawn_on: Mapped[Optional[str]] = mapped_column(String(10))


AGENT_TABLES = [TeamAgent, TeamLog, TeamJob, TeamStep, TeamConsent]
