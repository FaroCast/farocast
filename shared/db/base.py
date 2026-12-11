"""One declarative Base shared by every service's models, so Alembic
(database/migrations/env.py) sees one coherent metadata across the whole
system-of-record Postgres instance. Each service still only queries its
own tables at runtime — this is a migrations-authoring convenience, not a
runtime cross-service data-access path.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


def new_uuid() -> uuid.UUID:
    return uuid.uuid4()
