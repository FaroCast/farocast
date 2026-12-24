"""Instagram Reels through Meta's Graph API: a professional (Business or Creator) account linked to your Facebook Page,
its user id in settings (platforms.instagram.user_id) and a token with instagram_content_publish (Settings > Keys:
INSTAGRAM_ACCESS_TOKEN; the Page token works).

The video goes up with the resumable upload on rupload.facebook.com, so no public URL is needed; Farocast then waits
for Instagram to process it and publishes. Carousels are not sent this way (the API takes images only by public URL).
"""
from __future__ import annotations

import pathlib
import re
import time
from typing import Any, Callable, Dict, List, Optional

from ._http import ApiError, NotConnected, call, int_or_none, secret, send
from .facebook import graph, insights


def _ids(pc: Dict[str, Any]) -> tuple:
    ig, tok = str(pc.get("user_id") or "").strip(), secret("INSTAGRAM_ACCESS_TOKEN")
    if not ig or not tok:
        raise NotConnected("Instagram needs the account's user id (Settings > Platforms, user_id) and a token "
                       "(Settings > Keys, INSTAGRAM_ACCESS_TOKEN). docs/platforms.md explains how.")
    return ig, tok


def check(pc: Dict[str, Any]) -> Dict[str, Any]:
    ig, tok = _ids(pc)
    d = call("GET", f"{graph(pc)}/{ig}?fields=username&access_token={tok}")
    return {"ok": True, "account": "@" + str(d.get("username"))}


def upload(path: pathlib.Path, meta: Dict[str, Any], pc: Dict[str, Any],
           sleep: Callable[[float], Any] = time.sleep) -> Dict[str, Any]:
    ig, tok = _ids(pc)
    caption = (meta.get("description") or meta["title"])[:2200]
    c = call("POST", f"{graph(pc)}/{ig}/media", form={"media_type": "REELS", "upload_type": "resumable",
                                                       "caption": caption, "access_token": tok})
    cid = c["id"]
    uri = c.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{graph(pc).rsplit('/', 1)[-1]}/{cid}"
    send("POST", uri, path.read_bytes(), {"Authorization": f"OAuth {tok}", "offset": "0",
                                          "file_size": str(path.stat().st_size)})
    for _ in range(int((pc.get("api") or {}).get("max_polls") or 60)):
        s = call("GET", f"{graph(pc)}/{cid}?fields=status_code,status&access_token={tok}")
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise ApiError(f"Instagram could not process the video: {s.get('status')}")
        sleep(5)
    else:
        raise ApiError("Instagram did not finish processing the video in time")
    mid = call("POST", f"{graph(pc)}/{ig}/media_publish", form={"creation_id": cid, "access_token": tok})["id"]
    link = call("GET", f"{graph(pc)}/{mid}?fields=permalink&access_token={tok}").get("permalink")
    return {"id": mid, "url": link, "privacy": "public"}


# ---------- reading numbers and comments back (scope instagram_basic, insights with instagram_manage_insights) ----------
# The Graph API cannot look a post up by its link, so the account's own media list is read once per pass and matched
# by shortcode. Insight metric names are settings (platforms.instagram.api.media_insights, {our field: Meta's metric}).

_CODE = re.compile(r"instagram\.com/(?:[^/]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)")


def shortcode(url: str) -> Optional[str]:
    m = _CODE.search(url or "")
    return m.group(1) if m else None


def _media(pc, ig: str, tok: str) -> Dict[str, Dict[str, Any]]:
    found: Dict[str, Dict[str, Any]] = {}
    nxt: Optional[str] = (f"{graph(pc)}/{ig}/media?fields=id,permalink,shortcode,like_count,comments_count,timestamp,"
                          f"media_type,media_product_type&limit=50&access_token={tok}")
    for _ in range(int(((pc.get("api") or {}).get("list_pages")) or 6)):
        d = call("GET", nxt)
        for m in d.get("data") or []:
            code = m.get("shortcode") or shortcode(m.get("permalink") or "")
            if code:
                found[code] = m
        nxt = (d.get("paging") or {}).get("next")
        if not nxt:
            break
    return found


def metrics(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {reactions (likes), comments, and the insight metrics set (views, reach, saves, shares)}}."""
    ig, tok = _ids(pc)
    media = _media(pc, ig, tok)
    names = dict(((pc.get("api") or {}).get("media_insights")) or {})
    out: Dict[str, Dict[str, Any]] = {}
    for u in urls:
        m = media.get(shortcode(u) or "")
        if not m:
            out[u] = {"error": "this post is not among the account's own media"}
            continue
        ins = insights(f"{graph(pc)}/{m['id']}/insights", names, tok, http=call)
        vals: Dict[str, Any] = {"reactions": int_or_none(m.get("like_count")), "comments": int_or_none(m.get("comments_count")),
                                "media_type": m.get("media_product_type") or m.get("media_type")}
        vals.update({k: v for k, v in ins.items() if not k.startswith("_") and v is not None})
        if "_error" in ins:
            vals["insights_error"] = ins["_error"]
        out[u] = vals
    return out


def comments(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {"comments": [...], "count": n}}: comments and their replies under the account's own posts."""
    ig, tok = _ids(pc)
    media = _media(pc, ig, tok)
    me = call("GET", f"{graph(pc)}/{ig}?fields=username&access_token={tok}").get("username")
    pages = int(((pc.get("api") or {}).get("comment_pages")) or 5)
    out: Dict[str, Dict[str, Any]] = {}
    for u in urls:
        m = media.get(shortcode(u) or "")
        if not m:
            out[u] = {"error": "this post is not among the account's own media"}
            continue

        def row(c, parent, m=m):
            who = c.get("username")
            return {"external_id": c["id"], "url": m.get("permalink"), "parent_external_id": parent, "author_name": who,
                    "author_url": f"https://www.instagram.com/{who}/" if who else None, "author_is_me": bool(me and who == me),
                    "text": c.get("text") or "", "posted_at": c.get("timestamp"), "reactions": c.get("like_count")}
        try:
            rows: List[Dict[str, Any]] = []
            nxt: Optional[str] = (f"{graph(pc)}/{m['id']}/comments?fields=id,text,username,timestamp,like_count,"
                                  f"replies{{id,text,username,timestamp,like_count}}&limit=50&access_token={tok}")
            for _ in range(pages):
                d = call("GET", nxt)
                for c in d.get("data") or []:
                    rows.append(row(c, None))
                    rows += [row(x, c["id"]) for x in ((c.get("replies") or {}).get("data") or [])]
                nxt = (d.get("paging") or {}).get("next")
                if not nxt:
                    break
            out[u] = {"comments": rows, "count": len(rows)}
        except ApiError as exc:
            out[u] = {"error": str(exc)}
    return out
