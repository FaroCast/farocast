"""Activity log and desktop notifications: one place to see what Farocast is doing, and a pop-up when it acts alone.

Every scheduled check, publish run, comment read and browser task appends one JSON line to
`$FAROCAST_HOME/logs/activity.jsonl` (the Studio API and the browser worker both write there). Read it with
`core/cf-activity` in a terminal (`-f` follows it live, `--now` says what runs right now and when the next
automatic check is due), on Studio > Logs, or through `GET /api/activity`.

Levels: `debug` lines (one per post read) go to the file only; `info`, `warn` and `error` lines can also raise a
desktop notification, as set under `notifications:` in config/defaults.yaml. A notification never blocks or breaks
the work that raised it: when `notify-send` (Linux) or `osascript` (macOS) is missing, it is skipped quietly.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
from typing import Any, Dict, List, Optional

LEVELS = {"debug": 10, "info": 20, "warn": 30, "error": 40}
_LOCK = threading.Lock()
# What the Studio API is doing right now (scheduled checks and their next due times); the worker reports its own.
STATE: Dict[str, Any] = {"job": None, "job_started": None, "next": {}}


def _settings() -> Dict[str, Any]:
    try:
        import cf_config  # on sys.path through agent.runtime
        return cf_config.load()
    except Exception:  # a broken settings file must never stop the log
        return {}


def log_path() -> pathlib.Path:
    try:
        import cf_config
        home = cf_config.cf_home()
    except Exception:
        home = pathlib.Path(os.environ.get("FAROCAST_HOME") or pathlib.Path.home() / ".local" / "share" / "farocast")
    return pathlib.Path(home).expanduser() / "logs" / "activity.jsonl"


def _rotate(p: pathlib.Path, max_mb: float) -> None:
    """Keep the file small: past max_mb it becomes activity.1.jsonl (the older copy is replaced)."""
    try:
        if p.exists() and p.stat().st_size > max_mb * 1024 * 1024:
            p.replace(p.with_name("activity.1.jsonl"))
    except OSError:
        pass


def desktop(title: str, body: str = "", level: str = "info") -> bool:
    """A pop-up on this computer. Returns False when the system has no way to show one."""
    try:
        if shutil.which("notify-send"):
            urgency = {"error": "critical", "warn": "normal"}.get(level, "low")
            subprocess.Popen(["notify-send", "-a", "Farocast", "-u", urgency, title, body[:300]],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        if sys.platform == "darwin" and shutil.which("osascript"):
            esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')  # noqa: E731
            subprocess.Popen(["osascript", "-e", f'display notification "{esc(body[:300])}" with title "Farocast" '
                              f'subtitle "{esc(title)}"'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    except Exception:
        pass
    return False


def emit(kind: str, title: str, detail: str = "", level: str = "info", source: str = "studio",
         data: Any = None, notify: Optional[bool] = None) -> Dict[str, Any]:
    """Record one event; raise a desktop notification when settings ask for it (or notify=True forces one).

    kind: what happened, dotted (scheduler.start, publish.step, metrics.done, comments.error ...).
    source: who did it: scheduler, studio (a click in Studio), publish, browser.
    """
    cfg = _settings()
    n = cfg.get("notifications") or {}
    row = {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "level": level, "source": source,
           "kind": kind, "title": title}
    if detail:
        row["detail"] = detail
    if data is not None:
        row["data"] = data
    p = log_path()
    try:
        with _LOCK:
            p.parent.mkdir(parents=True, exist_ok=True)
            _rotate(p, float(n.get("log_max_mb", 5)))
            with p.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    except OSError as exc:  # a full disk or a read-only folder: say so on the console, keep working
        print("activity log:", exc, flush=True)
    if notify is None:
        # one switch, off by default; when on, only what needs the writer: warnings, errors, a post or reply going out
        public_write = kind.endswith((".post", ".reply")) or kind == "publish.finished"
        notify = n.get("desktop") is True and (LEVELS.get(level, 20) >= LEVELS["warn"] or public_write)
    if notify:
        desktop(title, detail, level)
    return row


def recent(limit: int = 200, since: Optional[str] = None, min_level: str = "debug") -> List[Dict[str, Any]]:
    """The newest events first, from the current file and its rotated copy."""
    floor = LEVELS.get(min_level, 10)
    rows: List[Dict[str, Any]] = []
    p = log_path()
    for f in (p.with_name("activity.1.jsonl"), p):
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if since and r.get("at", "") <= since:
                continue
            if LEVELS.get(r.get("level", "info"), 20) >= floor:
                rows.append(r)
    return rows[::-1][:limit]


class job:
    """`with activity.job("metrics", "Reading post numbers"):` marks what the API is doing and logs start and end."""

    def __init__(self, name: str, title: str, source: str = "scheduler", detail: str = "", quiet: bool = False):
        # quiet: logged, but no pop-up unless it fails (for file-only work such as the library audit)
        self.name, self.title, self.source, self.detail, self.quiet = name, title, source, detail, quiet

    def __enter__(self):
        STATE.update(job=self.name, job_started=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
        emit(f"{self.name}.start", f"{self.title}: started", self.detail, source=self.source,
             notify=False if self.quiet else None)
        return self

    def done(self, detail: str = "", level: str = "info", data: Any = None):
        self._closed = True
        emit(f"{self.name}.done", f"{self.title}: finished", detail, level=level, source=self.source, data=data,
             notify=False if self.quiet and level == "info" else None)

    def __exit__(self, et, ev, tb):
        if et is not None:
            emit(f"{self.name}.error", f"{self.title}: failed", str(ev)[:300], level="error", source=self.source)
        elif not getattr(self, "_closed", False):
            self.done()
        STATE.update(job=None, job_started=None)
        return False
