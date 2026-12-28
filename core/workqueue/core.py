"""What a work item is, what a detector gets to read, and the list of detectors.

A detector is a small function `fn(ctx) -> Iterable[Item]` that reads state Farocast already keeps and says what work
is left. It never writes. Register one with `@detector("<kind>", ...)`; detectors/ holds them, by where they read.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import pathlib
from typing import Any, Callable, Dict, Iterable, List, Optional

OWNERS = {"agent": "An agent can do it", "agent_then_you": "An agent prepares it, you approve", "you": "Only you"}


@dataclasses.dataclass
class Item:
    kind: str                      # e.g. project.derivative_missing
    key: str                       # stable within the kind, e.g. <slug>:<platform>
    title: str
    why: str
    next: str                      # the next step, in words
    owner: str                     # agent, agent_then_you, you
    project: Optional[str] = None
    priority: int = 2              # 1 now, 2 soon, 3 when there is time
    since: Optional[str] = None    # ISO time or date the work became pending
    href: Optional[str] = None     # the Studio page where it is done
    tool: Optional[str] = None     # the chief tool that does it, where one exists
    platform: Optional[str] = None
    count: int = 1                 # how many things this item stands for (clips of a show, comments on a post)
    detail: Dict[str, Any] = dataclasses.field(default_factory=dict)
    fp: Optional[str] = None       # what the detector sees; a skip holds until it changes. Default: why and count

    @property
    def id(self) -> str:
        return f"{self.kind}:{self.key}"

    def fingerprint(self) -> str:
        raw = self.fp if self.fp is not None else json.dumps([self.why, self.count], ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


class Ctx:
    """What detectors read: the settings, the database, the workspace folder and the time. Expensive reads (the project
    scan) are made once per collection and only when a detector asks."""

    def __init__(self, cfg: Dict[str, Any], sf: Callable, root: Optional[pathlib.Path], now: Optional[dt.datetime] = None,
                 home: Optional[pathlib.Path] = None, projects: Optional[List[Dict[str, Any]]] = None):
        self.cfg, self.sf, self.root = cfg, sf, root
        self.now = now or dt.datetime.now(dt.timezone.utc)
        if home is None:
            import cf_config
            home = cf_config.cf_home()
        self.home = pathlib.Path(home)
        self._projects = projects

    @property
    def conf(self) -> Dict[str, Any]:
        """work_queue settings, the workspace's own on top of the app's."""
        mine = dict(self.cfg.get("work_queue") or {})
        ws = (self.cfg.get("workspace_settings") or {}).get("work_queue") or {}
        return {**mine, **ws}

    @property
    def projects(self) -> List[Dict[str, Any]]:
        if self._projects is None:
            self._projects = scan_projects(self.cfg) if self.root else []
        return self._projects

    def on(self, section: str) -> bool:
        """Is the optional part of this settings section turned on (clips, video, agents, chief)?"""
        return bool((self.cfg.get(section) or {}).get("enabled"))

    def today(self) -> str:
        return self.now.date().isoformat()

    def days_since(self, when: Any) -> Optional[float]:
        t = as_time(when)
        return None if t is None else round((self.now - t).total_seconds() / 86400, 1)


def scan_projects(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every project with its posts, as the Projects page reads them (studio_api/library.py)."""
    from studio_api import library
    return [library.scan_topic(d, cfg, full=True, parent=par) for d, par in library.project_dirs(cfg)]


def as_time(v: Any) -> Optional[dt.datetime]:
    """A datetime in UTC from a datetime, an ISO string or a date; SQLite gives times without a zone, stored as UTC."""
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        t = v
    elif isinstance(v, dt.date):
        t = dt.datetime(v.year, v.month, v.day)
    else:
        try:
            t = dt.datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def iso(v: Any) -> Optional[str]:
    t = as_time(v)
    return t.isoformat() if t else None


Detector = Callable[[Ctx], Iterable[Item]]
DETECTORS: List[Dict[str, Any]] = []


def detector(*kinds: str):
    """Register a detector for the kinds it can find."""
    def wrap(fn: Detector) -> Detector:
        DETECTORS.append({"name": f"{fn.__module__.rsplit('.', 1)[-1]}.{fn.__name__}", "kinds": kinds, "fn": fn})
        return fn
    return wrap
