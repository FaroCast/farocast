"""The work queue's one table (core/workqueue): items added by hand, and the state of every item.

Detected items (an unsent draft, a failed post, an unanswered comment) come from state Farocast already keeps, so a row
here exists only once someone claimed, finished, skipped or snoozed one, or added an item by hand.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, Optional

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin

WORK_STATES = ("open", "done", "skipped", "snoozed")


class WorkItem(Base, TimestampMixin):
    __tablename__ = "work_items"

    id: Mapped[str] = mapped_column(String(300), primary_key=True)   # <kind>:<key>, the same each time it is found
    manual: Mapped[bool] = mapped_column(Boolean, default=False)
    state: Mapped[str] = mapped_column(String(16), default="open", index=True)   # open, done, skipped, snoozed
    claimed_by: Mapped[Optional[str]] = mapped_column(String(120))
    lease_until: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
    snooze_until: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
    fingerprint: Mapped[Optional[str]] = mapped_column(String(64))    # what the detector saw when it was ended
    reason: Mapped[Optional[str]] = mapped_column(Text)
    ended_by: Mapped[Optional[str]] = mapped_column(String(120))
    ended_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
    # a manual item's own fields: kind, title, why, next, owner, project, priority, href
    kind: Mapped[Optional[str]] = mapped_column(String(64))
    priority: Mapped[Optional[int]] = mapped_column(Integer)
    data: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)


QUEUE_TABLES = [WorkItem]
