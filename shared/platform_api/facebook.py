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
import re
import urllib.parse
from typing import Any, Dict, List, Optional

from ._http import ApiError, NotConnected, call, int_or_none, multipart, secret, send


def graph(pc: Dict[str, Any], host: str = "graph.facebook.com") -> str:
    return f"https://{host}/" + str((pc.get("api") or {}).get("graph_version") or "v23.0")


def _ids(pc: Dict[str, Any]) -> tuple:
    page, tok = str(pc.get("page_id") or "").strip(), secret("FACEBOOK_PAGE_ACCESS_TOKEN")
    if not page or not tok:
        raise NotConnected("Facebook needs your Page's id (Settings > Platforms, page_id) and a Page access token "
                       "(Settings > Keys, FACEBOOK_PAGE_ACCESS_TOKEN). docs/platforms.md explains how.")
    return page, tok


def lasting_page_token(pc: Dict[str, Any], user_token: str) -> Dict[str, Any]:
    """A short user token from Meta's Graph API Explorer, swapped for a long-lived one with your app's id and secret
    (Settings > Keys: META_APP_ID, META_APP_SECRET), gives the Page token of platforms.facebook.page_id, which then
    does not expire. Returns the Page's name, its token and the Instagram account linked to it, if any."""
    app_id, app_secret = secret("META_APP_ID"), secret("META_APP_SECRET")
    page = str(pc.get("page_id") or "").strip()
    if not (app_id and app_secret and page):
        raise ApiError("set your Page's id (Settings > Platforms, Facebook) and your Meta app's id and secret "
                       "(META_APP_ID, META_APP_SECRET) first")
    if not (user_token or "").strip():
        raise ApiError("paste a user token from the Graph API Explorer")
    q = urllib.parse.urlencode({"grant_type": "fb_exchange_token", "client_id": app_id, "client_secret": app_secret,
                                "fb_exchange_token": user_token.strip()})
    long = call("GET", f"{graph(pc)}/oauth/access_token?{q}")["access_token"]
    q = urllib.parse.urlencode({"fields": "id,name,access_token,instagram_business_account{id,username}",
                                "limit": "100", "access_token": long})
    pages = call("GET", f"{graph(pc)}/me/accounts?{q}").get("data") or []
    mine = next((p for p in pages if str(p.get("id")) == page), None)
    if not mine:
        raise ApiError(f"the token does not reach Page {page}; give the app that Page when you generate the token")
    return {"page": mine.get("name"), "page_token": mine["access_token"],
            "instagram": mine.get("instagram_business_account") or None}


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


# ---------- reading numbers and comments back (the same Page token) ----------
# Insight metric names change now and then (Meta has announced views in place of impressions), so they are settings:
# platforms.facebook.api.post_insights and video_insights, as {our field: Meta's metric}. A refused name never stops
# the counts; the refusal is kept with the numbers so the name can be changed.

_VIDEO = re.compile(r"facebook\.com/(?:[^?#]*/)?(?:videos|reel)/(\d{6,})|[?&]v=(\d{6,})")
_POST = re.compile(r"story_fbid=(\d+)|/posts/(\d+)|/permalink/(\d+)")


def norm(u: Optional[str]) -> str:
    return re.sub(r"^https?://(www\.|m\.|web\.)?", "", (u or "").split("?")[0].split("#")[0]).rstrip("/").lower()


def _object(pc, url: str, page: str, tok: str, seen: Dict[str, Any]) -> Dict[str, str]:
    """The Graph id of a Page post or video. A video's id is in its link; a post is looked up in the Page's own list
    by its link, since post links now carry an opaque pfbid instead of the id."""
    m = _VIDEO.search(url)
    if m:
        return {"id": m.group(1) or m.group(2), "kind": "video"}
    m = _POST.search(url)
    if m:
        return {"id": f"{page}_{m.group(1) or m.group(2) or m.group(3)}", "kind": "post"}
    if "posts" not in seen:
        found: Dict[str, str] = {}
        nxt: Optional[str] = f"{graph(pc)}/{page}/published_posts?fields=id,permalink_url&limit=100&access_token={tok}"
        for _ in range(int(((pc.get("api") or {}).get("list_pages")) or 5)):
            d = call("GET", nxt)
            for p in d.get("data") or []:
                found[norm(p.get("permalink_url"))] = p["id"]
            nxt = (d.get("paging") or {}).get("next")
            if not nxt:
                break
        seen["posts"] = found
    hit = seen["posts"].get(norm(url))
    if not hit:
        raise ApiError("this post is not among the Page's published posts")
    return {"id": hit, "kind": "post"}


