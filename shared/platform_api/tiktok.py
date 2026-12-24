"""TikTok through the Content Posting API (Direct Post, FILE_UPLOAD) with your own TikTok developer app.

Keys (Settings > Keys): TIKTOK_ACCESS_TOKEN and TIKTOK_REFRESH_TOKEN from authorizing your account once with the
video.publish scope, and TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET so Farocast can refresh the day-long access token.
Until TikTok audits your app, every post is visible only to you (SELF_ONLY), which is why that is the default
(platforms.tiktok.api.privacy). docs/platforms.md explains the setup.
"""
from __future__ import annotations

import pathlib
import re
import time
from typing import Any, Callable, Dict, List, Optional

from ._http import ApiError, NotConnected, call, int_or_none, secret, send

API = "https://open.tiktokapis.com/v2"
MB = 1024 * 1024


def _token() -> str:
    t = secret("TIKTOK_ACCESS_TOKEN")
    if not t:
        raise NotConnected("TikTok needs an access token from your own TikTok developer app (Settings > Keys, "
                       "TIKTOK_ACCESS_TOKEN). docs/platforms.md explains how.")
    return t


def _refresh() -> str:
    import cf_config
    ck, cs, rt = secret("TIKTOK_CLIENT_KEY"), secret("TIKTOK_CLIENT_SECRET"), secret("TIKTOK_REFRESH_TOKEN")
    if not (ck and cs and rt):
        raise ApiError("the TikTok access token has expired; add TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET and "
                       "TIKTOK_REFRESH_TOKEN in Settings > Keys so Farocast can renew it")
    d = call("POST", f"{API}/oauth/token/", form={"client_key": ck, "client_secret": cs, "grant_type": "refresh_token",
                                                  "refresh_token": rt})
    cf_config.set_secret("TIKTOK_ACCESS_TOKEN", d["access_token"])
    if d.get("refresh_token"):
        cf_config.set_secret("TIKTOK_REFRESH_TOKEN", d["refresh_token"])
    return d["access_token"]


def creator(pc: Dict[str, Any]) -> tuple:
    """(creator info, a token that works), refreshing the token once if TikTok says it expired."""
    tok = _token()
    try:
        return call("POST", f"{API}/post/publish/creator_info/query/", {}, token=tok).get("data") or {}, tok
    except ApiError as exc:
        if not str(exc).startswith("401"):
            raise
        tok = _refresh()
        return call("POST", f"{API}/post/publish/creator_info/query/", {}, token=tok).get("data") or {}, tok


def check(pc: Dict[str, Any]) -> Dict[str, Any]:
    d, _ = creator(pc)
    return {"ok": True, "account": "@" + str(d.get("creator_username")), "privacy_options": d.get("privacy_level_options"),
            "max_seconds": d.get("max_video_post_duration_sec")}


def chunks(size: int, chunk: int) -> tuple:
    """TikTok's rule: parts of 5 to 64 MB, the last may be larger and holds the rest; under one part, one part."""
    chunk = max(5 * MB, min(64 * MB, chunk))
    return (size, 1) if size <= chunk else (chunk, size // chunk)


def upload(path: pathlib.Path, meta: Dict[str, Any], pc: Dict[str, Any],
           sleep: Callable[[float], Any] = time.sleep) -> Dict[str, Any]:
    a = pc.get("api") or {}
    _, tok = creator(pc)
    size = path.stat().st_size
    part, count = chunks(size, int(float(a.get("chunk_mb") or 10) * MB))
    privacy = meta.get("privacy") or a.get("privacy") or "SELF_ONLY"
    init = call("POST", f"{API}/post/publish/video/init/", {
        "post_info": {"title": (meta.get("description") or meta["title"])[:2200], "privacy_level": privacy,
                      "disable_duet": False, "disable_comment": False, "disable_stitch": False},
        "source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": part, "total_chunk_count": count}},
        token=tok)["data"]
    with path.open("rb") as f:
        for i in range(count):
            start = i * part
            end = size - 1 if i == count - 1 else start + part - 1
            f.seek(start)
            send("PUT", init["upload_url"], f.read(end - start + 1),
                 {"Content-Type": "video/mp4", "Content-Range": f"bytes {start}-{end}/{size}"})
    pid = init["publish_id"]
    for _ in range(int(a.get("max_polls") or 60)):
        s = call("POST", f"{API}/post/publish/status/fetch/", {"publish_id": pid}, token=tok)["data"]
        if s.get("status") == "PUBLISH_COMPLETE":
            ids = s.get("publicaly_available_post_id") or s.get("publicly_available_post_id") or []
            handle = str(pc.get("handle") or "").lstrip("@")
            url = f"https://www.tiktok.com/@{handle}/video/{ids[0]}" if ids and handle else None
            return {"id": str(ids[0]) if ids else pid, "url": url, "privacy": privacy}
        if s.get("status") == "FAILED":
            raise ApiError(f"TikTok could not publish the video: {s.get('fail_reason')}")
        sleep(5)
    raise ApiError("TikTok did not finish publishing in time")


# ---------- reading numbers back (Display API video/query, scope video.list) ----------
# TikTok's API gives creators no comment list (only its Research API does, for approved researchers), so there is
# no comments() here and TikTok comments stay unread.

_ID = re.compile(r"/video/(\d{8,})")


def video_id(url: str) -> Optional[str]:
    m = _ID.search(url or "")
    return m.group(1) if m else None


def metrics(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {views, reactions (likes), comments, shares}} through video/query, 20 videos a call."""
    tok = _token()
    ids = {u: video_id(u) for u in urls}
    want = sorted({i for i in ids.values() if i})
    got: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(want), 20):
        url = f"{API}/video/query/?fields=id,view_count,like_count,comment_count,share_count,create_time"
        body = {"filters": {"video_ids": want[i:i + 20]}}
        try:
            d = call("POST", url, body, token=tok)
        except ApiError as exc:
            if not str(exc).startswith("401"):
                raise
            tok = _refresh()
            d = call("POST", url, body, token=tok)
        err = d.get("error") or {}
        if err.get("code") not in (None, "ok"):
            raise ApiError(f"tiktok video/query: {err.get('message') or err.get('code')} (the app needs the video.list scope)")
        for v in (d.get("data") or {}).get("videos") or []:
            got[str(v.get("id"))] = v
    out: Dict[str, Dict[str, Any]] = {}
    for u, vid in ids.items():
        v = got.get(vid or "")
        if not vid:
            out[u] = {"error": "no TikTok video id in the link"}
        elif not v:
            out[u] = {"error": "TikTok did not return this video (removed, or not this account's)"}
        else:
            out[u] = {"views": int_or_none(v.get("view_count")), "reactions": int_or_none(v.get("like_count")),
                      "comments": int_or_none(v.get("comment_count")), "shares": int_or_none(v.get("share_count"))}
    return out
