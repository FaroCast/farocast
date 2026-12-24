"""Vimeo through its API with a personal access token (Settings > Keys: VIMEO_ACCESS_TOKEN).

Create an app at developer.vimeo.com/apps and generate an "Authenticated (you)" token with the scopes public, private,
upload, edit and video_files. Uploads use the tus protocol in parts and are confirmed by size; your plan's upload
limits still apply.
"""
from __future__ import annotations

import pathlib
import re
from typing import Any, Dict, List, Optional

from ._http import ApiError, NotConnected, call, int_or_none, secret, send

API = "https://api.vimeo.com"
ACCEPT = "application/vnd.vimeo.*+json;version=3.4"


def _token() -> str:
    t = secret("VIMEO_ACCESS_TOKEN")
    if not t:
        raise NotConnected("Vimeo needs a personal access token with the upload scope (Settings > Keys, VIMEO_ACCESS_TOKEN). "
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


# ---------- reading numbers and comments back ----------

_ID = re.compile(r"vimeo\.com/(?:[^?#]*/)?(\d{5,})")


def video_id(url: str) -> Optional[str]:
    m = _ID.search(url or "")
    return m.group(1) if m else None


def metrics(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {views (plays), reactions (likes), comments}} for each video."""
    tok = _token()
    out: Dict[str, Dict[str, Any]] = {}
    for u in urls:
        vid = video_id(u)
        if not vid:
            out[u] = {"error": "no Vimeo video id in the link"}
            continue
        try:
            d = call("GET", f"{API}/videos/{vid}?fields=stats.plays,metadata.connections.comments.total,"
                     "metadata.connections.likes.total", token=tok, headers={"Accept": ACCEPT})
        except ApiError as exc:
            out[u] = {"error": str(exc)}
            continue
        con = ((d.get("metadata") or {}).get("connections")) or {}
        out[u] = {"views": int_or_none((d.get("stats") or {}).get("plays")),
                  "reactions": int_or_none((con.get("likes") or {}).get("total")),
                  "comments": int_or_none((con.get("comments") or {}).get("total"))}
    return out


def comments(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {"comments": [...], "count": n}}: a video's comments and the replies under each."""
    tok = _token()
    me = call("GET", f"{API}/me?fields=uri", token=tok, headers={"Accept": ACCEPT}).get("uri")
    fields = "uri,text,created_on,user.name,user.link,user.uri,metadata.connections.replies.total"
    out: Dict[str, Dict[str, Any]] = {}
    for u in urls:
        vid = video_id(u)
        if not vid:
            out[u] = {"error": "no Vimeo video id in the link"}
            continue

        def row(c, parent, vid=vid):
            cid = str(c.get("uri", "")).rstrip("/").split("/")[-1]
            who = c.get("user") or {}
            return {"external_id": cid, "url": f"https://vimeo.com/{vid}#comment_{cid}", "parent_external_id": parent,
                    "author_name": who.get("name"), "author_url": who.get("link"),
                    "author_is_me": bool(me and who.get("uri") == me), "text": c.get("text") or "",
                    "posted_at": c.get("created_on")}
        try:
            d = call("GET", f"{API}/videos/{vid}/comments?per_page=100&fields={fields}", token=tok, headers={"Accept": ACCEPT})
            rows: List[Dict[str, Any]] = []
            for c in d.get("data") or []:
                r = row(c, None)
                rows.append(r)
                if int(((((c.get("metadata") or {}).get("connections") or {}).get("replies")) or {}).get("total") or 0):
                    rr = call("GET", f"{API}{c['uri']}/replies?per_page=100&fields={fields}", token=tok, headers={"Accept": ACCEPT})
                    rows += [row(x, r["external_id"]) for x in rr.get("data") or []]
            out[u] = {"comments": rows, "count": int(d.get("total") or len(rows))}
        except ApiError as exc:
            out[u] = {"error": str(exc)}
    return out
