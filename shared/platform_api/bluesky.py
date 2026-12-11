"""Bluesky through the AT Protocol: an app password (Settings > Keys: BLUESKY_APP_PASSWORD), never the account password.

Links in the text become clickable (rich-text facets with byte offsets, as the protocol requires).
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List

from ._http import ApiError, call, secret

_URL = re.compile(r"https?://[^\s)\]>]+")


def _session(pc: Dict[str, Any]) -> Dict[str, Any]:
    base = (pc.get("base_url") or "https://bsky.social").rstrip("/")
    handle = (pc.get("handle") or "").lstrip("@")
    password = secret("BLUESKY_APP_PASSWORD")
    if not handle or not password:
        raise ApiError("Bluesky needs your handle (Settings > Platforms) and an app password (Settings > Keys, "
                       "BLUESKY_APP_PASSWORD; create one at bsky.app > Settings > App passwords).")
    s = call("POST", f"{base}/xrpc/com.atproto.server.createSession", {"identifier": handle, "password": password})
    return {"base": base, "did": s["did"], "handle": s.get("handle", handle), "jwt": s["accessJwt"]}


def facets(text: str) -> List[Dict[str, Any]]:
    """Link facets: byte ranges in UTF-8, which is what Bluesky counts."""
    out = []
    for m in _URL.finditer(text):
        url = m.group(0).rstrip(".,;:!?")
        start = len(text[: m.start()].encode())
        out.append({"index": {"byteStart": start, "byteEnd": start + len(url.encode())},
                    "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}]})
    return out


def check(pc: Dict[str, Any]) -> Dict[str, Any]:
    s = _session(pc)
    return {"ok": True, "account": s["handle"]}


def post(text: str, pc: Dict[str, Any]) -> Dict[str, Any]:
    limit = int(pc.get("char_limit", 300))
    if len(text) > limit:
        raise ApiError(f"the post is {len(text)} characters; Bluesky allows {limit}")
    s = _session(pc)
    record = {"$type": "app.bsky.feed.post", "text": text,
              "createdAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")}
    f = facets(text)
    if f:
        record["facets"] = f
    r = call("POST", f"{s['base']}/xrpc/com.atproto.repo.createRecord",
             {"repo": s["did"], "collection": "app.bsky.feed.post", "record": record}, token=s["jwt"])
    rkey = r["uri"].rsplit("/", 1)[-1]
    return {"url": f"https://bsky.app/profile/{s['handle']}/post/{rkey}", "id": r["uri"]}
