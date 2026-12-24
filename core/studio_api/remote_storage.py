"""Remote workspace (Settings > Folder and storage, and the Files view): pull a bucket or another folder into a local
copy to work on, then keep a change on this computer ("Save locally") or send it back ("Update live").

- Off unless remote_storage.enabled is true and a bucket or folder is named. Nothing is ever deleted on the remote.
- Pull copies text and images into remote_storage.cache_dir. A file changed here since the last pull is never
  overwritten; the pull lists it instead. Point the workspace at that folder to edit it in Files.
- "Save locally" is the Files view's own save (this computer only). "Update live" first shows what will change (a diff
  for text), and writes only after a confirm that names the remote version it was shown; if the remote changed in
  between, it refuses.
- A post that is already published: Update live changes the stored copy only, never the live post on its platform.
Keys come from the key file by the names in settings (access_key_name, secret_key_name) and are never sent back.
"""
from __future__ import annotations

import datetime as dt
import difflib
import fnmatch
import hashlib
import json
import mimetypes
import os
import pathlib
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from storage.remote import RemoteError, RemoteStore, open_store

router = APIRouter()
PUBLISHED_NOTE = ("This post is already published. Update live changes only the stored copy in the remote; the live post "
                  "on its platform stays as it is. Edit it there yourself if it needs the change too.")


def _app():
    from studio_api import app as A
    return A


def _rc(c: Dict[str, Any]) -> Dict[str, Any]:
    return c.get("remote_storage") or {}


def _configured(rc: Dict[str, Any]) -> Optional[str]:
    """None when a remote is set up, else the reason in plain words."""
    if not rc.get("enabled"):
        return "Remote storage is off (remote_storage.enabled)."
    kind = rc.get("kind") or "s3"
    if kind == "s3" and not rc.get("bucket"):
        return "No bucket is named yet (remote_storage.bucket)."
    if kind == "folder" and not rc.get("folder"):
        return "No folder is named yet (remote_storage.folder)."
    return None


def _keys(c: Dict[str, Any], rc: Dict[str, Any]) -> Dict[str, str]:
    """The two key values, by name: the environment first, then Farocast's key file (Settings > Keys)."""
    import cf_config
    names = [n for n in (rc.get("access_key_name"), rc.get("secret_key_name")) if n]
    stored = cf_config.read_env_file(cf_config.secrets_path())
    return {n: os.environ.get(n) or stored.get(n, "") for n in names}


_STORE_FOR_TESTS: Optional[RemoteStore] = None  # tests put a store here; nothing in the app sets it


def store(c: Dict[str, Any]) -> RemoteStore:
    rc = _rc(c)
    why = _configured(rc)
    if why:
        raise HTTPException(400, why)
    if _STORE_FOR_TESTS is not None:
        return _STORE_FOR_TESTS
    try:
        return open_store(rc, _keys(c, rc))
    except RemoteError as exc:
        raise HTTPException(400, str(exc))


def cache_dir(c: Dict[str, Any]) -> pathlib.Path:
    v = _rc(c).get("cache_dir")
    if not v:  # the default: beside the rest of Farocast's data
        import cf_config
        return (cf_config.cf_home() / "remote-workspace").resolve()
    return pathlib.Path(os.path.expanduser(str(v))).resolve()


def _manifest_path(c: Dict[str, Any]) -> pathlib.Path:
    d = cache_dir(c)
    return d.parent / f"{d.name}.manifest.json"  # beside the copy, never inside the workspace


