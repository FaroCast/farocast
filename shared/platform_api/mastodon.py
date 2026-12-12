"""Mastodon (and compatible servers) through its REST API with an access token (Settings > Keys: MASTODON_TOKEN).

Create the token on your server: Preferences > Development > New application, scope write:statuses (and read:accounts
for the connection check). Numbers and replies of public posts are read without any token.
"""
from __future__ import annotations

import hashlib
import html
import re
from typing import Any, Dict, List

from ._http import ApiError, call, secret


def _base(pc: Dict[str, Any]) -> str:
    base = (pc.get("base_url") or "").rstrip("/")
    if not base.startswith("https://"):
        raise ApiError("Mastodon needs your server's address, e.g. https://mastodon.social (Settings > Platforms).")
    return base


def _token() -> str:
    t = secret("MASTODON_TOKEN")
    if not t:
        raise ApiError("Mastodon needs an access token (Settings > Keys, MASTODON_TOKEN).")
    return t


def check(pc: Dict[str, Any]) -> Dict[str, Any]:
    me = call("GET", f"{_base(pc)}/api/v1/accounts/verify_credentials", token=_token())
    return {"ok": True, "account": me.get("acct")}


def post(text: str, pc: Dict[str, Any]) -> Dict[str, Any]:
    limit = int(pc.get("char_limit", 500))
    if len(text) > limit:
        raise ApiError(f"the post is {len(text)} characters; this server allows {limit}")
    # The same text never posts twice, even when a run is retried after a timeout.
    key = hashlib.sha256(text.encode()).hexdigest()[:32]
    r = call("POST", f"{_base(pc)}/api/v1/statuses", {"status": text, "visibility": "public"}, token=_token(),
             headers={"Idempotency-Key": key})
    return {"url": r.get("url"), "id": r.get("id")}


# ---------- reading numbers and replies (public statuses, no token) ----------
# A token is never sent for these reads: the posting token only has write:statuses, and a token without
# read:statuses would be refused, while public statuses need none.

_STATUS_URL = re.compile(r"^(https://[^/]+)/(?:@[^/]+|users/[^/]+/statuses)/(\d+)")
_TAG = re.compile(r"<[^>]+>")


def _status_ref(url: str, pc: Dict[str, Any]):
    """(server, status id) from a post link on your own server, such as https://mastodon.social/@alex/1123."""
    m = _STATUS_URL.match(url or "")
    if not m:
        raise ApiError("not a Mastodon post link")
    return m.group(1), m.group(2)


def _plain(content: str) -> str:
    text = re.sub(r"<br\s*/?>|</p>\s*<p>", "\n", content or "")
    return html.unescape(_TAG.sub("", text)).strip()


def metrics(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {reactions (favourites), reposts (boosts), comments (replies)}} from GET /api/v1/statuses/:id."""
    out: Dict[str, Dict[str, Any]] = {}
    for u in urls:
        try:
            server, sid = _status_ref(u, pc)
            st = call("GET", f"{server}/api/v1/statuses/{sid}")
        except ApiError as exc:
            out[u] = {"error": str(exc)}
            continue
        out[u] = {"reactions": st.get("favourites_count"), "reposts": st.get("reblogs_count"),
                  "comments": st.get("replies_count")}
    return out


def comments(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {"comments": [...], "count": n}} from GET /api/v1/statuses/:id/context (the replies below the post)."""
    out: Dict[str, Dict[str, Any]] = {}
    for u in urls:
        try:
            server, sid = _status_ref(u, pc)
            st = call("GET", f"{server}/api/v1/statuses/{sid}")
            ctx = call("GET", f"{server}/api/v1/statuses/{sid}/context")
        except ApiError as exc:
            out[u] = {"error": str(exc)}
            continue
        me = (st.get("account") or {}).get("id")
        rows = []
        for d in ctx.get("descendants") or []:
            a = d.get("account") or {}
            rows.append({"external_id": str(d.get("id")), "url": d.get("url") or d.get("uri"),
                         "parent_external_id": str(d.get("in_reply_to_id")) if d.get("in_reply_to_id") else str(sid),
                         "author_name": a.get("display_name") or a.get("acct"), "author_url": a.get("url"),
                         "author_is_me": bool(me) and a.get("id") == me, "text": _plain(d.get("content")),
                         "posted_at": d.get("created_at"), "reactions": d.get("favourites_count")})
        out[u] = {"comments": rows, "count": st.get("replies_count", len(rows))}
    return out
