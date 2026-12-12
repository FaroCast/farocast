"""Bluesky through the AT Protocol: an app password (Settings > Keys: BLUESKY_APP_PASSWORD), never the account password.

Links in the text become clickable (rich-text facets with byte offsets, as the protocol requires). Numbers and
replies are read from Bluesky's public AppView (app.bsky.feed.getPosts and getPostThread), which needs no sign-in.
"""
from __future__ import annotations

import datetime as dt
import re
import urllib.parse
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


# ---------- reading numbers and replies (public AppView, no sign-in) ----------

_POST_URL = re.compile(r"https://bsky\.app/profile/([^/?#]+)/post/([^/?#]+)")


def _appview(pc: Dict[str, Any]) -> str:
    return (pc.get("appview_url") or "https://public.api.bsky.app").rstrip("/")


def _at_uri(url: str, pc: Dict[str, Any], dids: Dict[str, str]) -> str:
    """at://<did>/app.bsky.feed.post/<rkey> for a bsky.app post link (the handle is resolved to its DID once)."""
    m = _POST_URL.match(url or "")
    if not m:
        raise ApiError("not a bsky.app post link")
    actor, rkey = m.group(1), m.group(2)
    if not actor.startswith("did:"):
        if actor not in dids:
            q = urllib.parse.urlencode({"handle": actor})
            dids[actor] = call("GET", f"{_appview(pc)}/xrpc/com.atproto.identity.resolveHandle?{q}")["did"]
        actor = dids[actor]
    return f"at://{actor}/app.bsky.feed.post/{rkey}"


def metrics(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {reactions, reposts, comments, shares (quotes)}} through app.bsky.feed.getPosts, 25 posts a call."""
    out: Dict[str, Dict[str, Any]] = {}
    dids: Dict[str, str] = {}
    uris: Dict[str, str] = {}
    for u in urls:
        try:
            uris[_at_uri(u, pc, dids)] = u
        except ApiError as exc:
            out[u] = {"error": str(exc)}
    keys = list(uris)
    for i in range(0, len(keys), 25):
        batch = keys[i:i + 25]
        try:
            r = call("GET", f"{_appview(pc)}/xrpc/app.bsky.feed.getPosts?" + urllib.parse.urlencode([("uris", x) for x in batch]))
        except ApiError as exc:
            out.update({uris[x]: {"error": str(exc)} for x in batch})
            continue
        found = {p.get("uri"): p for p in r.get("posts") or []}
        for x in batch:
            p = found.get(x)
            out[uris[x]] = {"error": "post not found (deleted, or hidden from logged-out readers)"} if p is None else {
                "reactions": p.get("likeCount"), "reposts": p.get("repostCount"), "comments": p.get("replyCount"),
                "shares": p.get("quoteCount"), "quotes": p.get("quoteCount")}
    return out


def comments(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {"comments": [...], "count": n}} from app.bsky.feed.getPostThread, replies of replies included."""
    out: Dict[str, Dict[str, Any]] = {}
    dids: Dict[str, str] = {}
    depth = int(pc.get("reply_depth", 6))
    for u in urls:
        try:
            uri = _at_uri(u, pc, dids)
            q = urllib.parse.urlencode({"uri": uri, "depth": depth, "parentHeight": 0})
            thread = call("GET", f"{_appview(pc)}/xrpc/app.bsky.feed.getPostThread?{q}").get("thread") or {}
        except ApiError as exc:
            out[u] = {"error": str(exc)}
            continue
        root = thread.get("post") or {}
        me = (root.get("author") or {}).get("did")
        rows: List[Dict[str, Any]] = []

        def walk(replies, parent):
            for node in replies or []:
                p = node.get("post") if isinstance(node, dict) else None
                if not p:  # notFoundPost or blockedPost
                    continue
                a, rec = p.get("author") or {}, p.get("record") or {}
                rkey = (p.get("uri") or "").rsplit("/", 1)[-1]
                rows.append({"external_id": p.get("uri"), "url": f"https://bsky.app/profile/{a.get('handle') or a.get('did')}/post/{rkey}",
                             "parent_external_id": parent, "author_name": a.get("displayName") or a.get("handle"),
                             "author_url": f"https://bsky.app/profile/{a.get('handle') or a.get('did')}",
                             "author_is_me": bool(me) and a.get("did") == me, "text": rec.get("text") or "",
                             "posted_at": rec.get("createdAt"), "reactions": p.get("likeCount")})
                walk(node.get("replies"), p.get("uri"))

        walk(thread.get("replies"), root.get("uri"))
        out[u] = {"comments": rows, "count": root.get("replyCount", len(rows))}
    return out