def insights(url: str, names: Dict[str, str], tok: str, http=None) -> Dict[str, Any]:
    """{our field: value} for the insight metrics asked; {"_error": ...} when Meta refuses a name. `http` is the
    caller's own `call` (Instagram passes its own)."""
    if not names:
        return {}
    try:
        d = (http or call)("GET", f"{url}?metric={','.join(names.values())}&access_token={tok}")
    except ApiError as exc:
        return {"_error": str(exc)[:300]}
    by: Dict[str, Any] = {}
    for m in d.get("data") or []:
        vals = m.get("values") or []
        v = vals[-1].get("value") if vals else (m.get("total_value") or {}).get("value")
        by[m.get("name")] = sum(x for x in v.values() if isinstance(x, (int, float))) if isinstance(v, dict) else v
    return {field: int_or_none(by.get(name)) for field, name in names.items()}


def metrics(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {reactions, comments, reposts (shares), and the insight metrics set}} for Page posts and videos."""
    page, tok = _ids(pc)
    api = pc.get("api") or {}
    seen: Dict[str, Any] = {}
    out: Dict[str, Dict[str, Any]] = {}
    for u in urls:
        try:
            o = _object(pc, u, page, tok, seen)
            fields = "reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0)" + (",shares" if o["kind"] == "post" else "")
            d = call("GET", f"{graph(pc)}/{o['id']}?fields={fields}&access_token={tok}")
        except ApiError as exc:
            out[u] = {"error": str(exc)}
            continue
        ins = insights(f"{graph(pc)}/{o['id']}/" + ("video_insights" if o["kind"] == "video" else "insights"),
                       dict(api.get("video_insights" if o["kind"] == "video" else "post_insights") or {}), tok)
        vals: Dict[str, Any] = {"reactions": int_or_none(((d.get("reactions") or {}).get("summary") or {}).get("total_count")),
                                "comments": int_or_none(((d.get("comments") or {}).get("summary") or {}).get("total_count"))}
        if o["kind"] == "post":
            vals["reposts"] = int_or_none((d.get("shares") or {}).get("count"))
        vals.update({k: v for k, v in ins.items() if not k.startswith("_") and v is not None})
        if "_error" in ins:
            vals["insights_error"] = ins["_error"]
        out[u] = vals
    return out


def comments(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {"comments": [...], "count": n}}: every comment and reply under a Page post or video."""
    page, tok = _ids(pc)
    pages = int(((pc.get("api") or {}).get("comment_pages")) or 5)
    seen: Dict[str, Any] = {}
    out: Dict[str, Dict[str, Any]] = {}
    for u in urls:
        try:
            o = _object(pc, u, page, tok, seen)
            rows: List[Dict[str, Any]] = []
            nxt: Optional[str] = (f"{graph(pc)}/{o['id']}/comments?fields=id,message,created_time,from{{id,name}},parent{{id}},"
                                  f"permalink_url,like_count&filter=stream&order=chronological&limit=100&access_token={tok}")
            for _ in range(pages):
                d = call("GET", nxt)
                for c in d.get("data") or []:
                    who = c.get("from") or {}
                    rows.append({"external_id": c["id"], "url": c.get("permalink_url"),
                                 "parent_external_id": (c.get("parent") or {}).get("id"), "author_name": who.get("name"),
                                 "author_url": None, "author_is_me": who.get("id") == page, "text": c.get("message") or "",
                                 "posted_at": c.get("created_time"), "reactions": c.get("like_count")})
                nxt = (d.get("paging") or {}).get("next")
                if not nxt:
                    break
            out[u] = {"comments": rows, "count": len(rows)}
        except ApiError as exc:
            out[u] = {"error": str(exc)}
    return out