def _manifest(c: Dict[str, Any]) -> Dict[str, Any]:
    try:
        m = json.loads(_manifest_path(c).read_text(encoding="utf-8"))
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_manifest(c: Dict[str, Any], m: Dict[str, Any]) -> None:
    p = _manifest_path(c)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(m, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _wanted(key: str, rc: Dict[str, Any], c: Dict[str, Any]) -> bool:
    """Only text and images are pulled, and nothing the Files view hides (keys, version-control folders)."""
    from studio_api import files as F
    parts = key.split("/")
    if any(F._hidden(p, c) or p.startswith(".") for p in parts):
        return False
    exts = [e.lower() for e in (rc.get("extensions") or [])]
    return not exts or pathlib.Path(key).suffix.lower() in exts or any(fnmatch.fnmatch(parts[-1], e) for e in exts)


def _active(c: Dict[str, Any]) -> bool:
    """True when the workspace is the pulled copy, so a file's path in Files is its key in the remote."""
    root = (c.get("workspace") or {}).get("root")
    if not root:
        return False
    try:
        return pathlib.Path(os.path.expanduser(str(root))).resolve() == cache_dir(c)
    except HTTPException:
        return False


@router.get("/api/storage/status")
def status():
    c = _app().cfg()
    rc = _rc(c)
    why = _configured(rc)
    m = _manifest(c)
    return {"enabled": bool(rc.get("enabled")), "configured": why is None, "why": why, "kind": rc.get("kind") or "s3",
            "label": rc.get("label") or rc.get("bucket") or rc.get("folder") or "", "cache_dir": str(cache_dir(c)),
            "active": why is None and _active(c), "last_pull": m.get("_pulled"), "files": len([k for k in m if not k.startswith("_")]),
            "key_names": [n for n in (rc.get("access_key_name"), rc.get("secret_key_name")) if n] if (rc.get("kind") or "s3") == "s3" else []}


@router.post("/api/storage/check")
def check():
    """Read-only: can the remote be listed with these keys? Lists at most five files."""
    c = _app().cfg()
    s = store(c)
    try:
        few = s.list("", limit=5)
    except RemoteError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "label": s.label, "sample": [e.key for e in few]}


@router.post("/api/storage/pull")
def pull():
    """Copy every text and image file of the remote into the local copy. Local changes since the last pull are kept."""
    A = _app()
    c = A.cfg()
    rc = _rc(c)
    s = store(c)
    dest = cache_dir(c)
    dest.mkdir(parents=True, exist_ok=True)
    m = _manifest(c)
    limit = int(rc.get("max_files", 5000))
    max_bytes = int(rc.get("max_file_bytes", 25_000_000))
    got = {"pulled": [], "unchanged": 0, "kept_local": [], "skipped": [], "too_large": []}
    try:
        entries = s.list("", limit=limit + 1)
    except RemoteError as exc:
        raise HTTPException(502, str(exc))
    if len(entries) > limit:
        got["skipped"].append(f"more than {limit} files; raise remote_storage.max_files to pull the rest")
        entries = entries[:limit]
    for e in entries:
        if not _wanted(e.key, rc, c):
            continue
        if e.size > max_bytes:
            got["too_large"].append(e.key)
            continue
        local = (dest / e.key).resolve()
        if dest not in local.parents:
            got["skipped"].append(e.key)
            continue
        known = m.get(e.key) or {}
        if local.is_file():
            here = _sha(local.read_bytes())
            if known and here != known.get("sha"):
                got["kept_local"].append(e.key)  # changed on this computer since the last pull: never overwritten
                continue
            if known.get("etag") == e.etag and here == known.get("sha"):
                got["unchanged"] += 1
                continue
        try:
            data = s.read(e.key)
        except RemoteError as exc:
            got["skipped"].append(f"{e.key}: {exc}")
            continue
        local.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.with_name(f".{local.name}.cf-tmp")
        tmp.write_bytes(data)
        os.replace(tmp, local)
        m[e.key] = {"etag": e.etag, "sha": _sha(data), "size": len(data), "pulled": _now()}
        got["pulled"].append(e.key)
    m["_pulled"] = _now()
    _save_manifest(c, m)
    _audit("remote_pulled", s.label, {"pulled": len(got["pulled"]), "kept_local": len(got["kept_local"])})
    return {**got, "pulled_count": len(got["pulled"]), "folder": str(dest), "label": s.label}


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _audit(action: str, entity: str, after: Dict[str, Any]) -> None:
    A = _app()
    with A.db() as s:
        s.add(A.ledger.AuditEvent(actor="studio:storage", action=action, entity_type="remote_file", entity_id=entity[:100],
                                  after=after))
        s.commit()


def is_published(text: str, c: Dict[str, Any]) -> bool:
    """A post whose front matter or header names a live link or a live status (the layout settings decide which)."""
    from studio_api import library as Lb
    lay = c.get("layout") or {}
    head, _body, _ = Lb._head(text)
    keyed = {Lb._key(k): v for k, v in head.items()}
    keys = {Lb._key(k) for ks in (lay.get("url_keys") or {}).values() for k in ks if not str(k).lower().startswith("canonical")}
    if any(Lb._url(keyed.get(k)) for k in keys):
        return True
    st = str(keyed.get("status") or "").lower()
    return any(st.startswith(x) for x in (lay.get("live_status") or []))


