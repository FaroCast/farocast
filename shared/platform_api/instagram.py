"""Instagram Reels through Meta's Graph API: a professional (Business or Creator) account linked to your Facebook Page,
its user id in settings (platforms.instagram.user_id) and a token with instagram_content_publish (Settings > Keys:
INSTAGRAM_ACCESS_TOKEN; the Page token works).

The video goes up with the resumable upload on rupload.facebook.com, so no public URL is needed; Farocast then waits
for Instagram to process it and publishes. Carousels are not sent this way (the API takes images only by public URL).
"""
from __future__ import annotations

import pathlib
import time
from typing import Any, Callable, Dict

from ._http import ApiError, call, secret, send
from .facebook import graph


def _ids(pc: Dict[str, Any]) -> tuple:
    ig, tok = str(pc.get("user_id") or "").strip(), secret("INSTAGRAM_ACCESS_TOKEN")
    if not ig or not tok:
        raise ApiError("Instagram needs the account's user id (Settings > Platforms, user_id) and a token "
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
