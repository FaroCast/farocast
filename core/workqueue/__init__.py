"""The work queue: what posting work is left, for you and for the agents.

Detectors (workqueue/detectors/) read state Farocast already keeps and say what is open; the table `work_items`
(shared/db/workqueue.py) keeps only claims, ends (done, skipped, snoozed) and items added by hand.

    import workqueue as Q
    items = Q.pending(owner=["agent", "agent_then_you"], limit=20)   # what an agent may take, best first
    Q.claim(items[0]["id"], agent="chief:<run>")                      # raises Q.Taken while another agent holds it
    Q.done(items[0]["id"], by="chief:<run>", note="drafted, sent for approval")

Detected items are cached for work_queue.cache_seconds; claims and ends are read fresh on every call.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import threading
import time
import uuid
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError

from workqueue import detectors  # noqa: F401  (registers every detector)
from workqueue.core import DETECTORS, OWNERS, Ctx, Item, as_time, iso

PEOPLE = ("you", "studio")   # names that act for the writer; an agent names itself (chief:<run>, a coding agent, ...)
OPEN = ("open", "claimed")


class QueueError(Exception):
    status = 400


class NotFound(QueueError):
    status = 404


class NotAllowed(QueueError):
    status = 403


class Taken(QueueError):
    status = 409


_CACHE: Dict[Any, Dict[str, Any]] = {}
_SF: Dict[str, Any] = {}
_LOCK = threading.Lock()


def _conf(cfg: Dict[str, Any]) -> Dict[str, Any]:
    return {**(cfg.get("work_queue") or {}), **(((cfg.get("workspace_settings") or {}).get("work_queue")) or {})}


def _env(cfg=None, sf=None, root=None) -> Tuple[Dict[str, Any], Any, Optional[pathlib.Path]]:
    """Settings, session factory and workspace folder; the running app's own when none are given."""
    if cfg is None:
        import cf_config
        cfg = cf_config.load()
    if sf is None:
        url = cfg["database"]["url"]
        if url not in _SF:
            from agent.runtime import session_factory
            _SF[url] = session_factory(cfg)
        sf = _SF[url]
    if root is None:
        r = (cfg.get("workspace") or {}).get("root")
        root = pathlib.Path(str(r)).expanduser() if r else None
    return cfg, sf, root


def detect(cfg=None, sf=None, root=None, fresh: bool = False, ctx: Optional[Ctx] = None) -> Dict[str, Any]:
    """Run every detector (or return the cached run): {"items": [Item], "errors": [...], "at": iso, "seconds": float}."""
    if ctx is None:
        cfg, sf, root = _env(cfg, sf, root)
        key = (cfg["database"]["url"], str(root))
        ttl = float(_conf(cfg).get("cache_seconds", 60))
        with _LOCK:
            hit = _CACHE.get(key)
            if hit and not fresh and time.monotonic() - hit["t"] < ttl:
                return hit
        ctx = Ctx(cfg, sf, root)
    else:
        key = None
    t0, items, errors, seen = time.monotonic(), [], [], set()
    for d in DETECTORS:
        try:
            for it in d["fn"](ctx) or []:
                if it.id not in seen:
                    seen.add(it.id)
                    items.append(it)
        except Exception as exc:  # one broken detector never hides the others
            errors.append({"detector": d["name"], "error": f"{type(exc).__name__}: {str(exc)[:240]}"})
    out = {"items": items, "errors": errors, "at": ctx.now.isoformat(), "seconds": round(time.monotonic() - t0, 2),
           "t": time.monotonic()}
    if key is not None:
        with _LOCK:
            _CACHE[key] = out
    return out


def forget() -> None:
    """Drop the cached detection, so the next read runs the detectors again."""
    with _LOCK:
        _CACHE.clear()


# ---------- items and their state ----------

def _rows(sf) -> Dict[str, Any]:
    from db.workqueue import WorkItem
    with sf() as s:
        return {r.id: r for r in s.query(WorkItem).all()}


def _view(it: Item, row, now: dt.datetime, grace: dt.timedelta) -> Dict[str, Any]:
    d = {"id": it.id, "kind": it.kind, "group": it.kind.split(".")[0], "project": it.project, "title": it.title,
         "why": it.why, "next": it.next, "owner": it.owner, "owner_label": OWNERS.get(it.owner, it.owner),
         "priority": it.priority, "since": iso(it.since), "age_days": _age(it.since, now), "href": it.href, "tool": it.tool,
         "platform": it.platform, "count": it.count, "detail": it.detail, "manual": False, "status": "open",
         "claimed_by": None, "lease_until": None, "note": None}
    if row is not None:
        _apply(d, row, now, grace, it.fingerprint())
    return d


