"""Adds columns that a newer Farocast expects and an older database file does not have yet.

SQLAlchemy creates missing tables and never touches an existing one. This fills that gap and nothing more: it only adds columns
that may be empty (or have a fixed default), never removes, renames or changes one, and copies the SQLite file before its
first change. Anything bigger belongs in a written migration.
"""

from __future__ import annotations

import datetime as dt
import pathlib
import sqlite3
from typing import Iterable, List, Optional

from sqlalchemy import inspect, text
from sqlalchemy.exc import OperationalError


class MigrationError(RuntimeError):
    pass


def missing_columns(engine, tables: Iterable) -> List:
    insp, out = inspect(engine), []
    names = set(insp.get_table_names())
    for t in tables:
        if t.name in names:
            have = {c["name"] for c in insp.get_columns(t.name)}
            out += [c for c in t.columns if c.name not in have]
    return out


def backup_sqlite(engine, folder: pathlib.Path) -> Optional[pathlib.Path]:
    """A complete copy through SQLite's own backup, checked before it counts. None for a database without a file."""
    src = engine.url.database
    if engine.url.get_backend_name() != "sqlite" or not src or src == ":memory:":
        return None
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{pathlib.Path(src).name}.before-columns-{dt.datetime.now():%Y%m%d-%H%M%S-%f}"
    a, b = sqlite3.connect(src), sqlite3.connect(dest)
    try:
        with b:
            a.backup(b)
        if b.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise MigrationError(f"the backup {dest} is not sound; nothing was changed")
    finally:
        a.close()
        b.close()
    dest.chmod(0o600)
    return dest


def add_missing_columns(engine, tables: Iterable, backup_dir: pathlib.Path) -> List[str]:
    """Returns the columns added, as table.column. Does nothing, and makes no backup, when none is missing."""
    todo = missing_columns(engine, tables)
    if not todo:
        return []
    bad = [f"{c.table.name}.{c.name}" for c in todo if not c.nullable and c.server_default is None]
    if bad:
        raise MigrationError("these columns may not be empty and need a written migration: " + ", ".join(bad))
    backup_sqlite(engine, pathlib.Path(backup_dir))
    q, done = engine.dialect.identifier_preparer.quote, []
    for c in todo:
        default = f" DEFAULT {c.server_default.arg.text}" if c.server_default is not None else ""
        sql = f"ALTER TABLE {q(c.table.name)} ADD COLUMN {q(c.name)} {c.type.compile(engine.dialect)}{default}{'' if c.nullable else ' NOT NULL'}"
        try:
            with engine.begin() as con:
                con.execute(text(sql))
        except OperationalError:
            if c.name in {x["name"] for x in inspect(engine).get_columns(c.table.name)}:
                continue  # another process added it in the meantime
            raise
        done.append(f"{c.table.name}.{c.name}")
    return done
