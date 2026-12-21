"""Vimeo through its API with a personal access token (Settings > Keys: VIMEO_ACCESS_TOKEN).

Create an app at developer.vimeo.com/apps and generate an "Authenticated (you)" token with the scopes public, private,
upload, edit and video_files. Uploads use the tus protocol in parts and are confirmed by size; your plan's upload
limits still apply.
"""
from __future__ import annotations

import pathlib
from typing import Any, Dict

from ._http import ApiError, call, secret, send

API = "https://api.vimeo.com"
ACCEPT = "application/vnd.vimeo.*+json;version=3.4"


def _token() -> str:
    t = secret("VIMEO_ACCESS_TOKEN")
    if not t:
        raise ApiError("Vimeo needs a personal access token with the upload scope (Settings > Keys, VIMEO_ACCESS_TOKEN). "
                       "docs/platforms.md explains how to make one.")
    return t


def check(pc: Dict[str, Any]) -> Dict[str, Any]:
    tok = _token()
    me = call("GET", f"{API}/me", token=tok, headers={"Accept": ACCEPT})
    scopes = str((call("GET", f"{API}/oauth/verify", token=tok, headers={"Accept": ACCEPT}) or {}).get("scope", ""))
    out = {"ok": True, "account": me.get("name"), "scopes": scopes}
    if "upload" not in scopes.split():
        out["warning"] = "this token has no upload scope; generate a new one with upload ticked"
    return out


def upload(path: pathlib.Path, meta: Dict[str, Any], pc: Dict[str, Any]) -> Dict[str, Any]:
    tok = _token()
    a = pc.get("api") or {}
    size = path.stat().st_size
    privacy = meta.get("privacy") or a.get("privacy") or "anybody"
    created = call("POST", f"{API}/me/videos", {"upload": {"approach": "tus", "size": size}, "name": meta["title"][:128],
                                                "description": meta.get("description") or "", "privacy": {"view": privacy}},
                   token=tok, headers={"Accept": ACCEPT})
    link = created["upload"]["upload_link"]
    part = int(float(a.get("chunk_mb") or 32) * 1024 * 1024)
    offset = 0
    with path.open("rb") as f:
        while offset < size:
            f.seek(offset)
            data = f.read(part)
            _, hdrs, _ = send("PATCH", link, data, {"Tus-Resumable": "1.0.0", "Upload-Offset": str(offset),
                                                    "Content-Type": "application/offset+octet-stream", "Accept": ACCEPT})
            offset = int(hdrs.get("upload-offset", offset + len(data)))
    _, hdrs, _ = send("HEAD", link, None, {"Tus-Resumable": "1.0.0", "Accept": ACCEPT})
    if int(hdrs.get("upload-offset", -1)) != size:
        raise ApiError("the Vimeo upload stopped before the whole file was sent")
    vid = created["uri"].rsplit("/", 1)[-1]
    return {"id": vid, "url": created.get("link") or f"https://vimeo.com/{vid}", "privacy": privacy}
