"""Looks through the folders named in library.folders and writes down what lies there. It reads names and sizes, and moves or changes no file.

A file in a folder named like a clip of the clip log is a place of that clip. A file whose name (without -wide or -upright) is the id of an item is a place
of that item. A file that is gone from one folder and lies in another with the same name and size has moved, and gets a second place. The rest are new items.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import pathlib
import re
import time
from typing import Any, Dict, Optional, Tuple

from db.clips import Clip
from db.materials import KINDS, Material, MaterialPlace
from materials import search, store

TYPES = {"recording": ".mp4 .mov .mkv .avi .webm .m4v .mts", "song": ".mp3 .m4a .wav .flac .ogg .opus .aac", "photo": ".jpg .jpeg .png .webp .heic .tif .tiff",
         "document": ".pdf .docx .doc .odt .epub .pptx"}
KIND_OF = {e: k for k, v in TYPES.items() for e in v.split()}
_SHAPE = re.compile(r"[-_ ](wide|upright|vertical|square|cover)$", re.I)


def sha256(f: pathlib.Path) -> str:
    h = hashlib.sha256()
    with f.open("rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _walk(cfg, base: pathlib.Path, folder: str, skipped: Dict[str, int], skip=()):
    """(path below the root, size) of every file that may be looked at. Hidden names, links and names on the never list are not entered."""
    young = time.time() - 60 * float(store.conf(cfg).get("settle_minutes", 10))
    for d, dirs, files in os.walk(base / folder):
        rel = pathlib.Path(d).relative_to(base)
        closed = [x for x in dirs if not x.startswith(".") and store.never(cfg, str(rel / x))]
        skipped["by_name"] += len(closed)
        dirs[:] = sorted(x for x in dirs if not x.startswith((".", "$")) and x not in closed and x not in skip and not os.path.islink(os.path.join(d, x)))
        for f in sorted(files):
            p = rel / f
            if f.startswith(".") or os.path.splitext(f)[1].lower() not in KIND_OF and not f.lower().endswith(".srt"):
                continue
            if store.never(cfg, str(p)):
                skipped["by_name"] += 1
                continue
            try:
                st = os.lstat(base / p)
            except OSError:
                continue
            if st.st_mtime > young:
                skipped["still_changing"] += 1
            elif os.path.isfile(base / p) and not os.path.islink(base / p):
                yield p, st.st_size


def _title(stem: str) -> str:
    t = re.sub(r"[_\s]+|-(?=\S)", " ", stem).strip()
    return (t[:1].upper() + t[1:])[:512] or stem


def scan(s, cfg, *, root: str = "", folder: str = "", kind: str = "", by: str = "scan", hash_mb: float = 0, dry: bool = False) -> Dict[str, Any]:
    """Scan one folder, or every folder of the settings. The caller commits."""
    jobs = [{"root": root, "path": folder, "kind": kind}] if root else list(store.conf(cfg).get("folders") or [])
    if not jobs:
        raise ValueError("name the folders under library.folders in the settings, or give a root")
    rs, n = store.roots(cfg), {"files": 0, "new": 0, "places": 0, "moved": 0, "by_name": 0, "still_changing": 0, "not_known": 0, "not_there": [], "left": []}
    if not dry:
        store.link_clips(s)
    clips = {c.clip_id: c for c in s.query(Clip)}
    of_clip = {m.clip_id: m for m in s.query(Material).filter(Material.clip_id.isnot(None))}
    items = {m.key: m for m in s.query(Material)}
    known = {(p.root, p.path): p for p in s.query(MaterialPlace)}
    if not dry:
        store.look(cfg, list(known.values()))
    touched: Dict[Any, Material] = {}
    for j in jobs:
        name, where = str(j.get("root") or ""), str(j.get("path") or "")
        if name not in rs or (j.get("kind") and j["kind"] not in KINDS):
            raise ValueError(f"library.folders names a root or a kind that does not exist: {name} {j.get('kind') or ''}".strip())
        if not store.there(rs[name]) or not (rs[name] / where).is_dir():
            n["not_there"].append(f"{name}: {where or '/'}")
            continue
        if ".." in pathlib.Path(where).parts or store.never(cfg, where):
            raise ValueError("this folder is not looked at")
        for p, size in _walk(cfg, rs[name], where, n, j.get("skip") or ()):
            n["files"] += 1
            path, ext = str(p), p.suffix.lower()
            if (name, path) in known:
                continue
            m, role = _whose(p, clips, of_clip, items)
            if role == "skip" or (m is None and ext == ".srt"):
                continue
            if m is None:
                old = next((q for q in known.values() if q.state == "missing" and q.size == size and pathlib.Path(q.path).name == p.name), None)
                if old is not None:
                    m, role = next(x for x in items.values() if x.id == old.material_id), old.role
                    n["moved"] += 1
            if m is None and j.get("known_only"):
                n["not_known"] += 1
                continue
            if m is None:
                k = KIND_OF[ext]
                if j.get("kind") and (k in ("recording", "song")) == (j["kind"] not in ("photo", "document")):
                    k = j["kind"]  # a photo in a folder of recordings stays a photo
                stem = _SHAPE.sub("", p.stem)
                key = "file-" + re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")[:90] + "-" + hashlib.sha256(f"{name}/{p.parent}/{stem}".encode()).hexdigest()[:6]
                m = items.get(key)
                if m is None:
                    n["new"] += 1
                    n["left"].append(path) if dry else None
                    m = items[key] = Material(key=key, kind=k, title=_title(stem), topics=list(j.get("topics") or []) or None, added_on=dt.date.today().isoformat(), added_by=by, permission=j.get("permission") or "unknown")
                    if not dry:
                        s.add(m)
                        s.flush()
                shape = _SHAPE.search(p.stem)
                role = shape.group(1).lower() if shape else "main"
            n["places"] += 1
            if dry:
                continue
            q = MaterialPlace(material_id=m.id, root=name, path=path, role=role, size=size, state="seen", seen_at=dt.datetime.now(dt.timezone.utc),
                              sha256=sha256(rs[name] / p) if hash_mb and size <= hash_mb * 1e6 else None)
            s.add(q)
            known[(name, path)] = q
            touched[m.id] = m
    s.flush()
    for m in touched.values():
        search.put(s, m, s.get(Clip, m.clip_id) if m.clip_id else None)
    return n


def _whose(p: pathlib.Path, clips, of_clip, items) -> Tuple[Optional[Material], str]:
    """The item a file belongs to by its name, and which version of it the file is."""
    ext, stem = p.suffix.lower(), p.stem.lower()
    cid = next((x for x in [p.stem, *reversed(p.parts[:-1])] if x in clips), None)
    if cid and KIND_OF.get(ext) == "photo" and "cover" not in stem:
        return None, "skip"  # title cards and single frames a clip was made from
    if cid and clips[cid].id in of_clip:
        role = "text" if ext == ".srt" else "cover" if KIND_OF.get(ext) == "photo" else "main" if stem in ("clip", "section", cid.lower()) else "version"
        return of_clip[clips[cid].id], role
    shape = _SHAPE.search(p.stem)
    m = items.get(_SHAPE.sub("", p.stem))
    return (m, shape.group(1).lower() if shape else "main") if m is not None else (None, "main")