def _age(since, now) -> Optional[float]:
    t = as_time(since)
    return None if t is None else round((now - t).total_seconds() / 86400, 1)


def _apply(d: Dict[str, Any], row, now: dt.datetime, grace: dt.timedelta, fp: Optional[str]) -> None:
    ended = as_time(row.ended_at)
    same = fp is None or row.fingerprint == fp  # a manual item has no fingerprint: its end holds
    if row.state == "snoozed" and as_time(row.snooze_until) and as_time(row.snooze_until) > now:
        d.update(status="snoozed", note=f"Snoozed until {iso(row.snooze_until)[:16].replace('T', ' ')}: {row.reason or ''}".strip(": "))
    elif row.state == "skipped" and same:
        d.update(status="skipped", note=f"Skipped by {row.ended_by}: {row.reason or ''}".strip(": "))
    elif row.state == "done" and same:
        if fp is None or (ended and ended + grace > now):
            d.update(status="done", note=f"Done by {row.ended_by}" + (f": {row.reason}" if row.reason else ""))
        else:
            d["note"] = f"Marked done by {row.ended_by} on {ended.date().isoformat() if ended else '?'}, but it is still found."
    lease = as_time(row.lease_until)
    if row.claimed_by and lease and lease > now:
        d.update(claimed_by=row.claimed_by, lease_until=lease.isoformat())
        if d["status"] == "open":
            d["status"] = "claimed"


def _manual_view(row, now: dt.datetime) -> Dict[str, Any]:
    m = row.data or {}
    d = {"id": row.id, "kind": row.kind or "manual", "group": (row.kind or "manual").split(".")[0], "project": m.get("project"),
         "title": m.get("title") or "", "why": m.get("why") or "", "next": m.get("next") or "", "owner": m.get("owner") or "agent",
         "owner_label": OWNERS.get(m.get("owner") or "agent"), "priority": row.priority or 2, "since": iso(row.created_at),
         "age_days": _age(row.created_at, now), "href": m.get("href"), "tool": m.get("tool"), "platform": m.get("platform"),
         "count": 1, "detail": {"added_by": m.get("added_by")}, "manual": True, "status": "open", "claimed_by": None,
         "lease_until": None, "note": None}
    _apply(d, row, now, dt.timedelta(0), None)
    return d


def _all(cfg=None, sf=None, root=None, fresh: bool = False) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    cfg, sf, root = _env(cfg, sf, root)
    run = detect(cfg, sf, root, fresh=fresh)
    now = dt.datetime.now(dt.timezone.utc)
    grace = dt.timedelta(hours=float(_conf(cfg).get("done_grace_hours", 24)))
    rows = _rows(sf)
    out = [_view(it, rows.get(it.id), now, grace) for it in run["items"]]
    out += [_manual_view(r, now) for r in rows.values() if r.manual]
    return out, run


