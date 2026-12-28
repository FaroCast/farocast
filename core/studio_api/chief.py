"""Studio > Home, and `farocast chief ask`: one agent you talk to. It plans, runs Farocast's tools, asks, reports.

Same guard as every route (studio_api/security.py): anything that changes something needs the API token. The chief
never publishes; a request to publish ends with "needs you" and the approval stays yours, in Studio. Off unless
chief.enabled is true.
"""
from __future__ import annotations

import pathlib
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from chief import runner, store, tools as T
from db.chief import ChiefRun

_RECOVERED: Dict[str, bool] = {}


def _app():
    from studio_api import app as A  # app.py imports this module
    return A


def _on() -> None:
    _app().require("chief", "The chief agent")


router = APIRouter(dependencies=[Depends(_on)])


def _sf():
    A = _app()
    sf = A.session_factory(A.cfg())
    url = A.cfg()["database"]["url"]
    if not _RECOVERED.get(url):  # once per database: runs that were working when Farocast closed are marked as stopped
        _RECOVERED[url] = True
        if runner.recover(sf):
            print("chief: marked interrupted runs as stopped", flush=True)
    return sf


def _root() -> Optional[pathlib.Path]:
    try:
        return _app().workspace_root()
    except HTTPException:
        return None


def _start(run_id: str) -> None:
    A = _app()
    runner.start(_sf(), A.cfg(), _root(), run_id, T.catalogue(A.cfg()))


def _summary(r: ChiefRun) -> Dict[str, Any]:
    A = _app()
    return {"id": str(r.id), "request": r.request, "status": r.status, "question": r.question, "error": r.error, "rounds": r.rounds,
            "model": r.model, "created": A.iso(r.created_at), "ended": A.iso(r.ended_at), "doctor": [d | {"next_label": T.label(d["next"]) if d.get("next") in T.CATALOGUE else None} for d in r.doctor or []],
            "follows": str(r.follows) if r.follows else None}


def _run(s, run_id: str) -> ChiefRun:
    r = store.get_run(s, run_id)
    if r is None:
        raise HTTPException(404, "there is no such run")
    return r


class Message(BaseModel):
    text: str = Field(min_length=2, max_length=4000)
    run_id: Optional[str] = None     # the run whose question this answers; empty starts a new run
    follows: Optional[str] = None    # follow on from this run (one conversation); empty: the newest run, when the text refers to it
    new: bool = False                # start a new conversation whatever the text says


@router.get("/api/chief/tools")
def tools():
    c = _app().cfg()
    return {"tools": T.listing(c, T.catalogue(c))}


@router.post("/api/chief/messages")
def message(b: Message):
    """A new request, or (with run_id) the answer to the chief's open question."""
    sf = _sf()
    if b.run_id:
        return answer(b.run_id, Answer(text=b.text))
    follows = None
    with sf() as s:
        if b.follows:
            r = _run(s, b.follows)
            follows = str(r.id)
        elif not b.new:
            root = _root()
            names = [d.name for d in root.iterdir() if d.is_dir()] if root and root.is_dir() else []
            r = store.follow_on(s, _app().cfg(), b.text, names)
            follows = str(r.id) if r else None
    run_id = store.create(sf, _app().cfg(), b.text, follows=follows)
    _start(run_id)
    return {"run_id": run_id, "follows": follows}


class Answer(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/api/chief/runs/{run_id}/answer")
def answer(run_id: str, b: Answer):
    sf = _sf()
    try:
        runner.answer(sf, run_id, b.text)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    _start(run_id)
    return {"run_id": run_id}


@router.post("/api/chief/runs/{run_id}/stop")
def stop(run_id: str):
    try:
        return {"status": runner.stop(_sf(), run_id)}
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.get("/api/chief/runs")
def runs(failed: bool = False, limit: int = 20):
    with _sf()() as s:
        q = s.query(ChiefRun)
        if failed:
            q = q.filter(ChiefRun.status.in_(("failed", "stopped")))
        rows = q.order_by(ChiefRun.created_at.desc()).limit(max(1, min(limit, 200))).all()
        counts = {}
        for r in rows:
            st = store.steps(s, str(r.id))
            counts[str(r.id)] = {"steps": len(st), "failed_steps": sum(x.status == "failed" for x in st)}
        return [_summary(r) | counts[str(r.id)] for r in rows]


@router.get("/api/chief/runs/{run_id}")
def run_one(run_id: str):
    A = _app()
    with _sf()() as s:
        r = _run(s, run_id)
        talk = [{"role": m.role, "kind": m.kind, "text": m.text, "at": A.iso(m.created_at)} for m in store.messages(s, run_id)]
        folder = pathlib.Path(r.folder) if r.folder else None
        steps = [_step_view(s, x, folder) for x in store.steps(s, run_id)]
        files = sorted(str(f.relative_to(folder)) for f in folder.rglob("*") if f.is_file() and not f.name.startswith(".")) if folder and folder.is_dir() else []
        earlier = [_summary(x) | {"report": x.report} for x in store.chain(s, r)]
        return _summary(r) | {"report": r.report, "messages": talk, "steps": steps, "folder": r.folder, "files": files, "earlier": earlier}


def _step_view(s, x, folder: Optional[pathlib.Path]) -> Dict[str, Any]:
    """A step as the chat shows it: its plain name, the files it saved in the run folder, and the texts of its team job
    with QA's verdict and whether each is in Approvals already (sending one is your click, in the chat or in Agents)."""
    from db.agents import TeamStep
    v = store.step_view(x) | {"label": T.label(x.tool)}
    root = folder.resolve() if folder else None
    v["links"] = [str(pathlib.Path(f).resolve().relative_to(root)) for f in v["files"] if root and root in pathlib.Path(f).resolve().parents][:20]
    texts = []
    if x.job_id:
        try:
            rows = s.query(TeamStep).filter_by(job_id=uuid.UUID(x.job_id)).all()
        except ValueError:
            rows = []
        for st in rows:
            out = st.output or {}
            now_ = out.get("yours") or out
            rep, draft = now_.get("report") or {}, now_.get("draft") or {}
            if rep.get("verdict") and draft and st.task != "check video":
                texts.append({"task": st.task, "platform": draft.get("platform"), "verdict": rep["verdict"], "sent": bool((out.get("sent") or {}).get("text")),
                              "can_send": draft.get("platform") not in ("substack", "medium", "linkedin_newsletter")})
    v["texts"] = texts
    return v


@router.get("/api/chief/runs/{run_id}/file")
def run_file(run_id: str, name: str):
    with _sf()() as s:
        r = _run(s, run_id)
    root = pathlib.Path(r.folder or "/nonexistent").resolve()
    f = (root / name).resolve()
    if root not in f.parents or not f.is_file():
        raise HTTPException(404, "there is no such file in this run")
    return PlainTextResponse(f.read_text(encoding="utf-8", errors="replace")[:400000])
