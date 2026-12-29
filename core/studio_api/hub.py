"""Home, notifications and the one-click update run.

`/api/home` gathers what the Home page shows: what waits on you, what is next, how the posts are doing (with the
numbers behind the charts) and which projects still have platforms to finish.
`/api/notifications` is the bell in the top bar: approvals, failures, new comments, posts going out soon and what the
last checks found. Read and dismissed ids are kept in `$FAROCAST_HOME/state/notifications.json`.
`/api/update/run` runs the three browser checks one after the other (what is live, comments, numbers), since they
share one Chrome tab group.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import threading
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


def _app():
    from studio_api import app as A  # late import: app imports this module
    return A


def _hub(c) -> Dict[str, Any]:
    return (c.get("studio") or {}).get("hub") or {}


def project_platforms(c) -> List[str]:
    """The platforms a finished project is expected to have (workspace setting first, then the default)."""
    ws = ((c.get("workspace_settings") or {}).get("publishing") or {}).get("project_platforms")
    enabled = [p for p, pc in (c.get("platforms") or {}).items() if pc.get("enabled")]
    return list(ws or _hub(c).get("project_platforms") or enabled)  # default: the platforms turned on in Settings


# ---------- notification read state ----------

def _state_file(c) -> pathlib.Path:
    import cf_config
    return cf_config.cf_home() / "state" / "notifications.json"


def _load_state(c) -> Dict[str, Any]:
    f = _state_file(c)
    try:
        return json.loads(f.read_text()) if f.exists() else {}
    except (OSError, ValueError):
        return {}


def _save_state(c, st: Dict[str, Any]) -> None:
    f = _state_file(c)
    f.parent.mkdir(parents=True, exist_ok=True)
    # keep the files small: only ids seen in the last few hundred notifications
    for k in ("read", "dismissed"):
        st[k] = (st.get(k) or [])[-int(_hub(c).get("remember_ids", 600)):]
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1))
    tmp.replace(f)


# ---------- notifications ----------

def _notifications(c) -> List[Dict[str, Any]]:
    A = _app()
    L = A.ledger
    now = A.now()
    h = _hub(c)
    out: List[Dict[str, Any]] = []
    with A.db() as s:
        entries = s.query(L.ScheduleEntry).all()
        for e in entries:
            item = s.get(L.ContentItem, e.content_item_id) if e.content_item_id else None
            text = ((item.extra or {}).get("text") if item else None) or ""
            title = (item.title if item and item.title else None) or (text[:90] if text else "A post")
            at = A.iso(e.updated_at or e.scheduled_for)
            if e.status == "planned":
                out.append({"id": f"approve:{e.id}", "kind": "approval", "at": at, "platform": e.platform,
                            "title": "Waiting for your approval", "detail": title, "text": text,
                            "when": A.iso(e.scheduled_for), "entry_id": str(e.id), "href": "/studio/approvals",
                            "sticky": True})
            elif e.status == "failed" and e.updated_at and now - e.updated_at < dt.timedelta(days=int(h.get("failed_days", 14))):
                out.append({"id": f"failed:{e.id}:{e.updated_at.isoformat()}", "kind": "failed", "at": at,
                            "platform": e.platform, "title": "A post did not go out", "detail": f"{title}. {e.error or ''}".strip(),
                            "entry_id": str(e.id), "href": "/studio/approvals", "sticky": True})
            elif e.status in ("queued", "scheduled") and e.scheduled_for and \
                    dt.timedelta(0) <= e.scheduled_for - now <= dt.timedelta(hours=int(h.get("upcoming_hours", 24))):
                out.append({"id": f"soon:{e.id}", "kind": "upcoming", "at": A.iso(e.scheduled_for), "platform": e.platform,
                            "title": "Goes out soon", "detail": title, "when": A.iso(e.scheduled_for),
                            "entry_id": str(e.id), "href": "/studio/calendar"})

        # new comments, one notification per post
        new = s.query(L.Comment).filter_by(status="new", author_is_me=False).all()
        by_post: Dict[Any, List] = defaultdict(list)
        for cm in new:
            by_post[cm.publication_id].append(cm)
        from studio_api.insights import _title
        for pid, cms in by_post.items():
            pub = s.get(L.Publication, pid) if pid else None
            item = s.get(L.ContentItem, pub.content_item_id) if pub and pub.content_item_id else None
            topic = s.get(L.Topic, item.topic_id) if item else None
            last = max((cm.first_seen_at for cm in cms if cm.first_seen_at), default=now)
            names = ", ".join(dict.fromkeys(cm.author_name or "Someone" for cm in cms))
            out.append({"id": f"comments:{pid}:{len(cms)}", "kind": "comment", "at": A.iso(last),
                        "platform": cms[0].platform,
                        "title": f"{len(cms)} new comment{'s' if len(cms) > 1 else ''} from {names}",
                        "detail": _title(item, topic, pub.url) if pub else "", "href": f"/studio/comments?post={pid}"})

    # what the last checks found
    try:
        from studio_api import sync
        latest = sync.sync_latest()
    except Exception:
        latest = None
    if latest:
        n_unmatched = sum(len(v) for v in (latest.get("unmatched") or {}).values())
        n_prop = len(latest.get("proposals") or [])
        if n_prop:
            out.append({"id": f"sync:{latest.get('at')}:p", "kind": "sync", "at": latest.get("at"),
                        "title": f"{n_prop} live link{'s' if n_prop > 1 else ''} can be added to your files",
                        "detail": "Found when Studio checked the platforms.", "href": "/studio/library#sync"})
        if n_unmatched:
            out.append({"id": f"sync:{latest.get('at')}:u", "kind": "info", "at": latest.get("at"),
                        "title": f"{n_unmatched} live posts have no file in your folder",
                        "detail": "Mostly older posts written straight on the platform.", "href": "/studio/library#sync"})
    for name, mod in (("numbers", "insights"), ("comments", "comments")):
        try:
            st = __import__(f"studio_api.{mod}", fromlist=["_STATE"])._STATE
        except Exception:
            continue
        if st.get("error") and st.get("ended"):
            out.append({"id": f"check:{name}:{st['ended']}", "kind": "failed", "at": st["ended"],
                        "title": f"Reading {name} stopped", "detail": str(st["error"])[:240], "href": "/studio/activity"})

    # reminders: projects with platforms still to do, recent first
    projects = _projects(c)
    want = project_platforms(c)
    open_projects = [p for p in projects if p.get("stage") in ("partly live", "live")]
    open_projects.sort(key=lambda p: p.get("last_date") or "", reverse=True)
    for p in open_projects[: int(h.get("reminders", 3))]:
        missing = [x for x in want if not (p.get("platforms", {}).get(x) or {}).get("live")]
        if missing:
            out.append({"id": f"todo:{p['slug']}:{','.join(missing)}", "kind": "reminder", "at": p.get("last_date"),
                        "title": f"{p.get('title') or p['slug']} is not on every platform yet",
                        "detail": "Still to do: " + ", ".join(missing), "platforms": missing,
                        "href": f"/studio/library/{p['slug']}"})
    out.sort(key=lambda x: (not x.get("sticky"), _neg_time(x.get("at"))))
    return out


_CACHE: Dict[str, Any] = {"at": 0.0, "projects": []}


def _projects(c) -> List[Dict[str, Any]]:
    """The project list, rescanned at most every `cache_seconds` (the bell polls; the folder changes slowly)."""
    import time
    if time.monotonic() - _CACHE["at"] > float(_hub(c).get("cache_seconds", 60)):
        try:
            from studio_api import library
            _CACHE["projects"] = library.library().get("projects", [])
        except Exception:
            _CACHE["projects"] = []
        _CACHE["at"] = time.monotonic()
    return _CACHE["projects"]


def _neg_time(iso: Optional[str]) -> float:
    try:
        return -dt.datetime.fromisoformat(str(iso)).timestamp()
    except (TypeError, ValueError):
        return 0.0


@router.get("/api/notifications")
def notifications():
    A = _app()
    c = A.cfg()
    st = _load_state(c)
    read, gone = set(st.get("read") or []), set(st.get("dismissed") or [])
    items = [dict(x, read=x["id"] in read) for x in _notifications(c) if x["id"] not in gone]
    return {"items": items, "unread": sum(1 for x in items if not x["read"]),
            "waiting": sum(1 for x in items if x["kind"] == "approval")}


class Ids(BaseModel):
    ids: List[str] = []
    dismiss: bool = False


@router.post("/api/notifications/read")
def notifications_read(body: Ids):
    A = _app()
    c = A.cfg()
    st = _load_state(c)
    key = "dismissed" if body.dismiss else "read"
    ids = body.ids or [x["id"] for x in _notifications(c)]
    st[key] = list(dict.fromkeys((st.get(key) or []) + ids))
    _save_state(c, st)
    return {"ok": True, key: len(ids)}


# ---------- the update run ----------

_RUN: Dict[str, Any] = {"running": False, "started": None, "ended": None, "steps": []}
STEPS = [("live", "What is live on each platform"), ("comments", "Comments"), ("numbers", "Numbers on your posts")]


def _update(only: Optional[List[str]] = None) -> None:
    from studio_api import comments, insights, sync
    A = _app()
    jobs = {"live": lambda: sync.run(None), "comments": lambda: comments.refresh_comments("studio:update"),
            "numbers": lambda: insights.refresh()}
    for step in _RUN["steps"]:
        if only and step["id"] not in only:
            step["state"] = "skipped"
            continue
        step.update(state="running", started=A.now().isoformat())
        try:
            jobs[step["id"]]()
            step["state"] = "done"
        except Exception as exc:  # the step's own status keeps the detail
            step.update(state="failed", error=str(exc)[:300])
        step["ended"] = A.now().isoformat()
    _RUN.update(running=False, ended=A.now().isoformat())
    with A.db() as s:
        s.add(A.ledger.AuditEvent(actor="studio:update", action="update_run", entity_type="studio", entity_id="update",
                                  after={"steps": [{k: x.get(k) for k in ("id", "state", "error")} for x in _RUN["steps"]]}))
        s.commit()


@router.post("/api/update/run")
def update_run(only: Optional[str] = None):
    if _RUN["running"]:
        return {"started": False, "state": _RUN}
    A = _app()
    _RUN.update(running=True, started=A.now().isoformat(), ended=None,
                steps=[{"id": k, "label": v, "state": "waiting"} for k, v in STEPS])
    pick = [x for x in (only or "").split(",") if x] or None
    threading.Thread(target=lambda: _update(pick), name="update", daemon=True).start()
    return {"started": True, "state": _RUN}


@router.get("/api/update/status")
def update_status():
    return _RUN


# ---------- home ----------

def _week(d: dt.datetime) -> str:
    monday = (d - dt.timedelta(days=d.weekday())).date()
    return monday.isoformat()


def best_posts(rows: List[Dict[str, Any]], now: dt.datetime, days: int, n: int = 5) -> List[Dict[str, Any]]:
    """The posts with most impressions among those published in the last `days` days."""
    since = now - dt.timedelta(days=days)
    def recent(r):
        try:
            return bool(r.get("published_at")) and dt.datetime.fromisoformat(r["published_at"]) >= since
        except ValueError:
            return False
    return sorted([r for r in rows if r.get("impressions") and recent(r)], key=lambda r: -r["impressions"])[:n]


@router.get("/api/home/best")
def home_best(days: int = 30, n: int = 5):
    """Best Performing on Home, for the period picked there (7, 30, 90, 180 or 365 days; any 1 to 3660 is taken)."""
    from studio_api.insights import posts_with_numbers
    days = max(1, min(int(days), 3660))
    return {"days": days, "posts": best_posts(posts_with_numbers(), _app().now(), days, max(1, min(int(n), 50)))}


@router.get("/api/home")
def home(days: Optional[int] = None, weeks: Optional[int] = None):
    A = _app()
    c = A.cfg()
    h = _hub(c)
    from studio_api.insights import posts_with_numbers
    rows = posts_with_numbers()
    now = A.now()
    span = int(days or h.get("compare_days", 30))
    cur_from, prev_from = now - dt.timedelta(days=span), now - dt.timedelta(days=2 * span)

    def when(r):
        try:
            return dt.datetime.fromisoformat(r["published_at"]) if r["published_at"] else None
        except ValueError:
            return None

    def total(rs, f):
        return sum((r.get(f) or 0) for r in rs)

    cur = [r for r in rows if (w := when(r)) and w >= cur_from]
    prev = [r for r in rows if (w := when(r)) and prev_from <= w < cur_from]
    engaged = lambda rs: total(rs, "reactions") + total(rs, "comments") + total(rs, "reposts")  # noqa: E731
    stats = {
        "span_days": span,
        "posts": {"now": len(cur), "before": len(prev)},
        "impressions": {"now": total(cur, "impressions"), "before": total(prev, "impressions")},
        "engaged": {"now": engaged(cur), "before": engaged(prev)},
        "comments": {"now": total(cur, "comments"), "before": total(prev, "comments")},
    }

    # posts per week by platform, last N weeks
    weeks_n = int(weeks or h.get("weeks", 12))
    first = now - dt.timedelta(weeks=weeks_n)
    weeks = [_week(first + dt.timedelta(weeks=i + 1)) for i in range(weeks_n)]
    per_week: Dict[str, Counter] = {w: Counter() for w in weeks}
    reach_week: Dict[str, int] = {w: 0 for w in weeks}
    for r in rows:
        w = when(r)
        if w and w >= first:
            k = _week(w)
            if k in per_week:
                per_week[k][r["platform"]] += 1
                reach_week[k] += r.get("impressions") or 0
    by_platform: Dict[str, Dict[str, int]] = defaultdict(lambda: {"posts": 0, "impressions": 0, "engaged": 0, "read": 0})
    for r in rows:
        b = by_platform[r["platform"]]
        b["posts"] += 1
        if r.get("read_at"):
            b["read"] += 1
            b["impressions"] += r.get("impressions") or 0
            b["engaged"] += (r.get("reactions") or 0) + (r.get("comments") or 0) + (r.get("reposts") or 0)

    top = best_posts(rows, now, span)

    # projects with work left
    want = project_platforms(c)
    _CACHE["at"] = 0.0  # Home always reads the folder fresh
    projects = _projects(c)
    todo = []
    for p in projects:
        if p.get("stage") in ("complete",) or p.get("parent"):
            continue
        plats = p.get("platforms") or {}
        done = [x for x in want if (plats.get(x) or {}).get("live")]
        drafted = [x for x in want if (plats.get(x) or {}).get("posts") and x not in done]
        if len(done) < len(want) and p.get("stage") in ("drafting", "partly live", "live", "research", "idea"):
            todo.append({"slug": p["slug"], "title": p.get("title"), "stage": p.get("stage"), "last": p.get("last_date"),
                         "done": done, "drafted": drafted, "missing": [x for x in want if x not in done and x not in drafted]})
    todo.sort(key=lambda t: (t["stage"] not in ("partly live", "live"), -(len(t["done"]) + len(t["drafted"])), t["last"] or ""))

    stages = Counter(p.get("stage") for p in projects)
    by_project: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if not r.get("topic") or r["topic"] == "general-posts":
            continue
        b = by_project.setdefault(r["topic"], {"topic": r["topic"], "title": r.get("topic_title") or r["topic"], "posts": 0,
                                               "platforms": set(), "impressions": 0, "engaged": 0, "comments": 0, "last": None})
        b["posts"] += 1
        b["platforms"].add(r["platform"])
        b["impressions"] += r.get("impressions") or 0
        b["engaged"] += (r.get("reactions") or 0) + (r.get("comments") or 0) + (r.get("reposts") or 0)
        b["comments"] += r.get("comments") or 0
        b["last"] = max(filter(None, [b["last"], (r.get("published_at") or "")[:10] or None]), default=None)
    rollup = sorted(({**v, "platforms": sorted(v["platforms"])} for v in by_project.values()), key=lambda v: -v["impressions"])
    return {"stats": stats, "weeks": [{"week": w, "posts": dict(per_week[w]), "impressions": reach_week[w]} for w in weeks],
            "platforms": [{"platform": k, **v} for k, v in sorted(by_platform.items(), key=lambda kv: -kv[1]["impressions"])],
            "top": top, "todo": todo[: int(h.get("todo", 8))], "stages": dict(stages), "want": want,
            "by_project": rollup[: int(h.get("rollup", 25))],
            "projects": len(projects)}
