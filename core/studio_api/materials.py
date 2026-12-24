"""The Library page: find what was once found, add to it, read files of items, and look whether the files are still there.

The work is done in core/materials. Nothing here deletes an item or touches a file on a disk. Off unless library.enabled is true.
"""
from __future__ import annotations

import hashlib
import mimetypes
import pathlib
import re
import threading
from collections import Counter
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from db.clips import Clip
from db.materials import KINDS, PERMISSIONS, Material, MaterialPlace, MaterialUse
from materials import importer, scan, search, store



def _on() -> None:
    _app().require("library", "The material library")


router = APIRouter(dependencies=[Depends(_on)])
_WRITE = threading.Lock()  # one import or scan at a time


def _app():
    from studio_api import app as A  # app.py imports this module
    return A


def _audit(s, action: str, entity_id: str, after: Dict[str, Any], by: str = "studio") -> None:
    s.add(_app().ledger.AuditEvent(actor=by, action=action, entity_type="material", entity_id=entity_id[:255], after=after))


def _owner(request: Request) -> bool:
    """Only Studio's own pages show private items; a script or an agent names itself differently or not at all."""
    return request.headers.get("x-farocast-client") == "studio"


def clips_changed(s) -> None:
    """Called after the clip list was read, so that new clips and changed titles are found here too."""
    store.link_clips(s)


@router.get("/api/materials")
def materials(request: Request, q: str = "", kind: str = "", person: str = "", topic: str = "", permission: str = "", available: bool = False, limit: int = 50, offset: int = 0):
    cfg = _app().cfg()
    with _app().db() as s:
        got = search.find(s, cfg, q, person=person, topic=topic, permission=permission, available=available, private=_owner(request))
        kinds = Counter(v["kind"] for v in got)
        rows = [v for v in got if not kind or v["kind"] == kind]
        top = lambda f: [x for x, _ in Counter(x for v in got for x in v[f]).most_common(60)]
        return {"total": len(rows), "items": [_short(v) for v in rows[max(0, offset):][:max(1, min(limit, 200))]], "kinds": KINDS, "permissions": PERMISSIONS, "counts": kinds,
                "all": len(got), "facets": {"person": sorted(top("people")), "topic": sorted(top("topics")), "permission": [p for p in PERMISSIONS if any(v["permission"] == p for v in got)]},
                "roots": [{"name": n, "there": store.there(p)} for n, p in store.roots(cfg).items()], "files": [str(f) for f in store.conf(cfg).get("import_files") or []],
                "folders": len(store.conf(cfg).get("folders") or [])}


def _short(v: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v[k] for k in ("key", "kind", "clip", "title", "people", "show", "date", "credit", "permission", "topics", "private", "files", "match", "excerpt")}


def _get(s, key: str, request: Request):
    got = store.by_key(s, key)
    if got is None or (got[0].private and not _owner(request)):
        raise HTTPException(404, "the library has no such item")
    return got


@router.get("/api/materials/item/{key}")
def item(key: str, request: Request):
    A = _app()
    with A.db() as s:
        m, c = _get(s, key, request)
        v, rs = store.view(m, c), store.roots(A.cfg())
        uses = s.query(MaterialUse).filter_by(material_id=m.id).order_by(MaterialUse.created_at).all()
        titles = {x.key: store.view(x, y)["title"] for x, y in s.query(Material, Clip).outerjoin(Clip, Material.clip_id == Clip.id).filter(
            Material.key.in_([u.used_in[5:] for u in uses if u.used_in.startswith("item:")]))}
        holds = [x.key for x in s.query(Material).join(MaterialUse, MaterialUse.material_id == Material.id).filter(MaterialUse.used_in == f"item:{m.key}")]
        clips = [x for (x,) in s.query(Clip.clip_id).filter(Clip.music == m.title)] if m.kind == "song" else []  # read from the clip log, not kept twice
        return v | {"cannot_show": store.usable(v), "extra": m.extra or {}, "yours": m.yours or [], "contains": holds, "in_clips": clips,
                    "places": [{"id": str(p.id), "root": p.root, "path": p.path, "role": p.role, "size": p.size, "sha256": p.sha256, "state": p.state if store.there(rs.get(p.root, pathlib.Path("/nowhere"))) else "not_reachable",
                                "seen_at": A.iso(p.seen_at), "shows": (mimetypes.guess_type(p.path)[0] or "").split("/")[0]} for p in s.query(MaterialPlace).filter_by(material_id=m.id).order_by(MaterialPlace.created_at)],
                    "used_in": [{"where": titles.get(u.used_in[5:], u.used_in) if u.used_in.startswith("item:") else u.used_in, "item": u.used_in[5:] if u.used_in.startswith("item:") else None,
                                 "link": u.link, "date": u.used_on} for u in uses]}


@router.get("/api/materials/file/{place}")
def place_file(place: str):
    """A picture, sound, film or PDF of the library. Only files that are written down as places, below a root, can be read."""
    import uuid
    with _app().db() as s:
        try:
            p = s.get(MaterialPlace, uuid.UUID(place))
        except ValueError:
            p = None
        base = store.roots(_app().cfg()).get(p.root) if p else None
        if base is None or store.never(_app().cfg(), p.path):
            raise HTTPException(404, "nothing there")
        f, base = (base / p.path).resolve(), base.resolve()
    kind = mimetypes.guess_type(f.name)[0] or ""
    if base not in f.parents or not f.is_file() or kind == "image/svg+xml" or not (kind == "application/pdf" or kind.split("/")[0] in ("image", "video", "audio")):
        raise HTTPException(404, "The file is not there. If it lies on a drive, plug it in.")
    return FileResponse(f)


