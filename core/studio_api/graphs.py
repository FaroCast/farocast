"""Shared graphs: export your graphs and the guest profiles as JSON-LD for another Farocast, import theirs as a separate
named graph, and search across your own and the imported ones.

What leaves follows the sharing lists already there: a writer graph (where this Farocast has the agent team's writer
graph) goes to a reader its `readers` list names (or "*"), private facts never leave, the post graph (kg_nodes,
kg_edges) goes only where the main writer graph goes, or, without a writer graph, to the owner's own export and to "*"
only when `graphs.share_post_graph` is on (off by default), and only its confirmed public rows; a guest goes only where its own `readers` list says (empty by default: nobody). Terms are
schema.org (Person, CreativeWork, Quotation), FOAF, SKOS and PROV-O, plus `fc:` for the node and edge types of
db/ledger.py.

An imported graph is stored whole in its own rows (`imported_graphs`, `imported_nodes`) and is never merged into the
owner's: nothing that writes, reviews or advises reads it. Only the search does, and it tags each answer with its graph.
The file is data: nothing in it is run, followed or fetched.
"""
from __future__ import annotations

import json
import pathlib
import re
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import cf_config
from db.guests import GuestFact, GuestProfile, ImportedGraph, ImportedNode

try:  # the writer graph belongs to the agent team; without it the post graph and the guests are shared
    from db.writer import WriterFact, WriterGraph
    from team import writer as W
except ImportError:  # pragma: no cover - depends on the edition
    WriterFact = WriterGraph = W = None
OWNER = "writer"  # the owner's own reader name, as in the writer graph

router = APIRouter()
FORMAT = "farocast-graph/1"
CONTEXT = {"foaf": "http://xmlns.com/foaf/0.1/", "schema": "https://schema.org/", "skos": "http://www.w3.org/2004/02/skos/core#",
           "prov": "http://www.w3.org/ns/prov#", "dcterms": "http://purl.org/dc/terms/", "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
           "rdfs": "http://www.w3.org/2000/01/rdf-schema#", "fc": "https://farocast.local/ns#"}
KG_TYPES = {"topic": "skos:Concept", "post": "schema:CreativeWork", "story": "schema:CreativeWork", "theme": "skos:Concept",
            "entity": "schema:Thing", "claim": "schema:Claim", "source": "schema:CreativeWork"}
LABELS = ("schema:name", "foaf:name", "skos:prefLabel", "dcterms:title", "rdfs:label", "schema:text", "rdf:value", "schema:audienceType",
          "foaf:accountName")


def _app():
    from studio_api import app as A  # app.py imports this module
    return A


def _conf(c=None) -> Dict[str, Any]:
    return (c or _app().cfg()).get("graphs") or {}


def instance(c=None) -> Dict[str, str]:
    """This desk's own id, made once and kept in the Farocast home folder, so imports elsewhere can tell exports apart."""
    f = pathlib.Path(cf_config.cf_home()) / "graphs" / "instance.json"
    if f.exists():
        d = json.loads(f.read_text())
    else:
        f.parent.mkdir(parents=True, exist_ok=True)
        d = {"id": f"urn:farocast:instance:{uuid.uuid4()}"}
        f.write_text(json.dumps(d))
    return {"id": d["id"], "name": str(_conf(c).get("instance_name") or "Farocast")}


# ---------------------------------------------------------------- export

def _kg_graph(s, base: str) -> Optional[Dict[str, Any]]:
    L = _app().ledger
    nodes = {n.id: n for n in s.query(L.KgNode).filter_by(status="confirmed", visibility="public").all()}
    if not nodes:
        return None
    out: List[Dict[str, Any]] = []
    for n in nodes.values():
        d: Dict[str, Any] = {"@id": f"{base}:kg:{n.id}", "@type": [KG_TYPES.get(n.type, "schema:Thing"), "fc:KgNode"], "fc:nodeType": n.type,
                             "schema:name": n.label}
        url = (n.attrs or {}).get("url")
        if isinstance(url, str) and url.startswith("http"):
            d["schema:url"] = {"@id": url}
        out.append(d)
    for e in s.query(L.KgEdge).filter_by(status="confirmed").all():
        if e.src_id in nodes and e.dst_id in nodes:
            out.append({"@id": f"{base}:kg-edge:{e.id}", "@type": "fc:KgEdge", "fc:edgeType": e.type,
                        "fc:src": {"@id": f"{base}:kg:{e.src_id}"}, "fc:dst": {"@id": f"{base}:kg:{e.dst_id}"},
                        **({"fc:evidence": e.evidence} if e.evidence else {})})
    return {"@id": f"{base}:graph:posts", "dcterms:title": "What the posts contain", "@graph": out}


