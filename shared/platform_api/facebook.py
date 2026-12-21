"""A Facebook Page through Meta's Graph API with a Page access token (Settings > Keys: FACEBOOK_PAGE_ACCESS_TOKEN) and
the Page's id in settings (platforms.facebook.page_id).

Text posts go to /{page-id}/feed. Videos go up in parts on graph-video.facebook.com (start, transfer, finish), so a
file on your computer is enough. Your own Meta app in development mode can post for people with a role on it, which
is you; no app review is needed for your own Page. docs/platforms.md explains how to get a Page token that does not
expire.
"""
from __future__ import annotations

import json
import pathlib
from typing import Any, Dict

from ._http import ApiError, call, multipart, secret, send


def graph(pc: Dict[str, Any], host: str = "graph.facebook.com") -> str:
    return f"https://{host}/" + str((pc.get("api") or {}).get("graph_version") or "v23.0")


def _ids(pc: Dict[str, Any]) -> tuple:
    page, tok = str(pc.get("page_id") or "").strip(), secret("FACEBOOK_PAGE_ACCESS_TOKEN")
    if not page or not tok:
        raise ApiError("Facebook needs your Page's id (Settings > Platforms, page_id) and a Page access token "
                       "(Settings > Keys, FACEBOOK_PAGE_ACCESS_TOKEN). docs/platforms.md explains how.")
    return page, tok


def check(pc: Dict[str, Any]) -> Dict[str, Any]:
    page, tok = _ids(pc)
    d = call("GET", f"{graph(pc)}/{page}?fields=name,link&access_token={tok}")
    return {"ok": True, "account": d.get("name"), "link": d.get("link")}


def post(text: str, pc: Dict[str, Any]) -> Dict[str, Any]:
    page, tok = _ids(pc)
    limit = int(pc.get("char_limit", 63206))
    if len(text) > limit:
        raise ApiError(f"the post is {len(text)} characters; Facebook allows {limit}")
    r = call("POST", f"{graph(pc)}/{page}/feed", form={"message": text, "access_token": tok})
    return {"id": r["id"], "url": f"https://www.facebook.com/{r['id']}"}


def upload(path: pathlib.Path, meta: Dict[str, Any], pc: Dict[str, Any]) -> Dict[str, Any]:
    page, tok = _ids(pc)
    base = f"{graph(pc, 'graph-video.facebook.com')}/{page}/videos"
    size = path.stat().st_size
    st = call("POST", base, form={"upload_phase": "start", "file_size": str(size), "access_token": tok})
    sid, vid = st["upload_session_id"], st["video_id"]
    start, end = int(st["start_offset"]), int(st["end_offset"])
    with path.open("rb") as f:
        while start < end:
            f.seek(start)
            body, ctype = multipart({"upload_phase": "transfer", "upload_session_id": sid, "start_offset": str(start),
                                     "access_token": tok}, "video_file_chunk", path.name, f.read(end - start))
            _, _, raw = send("POST", base, body, {"Content-Type": ctype, "Accept": "application/json"})
            t = json.loads(raw or b"{}")
            start, end = int(t["start_offset"]), int(t["end_offset"])
    call("POST", base, form={"upload_phase": "finish", "upload_session_id": sid, "access_token": tok,
                             "title": meta["title"][:255], "description": meta.get("description") or ""})
    return {"id": vid, "url": f"https://www.facebook.com/{page}/videos/{vid}", "privacy": "public"}