# ---------- adding and changing ----------

class Item(BaseModel):
    values: Dict[str, Any]  # the fields of docs/library.md


@router.post("/api/materials")
def add(b: Item, request: Request):
    A = _app()
    row = dict(b.values)
    title = str(row.get("title") or "")
    row.setdefault("id", re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:80] + "-" + hashlib.sha256(f"{title}{A.now()}".encode()).hexdigest()[:5])
    by = _who(request)
    with _WRITE, A.db() as s:
        if store.by_key(s, str(row["id"])):
            raise HTTPException(409, "this id is taken; change the item instead")
        try:
            r = importer.import_rows(s, A.cfg(), [(1, row)], by)
        except ValueError as exc:
            raise HTTPException(400, str(exc).replace("1 faults, nothing was imported: line 1", "Not added"))
        _audit(s, "material_added", str(row["id"]), {"title": title, "kind": row.get("kind")}, by)
        s.commit()
    return {"key": row["id"], "look_alike": r["look_alike"]}


def _who(request: Request) -> str:
    from studio_api import security
    return "you" if _owner(request) else security.client_of(request.headers)[:64]


@router.patch("/api/materials/item/{key}")
def change(key: str, b: Item, request: Request):
    """Change fields, add places or uses. A change made in Studio is kept by later imports. An emptied text field is emptied."""
    A, bad = _app(), []
    with _WRITE, A.db() as s:
        m, c = _get(s, key, request)
        v = importer.tidy(A.cfg(), b.values, bad)
        if bad:
            raise HTTPException(400, "; ".join(bad))
        refused = [k for k in b.values if c is not None and k in store.FIELDS and k not in store.OWN_OF_CLIP]
        if refused:
            raise HTTPException(400, f"{', '.join(refused)} of a finished clip is changed in the clip log")
        v |= {k: None for k, x in b.values.items() if x in (None, "", []) and k in store.FIELDS and k not in ("title", "permission", "private", "checked")}
        before = {k: getattr(m, k) for k in v if k in store.FIELDS}
        store_changed, _ = importer.apply(s, A.cfg(), m, v, by_hand=_owner(request))
        store.look(A.cfg(), s.query(MaterialPlace).filter_by(material_id=m.id).all())
        s.flush()
        search.put(s, m, c)
        _audit(s, "material_changed", key, {"before": before, "after": {k: v[k] for k in before}}, _who(request))
        s.commit()
    return {"changed": store_changed}


def _run(action: str, work) -> Dict[str, Any]:
    if not _WRITE.acquire(blocking=False):
        raise HTTPException(409, "an import or a scan is running; wait until it is done")
    try:
        with _app().db() as s:
            try:
                n = work(s)
            except (ValueError, OSError) as exc:
                raise HTTPException(400, str(exc))
            _audit(s, action, "library", {k: v for k, v in n.items() if not isinstance(v, list)})
            s.commit()
        return n
    finally:
        _WRITE.release()


@router.post("/api/materials/import")
def import_files(check: bool = False):
    """Read the files of the settings (library.import_files, inside the content folder), one after the other, all or nothing."""
    cfg = _app().cfg()
    root = _app().workspace_root().resolve()
    files = [(root / str(f)).resolve() for f in store.conf(cfg).get("import_files") or []]
    if not files:
        raise HTTPException(400, "Name the files first: Settings > library > import_files.")
    if any(root not in f.parents for f in files):
        raise HTTPException(400, "the files must lie in the content folder")

    def work(s):
        out: Dict[str, Any] = {"rows": 0, "new": 0, "changed": 0, "same": 0, "kept_yours": 0, "look_alike": [], "unknown_fields": []}
        for f in files:
            if not f.is_file():
                raise ValueError(f"{f.name} is not there yet")
            r = importer.import_file(s, cfg, f, dry=check)
            for k in out:
                out[k] += r[k]
        return out
    return _run("materials_imported", work)


@router.post("/api/materials/scan")
def scan_folders():
    return _run("materials_scanned", lambda s: scan.scan(s, _app().cfg()))


@router.post("/api/materials/look")
def look_again():
    return _run("materials_looked_at", lambda s: store.look(_app().cfg(), s.query(MaterialPlace).all()))


@router.get("/api/materials/export")
def export(request: Request):
    """Every item that is not private, in the form the importer reads."""
    A = _app()
    with A.db() as s:
        return export_rows(s, A.cfg())


def export_rows(s, cfg) -> List[Dict[str, Any]]:
    out = []
    for m, c in s.query(Material, Clip).outerjoin(Clip, Material.clip_id == Clip.id).filter(Material.private.is_(False)).order_by(Material.key):
        row = {"id": m.key, "kind": m.kind, **({"clip": c.clip_id} if c else {}), **{k: getattr(m, k) for k in store.FIELDS if getattr(m, k) not in (None, [], "") and k != "private"},
               "added_on": m.added_on, "added_by": m.added_by, **(m.extra or {}),
               "places": [{k: getattr(p, k) for k in ("root", "path", "role", "size", "sha256") if getattr(p, k)} for p in s.query(MaterialPlace).filter_by(material_id=m.id) if not store.never(cfg, p.path)],
               "used_in": [{"where": u.used_in, **({"link": u.link} if u.link else {}), **({"date": u.used_on} if u.used_on else {})} for u in s.query(MaterialUse).filter_by(material_id=m.id)]}
        out.append({k: v for k, v in row.items() if v not in ([], None)})
    return out