def _guest_graph(g: GuestProfile, facts: List[GuestFact], base: str) -> Dict[str, Any]:
    me = f"{base}:guest:{g.key}"
    person: Dict[str, Any] = {"@id": me, "@type": "schema:Person", "schema:name": g.name}
    if g.aliases:
        person["schema:alternateName"] = g.aliases
    out: List[Dict[str, Any]] = [person]
    for f in facts:
        src = {"prov:wasDerivedFrom": f.source, **({"fc:at": f.at} if f.at else {})}
        if f.kind == "link":
            person.setdefault("schema:sameAs", []).append({"@id": f.url or f.value})
        elif f.kind == "topic":
            person.setdefault("schema:knowsAbout", []).append(f.value)
        elif f.kind == "quote":
            out.append({"@id": f"urn:uuid:{f.id}", "@type": "schema:Quotation", "schema:text": f.value, "schema:creator": {"@id": me}, **src})
        elif f.kind == "appearance":
            out.append({"@id": f"urn:uuid:{f.id}", "@type": "schema:CreativeWork", "schema:name": f.value, "schema:contributor": {"@id": me},
                        **({"schema:url": {"@id": f.url}} if f.url else {}), **src})
    return {"@id": f"{base}:graph:guest:{g.key}", "dcterms:title": f"Guest: {g.name}", "@graph": out}


def export(s, reader: str = "*", c=None) -> Dict[str, Any]:
    """Every graph this reader may see. reader "*" is anyone; the owner's own export ("writer") keeps private facts."""
    inst = instance(c)
    base = inst["id"]
    graphs = list(W.export(s, reader)["@graph"]) if W is not None else []
    main = s.query(WriterGraph).filter_by(name=W.MAIN).first() if W is not None else None
    if (W.may_read(main, reader) if main is not None
            else reader == OWNER or (reader == "*" and bool(_conf(c).get("share_post_graph")))):
        kg = _kg_graph(s, base)
        if kg:
            graphs.append(kg)
    for g in s.query(GuestProfile).filter_by(status="confirmed").order_by(GuestProfile.name).all():
        if reader == OWNER or "*" in (g.readers or []) or reader in (g.readers or []):
            facts = s.query(GuestFact).filter_by(guest_id=g.id, status="confirmed").order_by(GuestFact.kind, GuestFact.created_at).all()
            graphs.append(_guest_graph(g, facts, base))
    return {"@context": CONTEXT, "fc:format": FORMAT, "fc:exportedBy": base, "fc:instanceName": inst["name"],
            "fc:exportedAt": _app().now().isoformat(), "fc:reader": reader, "@graph": graphs}


# ---------------------------------------------------------------- import

def _label(node: Dict[str, Any]) -> Optional[str]:
    for k in LABELS:
        v = node.get(k)
        if isinstance(v, list) and v:
            v = v[0]
        if isinstance(v, dict):
            v = v.get("@value")
        if isinstance(v, str) and v.strip():
            return v.strip()[:500]
    return None


def _strings(v: Any, out: List[str], depth: int = 0) -> None:
    if depth > 4 or len(out) > 200:
        return
    if isinstance(v, str):
        out.append(v)
    elif isinstance(v, list):
        for x in v:
            _strings(x, out, depth + 1)
    elif isinstance(v, dict):
        for k, x in v.items():
            if k not in ("@id", "@type"):
                _strings(x, out, depth + 1)