def _list(v: Union[None, str, Sequence[str]]) -> List[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    return [str(x) for x in v]


def _order(d: Dict[str, Any]):
    return (d["priority"], d["status"] == "claimed", -(d["age_days"] if d["age_days"] is not None else -1), d["title"])


def pending(owner=None, kinds=None, project: Optional[str] = None, status=OPEN, limit: Optional[int] = None,
            fresh: bool = False, cfg=None, sf=None, root=None) -> List[Dict[str, Any]]:
    """Items, best first. owner: agent, agent_then_you, you (one or a list). kinds: kind prefixes such as "clip." or
    "post.failed". status: open, claimed, snoozed, skipped, done, or "all"."""
    items, _ = _all(cfg, sf, root, fresh)
    owners, prefixes, states = _list(owner), _list(kinds), _list(status)
    out = [d for d in items
           if (not owners or d["owner"] in owners) and (not prefixes or any(d["kind"].startswith(p) for p in prefixes))
           and (not project or d["project"] == project) and ("all" in states or not states or d["status"] in states)]
    out.sort(key=_order)
    return out[:limit] if limit else out


def summary(fresh: bool = False, cfg=None, sf=None, root=None) -> Dict[str, Any]:
    items, run = _all(cfg, sf, root, fresh)
    by_kind: Dict[str, Dict[str, int]] = {}
    for d in items:
        k = by_kind.setdefault(d["kind"], {"open": 0, "claimed": 0, "snoozed": 0, "skipped": 0, "done": 0, "things": 0})
        k[d["status"]] += 1
        if d["status"] in OPEN:
            k["things"] += d["count"]
    live = [d for d in items if d["status"] in OPEN]
    return {"at": run["at"], "seconds": run["seconds"], "errors": run["errors"], "open": len(live),
            "by_owner": {o: sum(1 for d in live if d["owner"] == o) for o in OWNERS},
            "by_group": {g: sum(1 for d in live if d["group"] == g) for g in sorted({d["group"] for d in live})},
            "by_kind": dict(sorted(by_kind.items()))}


def get(item_id: str, cfg=None, sf=None, root=None) -> Dict[str, Any]:
    for d in _all(cfg, sf, root)[0]:
        if d["id"] == item_id:
            return d
    raise NotFound("There is no such item in the queue now; it may be finished already.")


# ---------- changes ----------

def _name(by: Optional[str]) -> str:
    n = " ".join(str(by or "").split())[:120]
    if not n:
        raise QueueError("Say who you are (agent or by), e.g. chief:<run id> or coding-agent.")
    return n


def _note(s, by: str, verb: str, item_id: str, after: Dict[str, Any]) -> None:
    from db import ledger as L
    s.add(L.AuditEvent(actor=by, action=f"work_{verb}", entity_type="work_item", entity_id=item_id[:100], after=after))


def _row(s, item_id: str):
    from db.workqueue import WorkItem
    row = s.get(WorkItem, item_id)
    if row is None:
        s.add(WorkItem(id=item_id, manual=False, state="open"))
        try:
            s.commit()
        except IntegrityError:  # another caller made it first
            s.rollback()
        row = s.get(WorkItem, item_id)
    return row


def _holder(row, now) -> Optional[str]:
    lease = as_time(row.lease_until)
    return row.claimed_by if row.claimed_by and lease and lease > now else None


def claim(item_id: str, agent: str, minutes: Optional[float] = None, cfg=None, sf=None, root=None) -> Dict[str, Any]:
    """Take an item for a while, so no other agent works on it. Claiming again renews the lease."""
    from db.workqueue import WorkItem
    cfg, sf, root = _env(cfg, sf, root)
    who, d = _name(agent), get(item_id, cfg, sf, root)
    if d["owner"] == "you" and who not in PEOPLE:
        raise NotAllowed("Only you can do this one; an agent cannot claim it.")
    mins = float(minutes or _conf(cfg).get("claim_minutes", 30))
    if not 1 <= mins <= 24 * 60:
        raise QueueError("A claim lasts between 1 minute and 24 hours.")
    now = dt.datetime.now(dt.timezone.utc)
    until = now + dt.timedelta(minutes=mins)
    with sf() as s:
        _row(s, item_id)
        res = s.execute(update(WorkItem).where(
            WorkItem.id == item_id,
            or_(WorkItem.claimed_by.is_(None), WorkItem.claimed_by == who, WorkItem.lease_until.is_(None), WorkItem.lease_until < now)
        ).values(claimed_by=who, lease_until=until, state="open", updated_at=now))
        if res.rowcount == 0:
            s.rollback()
            row = s.get(WorkItem, item_id)
            raise Taken(f"{row.claimed_by} works on it until {iso(row.lease_until)[:16].replace('T', ' ')} UTC.")
        _note(s, who, "claimed", item_id, {"until": until.isoformat()})
        s.commit()
    return get(item_id, cfg, sf, root)


def release(item_id: str, by: str, cfg=None, sf=None, root=None) -> Dict[str, Any]:
    from db.workqueue import WorkItem
    cfg, sf, root = _env(cfg, sf, root)
    who, now = _name(by), dt.datetime.now(dt.timezone.utc)
    with sf() as s:
        row = s.get(WorkItem, item_id)
        holder = _holder(row, now) if row is not None else None
        if holder and holder != who and who not in PEOPLE:
            raise Taken(f"{holder} holds it; only they (or you) can give it back.")
        if row is not None:
            row.claimed_by, row.lease_until = None, None
            _note(s, who, "released", item_id, {})
            s.commit()
    return {"id": item_id, "released": True}


def _end(item_id: str, by: str, state: str, reason: str, until: Optional[dt.datetime], cfg, sf, root) -> Dict[str, Any]:
    from db.workqueue import WorkItem
    cfg, sf, root = _env(cfg, sf, root)
    who, now = _name(by), dt.datetime.now(dt.timezone.utc)
    try:
        d = get(item_id, cfg, sf, root)
    except NotFound:
        with sf() as s:
            if s.get(WorkItem, item_id) is None:
                raise
        d = None
    fp = None
    if d is not None and not d["manual"]:
        fp = next((it.fingerprint() for it in detect(cfg, sf, root)["items"] if it.id == item_id), None)
    with sf() as s:
        row = _row(s, item_id)
        holder = _holder(row, now)
        if holder and holder != who and who not in PEOPLE:
            raise Taken(f"{holder} works on it until {iso(row.lease_until)[:16].replace('T', ' ')} UTC.")
        row.state, row.reason, row.ended_by, row.ended_at = state, (reason or "").strip()[:2000] or None, who, now
        row.fingerprint, row.snooze_until = fp, until
        row.claimed_by, row.lease_until = None, None
        _note(s, who, state, item_id, {"reason": row.reason, **({"until": until.isoformat()} if until else {})})
        s.commit()
    out = {"id": item_id, "state": state}
    if d is None:
        out["note"] = "It is no longer found, so it was finished already."
    return out


def done(item_id: str, by: str, note: str = "", cfg=None, sf=None, root=None) -> Dict[str, Any]:
    """Finished. A detected item stays hidden while its data catch up (done_grace_hours), then shows again if still found."""
    return _end(item_id, by, "done", note, None, cfg, sf, root)


def skip(item_id: str, by: str, reason: str, cfg=None, sf=None, root=None) -> Dict[str, Any]:
    """Not to be done; held until what the detector sees changes."""
    if not (reason or "").strip():
        raise QueueError("Say why it is skipped.")
    return _end(item_id, by, "skipped", reason, None, cfg, sf, root)


def snooze(item_id: str, by: str, until: Any, reason: str = "", cfg=None, sf=None, root=None) -> Dict[str, Any]:
    t = as_time(until)
    if t is None or t <= dt.datetime.now(dt.timezone.utc):
        raise QueueError("Give a time in the future to snooze until (YYYY-MM-DD or an ISO time).")
    return _end(item_id, by, "snoozed", reason, t, cfg, sf, root)


def add(title: str, by: str, why: str = "", next: str = "", owner: str = "agent", project: Optional[str] = None,
        priority: int = 2, href: Optional[str] = None, platform: Optional[str] = None, tool: Optional[str] = None,
        cfg=None, sf=None, root=None) -> Dict[str, Any]:
    """An item no detector can find, added by you or an agent."""
    from db.workqueue import WorkItem
    cfg, sf, root = _env(cfg, sf, root)
    who = _name(by)
    if not (title or "").strip():
        raise QueueError("Give the item a title.")
    if owner not in OWNERS:
        raise QueueError(f"owner is one of {', '.join(OWNERS)}.")
    if int(priority) not in (1, 2, 3):
        raise QueueError("priority is 1 (now), 2 (soon) or 3 (when there is time).")
    item_id = f"manual:{uuid.uuid4().hex[:12]}"
    data = {"title": title.strip()[:300], "why": (why or "").strip()[:2000], "next": (next or "").strip()[:2000], "owner": owner,
            "project": project, "href": href, "platform": platform, "tool": tool, "added_by": who}
    with sf() as s:
        s.add(WorkItem(id=item_id, manual=True, state="open", kind="manual", priority=int(priority), data=data))
        _note(s, who, "added", item_id, {"title": data["title"], "owner": owner})
        s.commit()
    return get(item_id, cfg, sf, root)


def kinds() -> List[Dict[str, Any]]:
    """Every detector and the kinds it finds."""
    return [{"detector": d["name"], "kinds": list(d["kinds"])} for d in DETECTORS]


__all__: Iterable[str] = ("pending", "summary", "get", "claim", "release", "done", "skip", "snooze", "add", "detect",
                          "forget", "kinds", "QueueError", "NotFound", "NotAllowed", "Taken", "Item", "Ctx")