def _local_file(path: str, c: Dict[str, Any]) -> pathlib.Path:
    from studio_api import files as F
    if not _active(c):
        raise HTTPException(400, f"Files is not working on the pulled copy. Point Settings > Folder and storage > workspace root at {cache_dir(c)} first.")
    f = F._safe(path, c)
    if not f.is_file():
        raise HTTPException(400, "that is not a file")
    return f


def _key_of(f: pathlib.Path, c: Dict[str, Any]) -> str:
    return str(f.relative_to(cache_dir(c))).replace(os.sep, "/")


def _is_text(f: pathlib.Path, c: Dict[str, Any]) -> bool:
    from studio_api import files as F
    return F._is_text(f, c)


@router.get("/api/storage/plan")
def plan(path: str):
    """What Update live would do for one file: the remote's current version, whether it changed since the pull, and a
    diff for text. Reads only."""
    A = _app()
    c = A.cfg()
    f = _local_file(path, c)
    key = _key_of(f, c)
    s = store(c)
    data = f.read_bytes()
    try:
        remote = s.stat(key)
        old = s.read(key) if remote else b""
    except RemoteError as exc:
        raise HTTPException(502, str(exc))
    known = _manifest(c).get(key) or {}
    out: Dict[str, Any] = {"path": path, "key": key, "label": s.label, "bytes": len(data), "new_file": remote is None,
                           "remote_etag": remote.etag if remote else None, "same": remote is not None and old == data,
                           "remote_changed": bool(remote and known and remote.etag != known.get("etag")),
                           "published": False, "published_note": None, "diff": None}
    if _is_text(f, c):
        new_t, old_t = data.decode("utf-8", "replace"), old.decode("utf-8", "replace")
        diff = list(difflib.unified_diff(old_t.splitlines(), new_t.splitlines(), f"{s.label}/{key}", "this computer",
                                         lineterm="", n=2))
        cap = int(_rc(c).get("diff_lines", 400))
        out["diff"] = "\n".join(diff[:cap]) + (f"\n... {len(diff) - cap} more lines" if len(diff) > cap else "")
        out["added"] = sum(1 for x in diff if x.startswith("+") and not x.startswith("+++"))
        out["removed"] = sum(1 for x in diff if x.startswith("-") and not x.startswith("---"))
        if is_published(new_t, c) or (old_t and is_published(old_t, c)):
            out["published"], out["published_note"] = True, PUBLISHED_NOTE
    return out


class Push(BaseModel):
    path: str
    confirm: bool = False
    remote_etag: Optional[str] = None  # the version the plan showed; None for a file that is new in the remote


@router.post("/api/storage/push")
def push(b: Push):
    """Update live: write this computer's copy of one file to the remote, after the plan was shown and confirmed."""
    A = _app()
    c = A.cfg()
    if not b.confirm:
        raise HTTPException(400, "Look at what will change first (the plan), then confirm.")
    f = _local_file(b.path, c)
    key = _key_of(f, c)
    s = store(c)
    try:
        cur = s.stat(key)
    except RemoteError as exc:
        raise HTTPException(502, str(exc))
    if (cur.etag if cur else None) != b.remote_etag:
        raise HTTPException(409, "The remote copy changed after you looked at it. Look again before updating it.")
    data = f.read_bytes()
    try:
        e = s.write(key, data, mimetypes.guess_type(f.name)[0])
    except RemoteError as exc:
        raise HTTPException(502, str(exc))
    m = _manifest(c)
    m[key] = {"etag": e.etag, "sha": _sha(data), "size": len(data), "pulled": _now()}
    _save_manifest(c, m)
    published = _is_text(f, c) and is_published(data.decode("utf-8", "replace"), c)
    _audit("remote_updated", key, {"label": s.label, "bytes": len(data), "published": published})
    return {"ok": True, "key": key, "label": s.label, "etag": e.etag,
            "note": PUBLISHED_NOTE if published else f"Updated {key} in {s.label}."}

