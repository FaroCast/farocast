"""Async engine/session factory, shared by every service. Each service
calls make_session_factory(settings.database_url) once at startup and
exposes get_db as its FastAPI dependency (see fastapi-templates skill's
core/database.py shape).
"""

from __future__ import annotations

from typing import AsyncIterator, Callable

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker


def make_session_factory(database_url: str) -> async_sessionmaker[AsyncSession]:
    # DATABASE_URL is postgresql://...; async SQLAlchemy needs the asyncpg driver.
    async_url = database_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(async_url, pool_pre_ping=True)
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def make_get_db(session_factory: async_sessionmaker[AsyncSession]) -> Callable[[], AsyncIterator[AsyncSession]]:
    async def get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    return get_db


def make_sync_session_factory(database_url: str) -> sessionmaker[Session]:
    """For Celery workers: Celery 5.4's task protocol is synchronous, so
    pipeline tasks use a plain sync session (psycopg3) rather than running
    an event loop per task. Mirrors database/migrations/env.py's own
    `+psycopg` rewrite for the same reason."""
    sync_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(sync_url, pool_pre_ping=True)
    return sessionmaker(engine, class_=Session, expire_on_commit=False)
