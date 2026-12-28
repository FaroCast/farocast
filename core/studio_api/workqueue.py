"""Studio > Home > Queue, and `farocast queue`: what posting work is left and who may do it (core/workqueue).

Off unless work_queue.enabled is true. Same guard as every route (studio_api/security.py): reading is open to Studio's
own pages, every change needs the API token. `POST /api/queue` (posts sent for approval, app.py) is a different thing; the work queue lives under
/api/queue/items and /api/queue/summary.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import workqueue as Q

def _app():
    from studio_api import app as A  # app.py imports this module
    return A


def _on() -> None:
    _app().require("work_queue", "The work queue")


router = APIRouter(dependencies=[Depends(_on)])


def _env() -> Dict[str, Any]:
    A = _app()
    try:
        root = A.workspace_root()
    except HTTPException:
        root = None
    return {"cfg": A.cfg(), "root": root}


def _who(given: Optional[str], request: Request) -> str:
    """The name an agent gives, else the client header (studio for your own clicks in Studio)."""
    from studio_api import security
    return (given or "").strip() or (request.headers.get(security.CLIENT_HEADER) or "").strip() or "token holder"


def _do(fn, *a, **kw):
    try:
        return fn(*a, **kw, **_env())
    except Q.QueueError as exc:
        raise HTTPException(exc.status, str(exc))


@router.get("/api/queue/items")
def items(owner: str = "", kind: str = "", project: str = "", status: str = "open,claimed", limit: int = 200, fresh: bool = False):
    return {"items": _do(Q.pending, owner=owner or None, kinds=kind or None, project=project or None, status=status,
                         limit=max(1, min(limit, 2000)), fresh=fresh)}


@router.get("/api/queue/summary")
def summary(fresh: bool = False):
    return _do(Q.summary, fresh=fresh)


@router.get("/api/queue/kinds")
def kinds():
    return {"detectors": Q.kinds()}


@router.get("/api/queue/items/{item_id:path}")
def one(item_id: str):
    return _do(Q.get, item_id)


class Claim(BaseModel):
    agent: Optional[str] = None
    minutes: Optional[float] = None


class End(BaseModel):
    by: Optional[str] = None
    note: str = ""
    reason: str = ""
    until: Optional[str] = None


class NewItem(BaseModel):
    title: str
    why: str = ""
    next: str = ""
    owner: str = "agent"
    project: Optional[str] = None
    priority: int = 2
    href: Optional[str] = None
    platform: Optional[str] = None
    tool: Optional[str] = None
    by: Optional[str] = None


@router.post("/api/queue/items")
def add(b: NewItem, request: Request):
    return _do(Q.add, b.title, by=_who(b.by, request), why=b.why, next=b.next, owner=b.owner, project=b.project,
               priority=b.priority, href=b.href, platform=b.platform, tool=b.tool)


# The action is the last part of the address, since item ids hold colons and slashes (project:path).
@router.post("/api/queue/items/{item_id:path}/claim")
def claim(item_id: str, b: Claim, request: Request):
    return _do(Q.claim, item_id, agent=_who(b.agent, request), minutes=b.minutes)


@router.post("/api/queue/items/{item_id:path}/release")
def release(item_id: str, request: Request, b: Optional[End] = None):
    return _do(Q.release, item_id, by=_who(b.by if b else None, request))


@router.post("/api/queue/items/{item_id:path}/done")
def done(item_id: str, request: Request, b: Optional[End] = None):
    b = b or End()
    return _do(Q.done, item_id, by=_who(b.by, request), note=b.note or b.reason)


@router.post("/api/queue/items/{item_id:path}/skip")
def skip(item_id: str, b: End, request: Request):
    return _do(Q.skip, item_id, by=_who(b.by, request), reason=b.reason or b.note)


@router.post("/api/queue/items/{item_id:path}/snooze")
def snooze(item_id: str, b: End, request: Request):
    return _do(Q.snooze, item_id, by=_who(b.by, request), until=b.until, reason=b.reason or b.note)
