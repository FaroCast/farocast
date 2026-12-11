"""Files view (Studio > Files): browse, read, edit and search the workspace folder like an editor.

Every path is checked to stay inside the workspace root. A save backs the old file up first, refuses to overwrite a
file that changed on disk since it was opened, writes atomically and records an audit event. Nothing is ever deleted:
"delete" moves the file to the trash folder. What the tree hides and what opens as text are settings (`files:`).
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import hashlib
import json
import mimetypes
import os
import pathlib
import shutil
import subprocess
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

router = APIRouter()


def _app():
    from studio_api import app as A  # late import: app imports this module
    return A


def _fc(c: Dict[str, Any]) -> Dict[str, Any]:
    return c.get("files") or {}


def _root(c: Optional[Dict[str, Any]] = None) -> pathlib.Path:
    return _app().workspace_root(c).resolve()


def _hidden(name: str, c: Dict[str, Any]) -> bool:
    fc = _fc(c)
    if name in (fc.get("hidden_dirs") or []):
        return True
    return any(fnmatch.fnmatch(name, pat) for pat in (fc.get("hidden_files") or []))


def _safe(rel: str, c: Dict[str, Any], must_exist: bool = True) -> pathlib.Path:
    """The absolute path of `rel` inside the workspace; refuses anything outside it or hidden by settings."""
    root = _root(c)
    rel = (rel or "").strip().lstrip("/")
    p = (root / rel).resolve()
    if p != root and root not in p.parents:
        raise HTTPException(400, "that path is outside the workspace")
    for part in p.relative_to(root).parts:
        if _hidden(part, c):
            raise HTTPException(403, f"{part} is hidden in Settings > Files")
    if must_exist and not p.exists():
        raise HTTPException(404, f"{rel or '/'} does not exist")
    return p


def _rel(p: pathlib.Path, root: Optional[pathlib.Path] = None) -> str:
    return str(p.relative_to(root or _root()))


def _is_text(p: pathlib.Path, c: Dict[str, Any]) -> bool:
    ext = [e.lower() for e in (_fc(c).get("text_ext") or [])]
    return p.suffix.lower() in ext or p.name.lower() in ext or (not p.suffix and p.stat().st_size < 200_000)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _git_status(root: pathlib.Path, c: Dict[str, Any]) -> Dict[str, str]:
    """{relative path: status letter} from `git status`, empty when the folder is not a repository."""
    if not _fc(c).get("git_status", True) or not (root / ".git").exists():
        return {}
    try:
        out = subprocess.run(["git", "-C", str(root), "status", "--porcelain=v1", "-z", "--untracked-files=all"],
                             capture_output=True, timeout=int(_fc(c).get("git_timeout_s", 8)), check=True).stdout
    except (subprocess.SubprocessError, OSError):
        return {}
    res: Dict[str, str] = {}
    items = out.decode("utf-8", "replace").split("\0")
    i = 0
    while i < len(items):
        it = items[i]
        if len(it) > 3:
            code, path = it[:2], it[3:]
            res[path] = "A" if code == "??" else ("M" if "M" in code else code.strip()[:1] or "M")
            if code[0] in "RC":
                i += 1  # the next item is the old name
        i += 1
    return res


_PROJECTS: Dict[str, Any] = {"at": 0.0, "data": {}}


@router.get("/api/files/projects")
def projects():
    """Top-level project folders with their Library stage, so the tree can mark them. Cached for a minute,
    because reading every project takes a few seconds on a large workspace."""
    import time
    A = _app()
    c = A.cfg()
    if time.time() - _PROJECTS["at"] > float(_fc(c).get("projects_cache_s", 60)):
        from studio_api import library as Lb
        _PROJECTS["data"] = {p["slug"]: {"stage": p.get("stage"), "title": p.get("title"),
                                         "live": (p.get("counts") or {}).get("live", 0), "posts": (p.get("counts") or {}).get("posts", 0)}
                             for p in Lb.scan(c) if not p.get("parent")}
        _PROJECTS["at"] = time.time()
    return _PROJECTS["data"]


@router.get("/api/files/tree")
def tree(path: str = "", git: bool = True):
    """One folder level: folders first, then files. Lazy, so a large workspace opens quickly."""
    A = _app()
    c = A.cfg()
    d = _safe(path, c)
    if not d.is_dir():
        raise HTTPException(400, "not a folder")
    root = _root(c)
    status = _git_status(root, c) if git else {}
    entries = []
    for e in d.iterdir():
        if _hidden(e.name, c) or e.is_symlink() and root not in e.resolve().parents:
            continue
        rel = _rel(e, root)
        try:
            st = e.stat()
        except OSError:
            continue
        item: Dict[str, Any] = {"name": e.name, "path": rel, "dir": e.is_dir(), "size": st.st_size,
                                "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")}
        if e.is_dir():
            pre = rel + "/"
            item["changed"] = sum(1 for k in status if k.startswith(pre))
        elif rel in status:
            item["git"] = status[rel]
        entries.append(item)
    entries.sort(key=lambda x: (not x["dir"], x["name"].lower()))
    return {"path": _rel(d, root) if d != root else "", "root": root.name, "entries": entries}


@router.get("/api/files/read")
def read(path: str):
    A = _app()
    c = A.cfg()
    f = _safe(path, c)
    if f.is_dir():
        raise HTTPException(400, "that is a folder")
    st = f.stat()
    mime = mimetypes.guess_type(f.name)[0] or ""
    info = {"path": _rel(f), "name": f.name, "size": st.st_size, "mime": mime,
            "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")}
    if not _is_text(f, c):
        return {**info, "kind": "image" if mime.startswith("image/") else "pdf" if mime == "application/pdf" else "binary"}
    limit = int(_fc(c).get("max_text_bytes", 2_000_000))
    if st.st_size > limit:
        return {**info, "kind": "too_large", "limit": limit}
    b = f.read_bytes()
    try:
        text = b.decode("utf-8")
    except UnicodeDecodeError:
        return {**info, "kind": "binary"}
    return {**info, "kind": "text", "text": text, "sha": _sha(b)}


@router.get("/api/files/raw")
def raw(path: str, thumb: bool = False):
    A = _app()
    c = A.cfg()
    f = _safe(path, c)
    if f.is_dir():
        raise HTTPException(400, "that is a folder")
    if thumb and f.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
        # the settings loader has already expanded ${FAROCAST_HOME}; thumbnails never go into the workspace
        tdir = pathlib.Path(_fc(c).get("thumbs_dir") or pathlib.Path(c["storage"]["backups_dir"]).parent / "thumbs").expanduser()
        t = tdir / (hashlib.sha1(str(f).encode()).hexdigest() + ".jpg")
        if not t.exists() or t.stat().st_mtime < f.stat().st_mtime:
            from PIL import Image
            t.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(f) as im:
                im.thumbnail((int(_fc(c).get("thumb_px", 480)),) * 2)
                im.convert("RGB").save(t, quality=82)
        return FileResponse(t)
    return FileResponse(f, media_type=mimetypes.guess_type(f.name)[0] or "application/octet-stream")


def _backup(f: pathlib.Path, c: Dict[str, Any]) -> str:
    base = pathlib.Path(c["storage"]["backups_dir"]).expanduser() / "files" / dt.datetime.now().strftime("%Y%m%d")
    dest = base / (_rel(f) + "." + dt.datetime.now().strftime("%H%M%S"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(f, dest)
    return str(dest)


def _audit(action: str, path: str, after: Optional[Dict[str, Any]] = None) -> None:
    A = _app()
    with A.db() as s:
        s.add(A.ledger.AuditEvent(actor="studio:files", action=action, entity_type="file", entity_id=path, after=after or {}))
        s.commit()


class Save(BaseModel):
    path: str
    text: str
    base_sha: Optional[str] = None  # the sha the editor opened; None only for a new file


@router.put("/api/files/write")
def write(b: Save):
    A = _app()
    c = A.cfg()
    f = _safe(b.path, c, must_exist=False)
    if f.is_dir():
        raise HTTPException(400, "that is a folder")
    backup = None
    if f.exists():
        cur = f.read_bytes()
        if b.base_sha and _sha(cur) != b.base_sha:
            raise HTTPException(409, "the file changed on disk since you opened it; reload it or keep your copy")
        if not b.base_sha:
            raise HTTPException(409, "a file with that name already exists")
        if cur == b.text.encode("utf-8"):
            return {"path": _rel(f), "sha": b.base_sha, "saved": False}
        backup = _backup(f, c)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.name}.cf-tmp")
    tmp.write_bytes(b.text.encode("utf-8"))
    os.replace(tmp, f)
    data = f.read_bytes()
    _audit("file_saved", _rel(f), {"bytes": len(data), "backup": backup})
    st = f.stat()
    return {"path": _rel(f), "sha": _sha(data), "saved": True, "backup": backup,
            "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")}


class NewEntry(BaseModel):
    path: str
    dir: bool = False


@router.post("/api/files/new")
def new(b: NewEntry):
    A = _app()
    c = A.cfg()
    p = _safe(b.path, c, must_exist=False)
    if p.exists():
        raise HTTPException(409, f"{b.path} already exists")
    if b.dir:
        p.mkdir(parents=True)
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("", encoding="utf-8")
    _audit("folder_created" if b.dir else "file_created", _rel(p))
    return {"path": _rel(p), "dir": b.dir}


class Move(BaseModel):
    src: str
    dest: str


@router.post("/api/files/move")
def move(b: Move):
    A = _app()
    c = A.cfg()
    s, d = _safe(b.src, c), _safe(b.dest, c, must_exist=False)
    if s == _root(c):
        raise HTTPException(400, "the workspace itself cannot be moved")
    if d == s or s in d.parents:
        raise HTTPException(400, "a folder cannot be moved into itself")
    if d.exists():
        raise HTTPException(409, f"{b.dest} already exists")
    d.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(s), str(d))
    _audit("file_moved", _rel(d), {"from": b.src})
    return {"path": _rel(d)}


class Trash(BaseModel):
    path: str


@router.post("/api/files/trash")
def trash(b: Trash):
    """Moves a file or folder into the trash folder (never a real delete); the answer says where it went."""
    A = _app()
    c = A.cfg()
    p = _safe(b.path, c)
    if p == _root():
        raise HTTPException(400, "the workspace itself cannot be trashed")
    tdir = pathlib.Path(c["storage"]["backups_dir"]).expanduser().parent / "trash" / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = tdir / _rel(p)
    dest.parent.mkdir(parents=True, exist_ok=True)
    rel = _rel(p)
    shutil.move(str(p), str(dest))
    _audit("file_trashed", rel, {"kept_at": str(dest)})
    return {"path": rel, "kept_at": str(dest)}


@router.get("/api/files/search")
def search(q: str, content: bool = False):
    """File names containing every word of q; with content=true, lines containing q (via ripgrep when present)."""
    A = _app()
    c = A.cfg()
    root = _root(c)
    limit = int(_fc(c).get("search_limit", 200))
    words = [w for w in q.lower().split() if w]
    if not words:
        return {"files": [], "lines": []}
    if content:
        lines: List[Dict[str, Any]] = []
        excl: List[str] = []
        for h in (_fc(c).get("hidden_dirs") or []):
            excl += ["--glob", f"!**/{h}/**"]
        for h in (_fc(c).get("hidden_files") or []):
            excl += ["--glob", f"!{h}"]
        rg = shutil.which("rg")
        if rg:
            try:
                out = subprocess.run([rg, "--json", "-i", "-F", "--max-count", "5", "--max-filesize", "2M", *excl, q, str(root)],
                                     capture_output=True, timeout=20).stdout.decode("utf-8", "replace")
            except subprocess.SubprocessError:
                out = ""
            for ln in out.splitlines():
                try:
                    m = json.loads(ln)
                except ValueError:
                    continue
                if m.get("type") == "match":
                    d = m["data"]
                    p = pathlib.Path(d["path"]["text"])
                    lines.append({"path": str(p.relative_to(root)), "line": d["line_number"],
                                  "text": d["lines"].get("text", "").strip()[:240]})
                    if len(lines) >= limit:
                        break
        return {"files": [], "lines": lines}
    files = []
    for dp, dn, fn in os.walk(root):
        dn[:] = sorted(d for d in dn if not _hidden(d, c))
        for n in fn:
            if _hidden(n, c):
                continue
            rel = os.path.relpath(os.path.join(dp, n), root)
            low = rel.lower()
            if all(w in low for w in words):
                # names that match first, then text files (posts, notes) before images and PDFs, then shorter paths
                text_first = 0 if pathlib.Path(n).suffix.lower() in {".md", ".markdown", ".txt", ".yaml", ".yml"} else 1
                files.append({"path": rel, "name": n, "score": (0 if words[-1] in n.lower() else 1, text_first, len(rel))})
        if len(files) >= limit * 4:
            break
    files.sort(key=lambda x: x["score"])
    return {"files": [{"path": f["path"], "name": f["name"]} for f in files[:limit]], "lines": []}


@router.get("/api/files/images")
def images(project: Optional[str] = None, offset: int = 0, limit: int = 60):
    """Images inside the project folders (newest first), for the Media page."""
    A = _app()
    c = A.cfg()
    root = _root(c)
    ext = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
    base = _safe(project, c) if project else root
    found = []
    for dp, dn, fn in os.walk(base):
        dn[:] = [d for d in dn if not _hidden(d, c) and d != ".thumbs"]
        for n in fn:
            if pathlib.Path(n).suffix.lower() in ext:
                p = pathlib.Path(dp) / n
                try:
                    st = p.stat()
                except OSError:
                    continue
                rel = str(p.relative_to(root))
                found.append({"path": rel, "name": n, "project": rel.split("/")[0] if "/" in rel else None,
                              "bytes": st.st_size, "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")})
    found.sort(key=lambda x: x["modified"], reverse=True)
    return {"total": len(found), "items": found[offset:offset + limit]}