def flatten(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every node with an @id, with the named graph it sits in."""
    if not isinstance(data, dict) or not isinstance(data.get("@graph"), list):
        raise ValueError("not a graph export: the file has no @graph list")
    out: List[Dict[str, Any]] = []

    def walk(items, sub):
        for n in items:
            if not isinstance(n, dict):
                continue
            if isinstance(n.get("@graph"), list):
                walk(n["@graph"], str(n.get("@id") or sub or ""))
                continue
            if not isinstance(n.get("@id"), str):
                continue
            t = n.get("@type")
            types = [str(x) for x in (t if isinstance(t, list) else [t] if t else [])][:10]
            words: List[str] = []
            _strings(n, words)
            out.append({"subgraph": (sub or None) and sub[:512], "node_id": n["@id"][:512], "types": types, "label": _label(n),
                        "text": " ".join(words)[:4000], "props": n})

    walk(data["@graph"], None)
    return out


def import_graph(s, name: str, data: Dict[str, Any], title: Optional[str] = None, replace: bool = False, max_nodes: int = 20000) -> Dict[str, Any]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}", name or ""):
        raise ValueError("a name of 2 to 63 small letters, digits and hyphens")
    nodes = flatten(data)
    if len(nodes) > max_nodes:
        raise ValueError(f"the file has {len(nodes)} nodes; at most {max_nodes} are taken (graphs.max_import_nodes)")
    old = s.query(ImportedGraph).filter_by(name=name).first()
    if old and not replace:
        raise FileExistsError(f"an imported graph named {name} exists; import again with replace to put this one in its place")
    if old:  # its own rows only; nothing of yours is touched
        s.query(ImportedNode).filter_by(graph_id=old.id).delete()
        s.delete(old)
        s.flush()
    g = ImportedGraph(name=name, title=(title or data.get("fc:instanceName") or name)[:255], source_instance=str(data.get("fc:exportedBy") or "")[:255] or None,
                      source_name=str(data.get("fc:instanceName") or "")[:255] or None, exported_at=str(data.get("fc:exportedAt") or "")[:40] or None,
                      nodes=len(nodes), data=data)
    s.add(g)
    s.flush()
    for n in nodes:
        s.add(ImportedNode(graph_id=g.id, **n))
    return {"name": g.name, "title": g.title, "nodes": len(nodes), "replaced": bool(old), "from": g.source_name}


# ---------------------------------------------------------------- search across graphs

_TOKEN = re.compile(r"[\w'’-]{2,}")


def _score(q: List[str], label: str, text: str) -> int:
    lab, txt = (label or "").lower(), (text or "").lower()
    hits = [t for t in q if t in lab or t in txt]
    return 0 if len(hits) < len(q) else sum(2 if t in lab else 1 for t in hits)


def search(s, q: str, graphs: Optional[List[str]] = None, limit: int = 50) -> List[Dict[str, Any]]:
    """Every node or fact whose words hold all the query's words, from your own graphs and the imported ones. Each answer
    names its graph: own:<name> for yours, imported:<name> for another desk's. Nothing is merged."""
    words = [t.lower() for t in _TOKEN.findall(q or "")][:8]
    if not words:
        return []
    want = set(graphs or [])
    ok = lambda g: not want or g in want or g.split(":", 1)[0] in want  # noqa: E731
    out: List[Dict[str, Any]] = []
    for g, f in (W.read(s, OWNER) if W is not None else []):
        tag = f"own:{g.name}"
        if ok(tag) and (sc := _score(words, f.value, f"{f.note or ''} {f.source}")):
            out.append({"graph": tag, "kind": "fact", "type": f.predicate, "label": f.value, "text": f.note or "", "source": f.source,
                        "private": f.private, "id": str(f.id), "score": sc})
    L = _app().ledger
    if ok("own:posts"):
        for n in s.query(L.KgNode).filter_by(status="confirmed").all():
            if sc := _score(words, n.label, json.dumps(n.attrs or {}, ensure_ascii=False)):
                out.append({"graph": "own:posts", "kind": "node", "type": n.type, "label": n.label, "text": "", "source": "posts",
                            "private": n.visibility == "private", "id": str(n.id), "score": sc})
    if ok("own:guests"):
        for gp in s.query(GuestProfile).filter(GuestProfile.status != "rejected").all():
            if sc := _score(words, gp.name, " ".join(gp.aliases or [])):
                out.append({"graph": "own:guests", "kind": "guest", "type": "person", "label": gp.name, "text": gp.note or "", "source": gp.source,
                            "private": not gp.readers, "id": gp.key, "score": sc + 1})
            for f in s.query(GuestFact).filter_by(guest_id=gp.id, status="confirmed").all():
                if sc := _score(words, f.value, f"{gp.name} {f.note or ''}"):
                    out.append({"graph": "own:guests", "kind": "guest_fact", "type": f.kind, "label": f.value, "text": gp.name, "source": f.source,
                                "private": not gp.readers, "id": str(f.id), "guest": gp.key, "score": sc})
    for ig in s.query(ImportedGraph).order_by(ImportedGraph.name).all():
        tag = f"imported:{ig.name}"
        if not ok(tag):
            continue
        for n in s.query(ImportedNode).filter_by(graph_id=ig.id).all():
            if sc := _score(words, n.label or "", n.text):
                out.append({"graph": tag, "kind": "node", "type": ", ".join(n.types), "label": n.label or n.node_id, "text": n.text[:300],
                            "source": ig.source_name or ig.title, "subgraph": n.subgraph, "id": n.node_id, "score": sc})
    out.sort(key=lambda r: (-r["score"], r["graph"], r["label"] or ""))
    return out[:limit]


# ---------------------------------------------------------------- the API

@router.get("/api/graphs")
def graphs_list():
    with _app().db() as s:
        own = [{"name": f"own:{g.name}", "title": g.title, "readers": g.readers or [],
                "items": s.query(WriterFact).filter_by(graph_id=g.id, status="confirmed").count()}
               for g in s.query(WriterGraph).order_by(WriterGraph.name).all()] if W is not None else []
        L = _app().ledger
        own.append({"name": "own:posts", "title": "What the posts contain", "readers": "as the writer graph" if W is not None else
                    ("anyone you send an export to" if _conf().get("share_post_graph") else "you only"),
                    "items": s.query(L.KgNode).filter_by(status="confirmed").count()})
        gs = s.query(GuestProfile).filter_by(status="confirmed").all()
        own.append({"name": "own:guests", "title": "Guests", "readers": "each guest's own list", "items": len(gs),
                    "shared": sum(1 for g in gs if g.readers)})
        imp = [{"name": f"imported:{g.name}", "title": g.title, "from": g.source_name, "instance": g.source_instance,
                "exported_at": g.exported_at, "imported_at": _app().iso(g.created_at), "nodes": g.nodes}
               for g in s.query(ImportedGraph).order_by(ImportedGraph.name).all()]
        return {"own": own, "imported": imp, "instance": instance()}


@router.get("/api/graphs/export")
def graphs_export(reader: str = "*"):
    """JSON-LD of what `reader` may see ("*": anyone). Save it and send it to the other desk yourself; nothing is sent."""
    A = _app()
    with A.db() as s:
        out = export(s, reader.strip() or "*")
        s.add(A.ledger.AuditEvent(actor="studio", action="graphs_exported", entity_type="graphs", entity_id=reader[:100],
                                  after={"graphs": len(out["@graph"])}))
        s.commit()
        return out


class ImportBody(BaseModel):
    name: str = Field(min_length=2, max_length=63)
    title: Optional[str] = None
    data: Dict[str, Any]
    replace: bool = False


@router.post("/api/graphs/import")
def graphs_import(b: ImportBody):
    A = _app()
    cap = int(_conf().get("max_import_nodes", 20000))
    if len(json.dumps(b.data)) > float(_conf().get("max_import_mb", 20)) * 2**20:
        raise HTTPException(413, "the file is larger than graphs.max_import_mb")
    with A.db() as s:
        try:
            r = import_graph(s, b.name, b.data, b.title, b.replace, cap)
        except FileExistsError as exc:
            raise HTTPException(409, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        s.add(A.ledger.AuditEvent(actor="studio", action="graph_imported", entity_type="imported_graph", entity_id=b.name, after=r))
        s.commit()
        return r


@router.delete("/api/graphs/imported/{name}")
def graphs_remove(name: str):
    A = _app()
    with A.db() as s:
        g = s.query(ImportedGraph).filter_by(name=name).first()
        if not g:
            raise HTTPException(404, "there is no imported graph of that name")
        s.query(ImportedNode).filter_by(graph_id=g.id).delete()
        s.delete(g)
        s.add(A.ledger.AuditEvent(actor="studio", action="graph_removed", entity_type="imported_graph", entity_id=name))
        s.commit()
        return {"removed": name}


@router.get("/api/graphs/search")
def graphs_search(q: str, graphs: str = "", limit: int = 50):
    with _app().db() as s:
        return {"q": q, "results": search(s, q, [g for g in graphs.split(",") if g] or None, max(1, min(limit, 200)))}
