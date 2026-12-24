"""The writer graph through the API: what Farocast knows about the writer, where each fact comes from, and your word on it.

Part of the agent team, so off unless agents.enabled is true. The agents read only confirmed facts they may see.
"""
from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from db.writer import WriterFact, WriterGraph
from team import writer as W



def _on() -> None:
    _app().require("agents", "The agent team")


router = APIRouter(dependencies=[Depends(_on)])


def _app():
    from studio_api import app as A  # app.py imports this module
    return A


def _view(g: WriterGraph, f: WriterFact):
    return {"id": str(f.id), "graph": g.name, "kind": f.predicate, "value": f.value, "note": f.note, "url": f.url, "platforms": f.platforms or [], "strength": f.strength,
            "private": f.private, "status": f.status, "source": f.source, "source_date": f.source_date, "added_by": f.added_by, "decided_by": f.decided_by}


@router.get("/api/writer")
def overview():
    with _app().db() as s:
        W.graph(s)
        s.commit()
        graphs = s.query(WriterGraph).order_by(WriterGraph.created_at).all()
        counts = {}
        for p, st in s.query(WriterFact.predicate, WriterFact.status):
            counts.setdefault(p, {}).setdefault(st, 0)
            counts[p][st] += 1
        return {"kinds": [{"id": k, "label": v[0], "term": v[1], "counts": counts.get(k, {})} for k, v in W.PREDICATES.items()], "strengths": W.STRENGTHS,
                "graphs": [{"name": g.name, "title": g.title, "kind": g.kind, "owner": g.owner, "readers": g.readers, "facts": s.query(WriterFact).filter_by(graph_id=g.id, status="confirmed").count()}
                           for g in graphs], "sources_set": bool((_app().cfg().get("writer") or {}).get("sources"))}


@router.get("/api/writer/facts")
def facts(kind: str = "", status: str = "confirmed", q: str = "", graph: str = "", limit: int = 200):
    with _app().db() as s:
        rows = [(g, f) for g, f in W.read(s, W.OWNER, [graph] if graph else None, status)
                if (not kind or f.predicate == kind) and (not q or q.lower() in f"{f.value} {f.source}".lower())]
        return {"total": len(rows), "facts": [_view(g, f) for g, f in rows[: max(1, min(limit, 1000))]]}


@router.post("/api/writer/build")
def build():
    """Read your rule files, check list, edit log and published posts again. Your decisions stay."""
    from studio_api import profile, writing
    A = _app()
    c, root = A.cfg(), A.workspace_root()
    wc = c.get("writer") or {}
    style = profile._style_cached(c) or {}
    lint = ((c.get("workspace_settings") or {}).get("content") or {}).get("lint_profile") or ".farocast/lint.yaml"
    found, missing = W.collect(root, writing._rules_dir(), root / lint, list(wc.get("sources") or []), profile._posts(c),
                               [x["word"] for x in (style.get("connectors") or [])[:15]])
    with A.db() as s:
        n = W.build(s, found, wc.get("private_words") or {})
        s.add(A.ledger.AuditEvent(actor="studio", action="writer_facts_read", entity_type="writer_graph", entity_id=W.MAIN, after=n))
        s.commit()
    return n | {"missing": missing}


class NewFact(BaseModel):
    kind: str
    value: str = Field(min_length=2, max_length=1000)
    note: Optional[str] = None
    url: Optional[str] = None
    platforms: List[str] = []
    strength: str = "prefer"
    private: bool = False
    source: str = "you"
    graph: str = W.MAIN
    status: str = "confirmed"


@router.post("/api/writer/facts")
def fact_new(b: NewFact):
    with _app().db() as s:
        g = s.query(WriterGraph).filter_by(name=b.graph).first() or (W.graph(s) if b.graph == W.MAIN else None)
        if g is None:
            raise HTTPException(404, "there is no such graph")
        try:
            f, new = W.add(s, g, W.OWNER, b.kind, b.value, b.source, status=b.status, platforms=b.platforms, strength=b.strength, note=b.note, url=b.url, private=b.private)
        except (ValueError, W.NotYours) as exc:
            raise HTTPException(400, str(exc))
        if not new and f.status in ("rejected", "replaced"):  # writing it down again is a new decision
            W.decide(s, f, W.OWNER, status="confirmed")
        s.commit()
        return _view(g, f) | {"new": new}


class Decision(BaseModel):
    status: Optional[str] = None
    value: Optional[str] = None
    note: Optional[str] = None
    strength: Optional[str] = None
    private: Optional[bool] = None


@router.post("/api/writer/facts/{fid}")
def fact_decide(fid: str, b: Decision):
    with _app().db() as s:
        try:
            f = s.get(WriterFact, uuid.UUID(fid))
        except ValueError:
            f = None
        if f is None:
            raise HTTPException(404, "there is no such fact")
        try:
            f = W.decide(s, f, W.OWNER, **b.model_dump())
        except (ValueError, W.NotYours) as exc:
            raise HTTPException(400, str(exc))
        s.commit()
        return _view(s.get(WriterGraph, f.graph_id), f)


class NewGraph(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")
    title: str = Field(min_length=2, max_length=255)
    kind: str = "project"
    readers: List[str] = ["*"]


@router.post("/api/writer/graphs")
def graph_save(b: NewGraph):
    """A separate graph, for example for one project, with its own list of who may read it. Saving an existing name changes only title and readers."""
    if b.kind not in ("project", "domain"):
        raise HTTPException(400, "a graph is for a project or a subject")
    with _app().db() as s:
        g = W.graph(s, b.name, b.title, b.kind, W.OWNER, b.readers)
        if g.owner != W.OWNER:
            raise HTTPException(403, "this graph belongs to somebody else")
        g.title, g.readers = b.title, b.readers
        s.commit()
        return {"name": g.name, "readers": g.readers}


@router.get("/api/writer/export")
def export():
    """Everything as JSON-LD, with private facts: the file is yours. An agent's view is under /api/writer/seen_by."""
    with _app().db() as s:
        return W.export(s, W.OWNER)


class Ask(BaseModel):
    agent: str = "linkedin"
    platform: Optional[str] = "linkedin"
    text: str = ""
    project: Optional[str] = None


@router.post("/api/writer/seen_by")
def seen_by(b: Ask):
    """Exactly what one agent would be told about the writer for one text."""
    with _app().db() as s:
        got = W.context(s, b.agent, b.platform, b.text, limit=int((_app().cfg().get("agents") or {}).get("profile_chars", 6000)), projects=[b.project] if b.project else ())
        return {"text": got["text"], "facts": len(got["facts"])}
