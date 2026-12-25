"""YouTube through the YouTube Data API v3, with your own Google Cloud OAuth client (Desktop app type).

Keys (Settings > Keys): YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET from the OAuth client; YOUTUBE_REFRESH_TOKEN is
written by Connect YouTube (Google's sign-in in your browser, PKCE, back to 127.0.0.1). Uploads are resumable, in parts
of `api.chunk_mb`, and private unless the post or `api.privacy` says otherwise, so nothing goes public without a
deliberate choice (Google also keeps videos from an unverified API project private until it passes YouTube's API audit).
`synthetic` (on the post's video, or `api.synthetic`) sets YouTube's altered or synthetic content disclosure.
docs/platforms.md explains the setup.
"""
from __future__ import annotations

import base64
import hashlib
import json
import pathlib
import re
import time
import urllib.parse
from typing import Any, Dict, List, Optional

from ._http import ApiError, NotConnected, call, int_or_none, secret, send

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMBNAILS = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
CAPTIONS = "https://www.googleapis.com/upload/youtube/v3/captions"
# youtube.force-ssl adds captions, playlists and video updates: captions.insert refuses a sign-in that has only
# youtube.upload. A sign-in made before this scope was added needs Connect YouTube once more.
SCOPES = ("https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly "
          "https://www.googleapis.com/auth/youtube.force-ssl")
_TOKEN: Dict[str, Any] = {}  # access token in memory only: {"value", "expires"}


def _api(pc: Dict[str, Any]) -> Dict[str, Any]:
    return pc.get("api") or {}


def client() -> Dict[str, str]:
    cid, sec = secret("YOUTUBE_CLIENT_ID"), secret("YOUTUBE_CLIENT_SECRET")
    if not cid or not sec:
        raise NotConnected("YouTube needs your own Google Cloud OAuth client (Desktop app): put its client id and secret "
                       "in Settings > Keys (YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET). docs/platforms.md explains how.")
    return {"id": cid, "secret": sec}


def redirect_uri(pc: Dict[str, Any], host: str = "127.0.0.1", port: int = 8765) -> str:
    return _api(pc).get("redirect_uri") or f"http://{host}:{port}/api/connect/youtube/callback"


def pkce(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def authorize_url(pc: Dict[str, Any], redirect: str, state: str, verifier: str) -> str:
    q = {"client_id": client()["id"], "redirect_uri": redirect, "response_type": "code", "scope": SCOPES,
         "access_type": "offline", "prompt": "consent", "state": state, "code_challenge": pkce(verifier),
         "code_challenge_method": "S256"}
    return f"{AUTH_URL}?{urllib.parse.urlencode(q)}"


def exchange(code: str, pc: Dict[str, Any], redirect: str, verifier: str) -> Dict[str, Any]:
    cl = client()
    tok = call("POST", TOKEN_URL, form={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
                                        "client_id": cl["id"], "client_secret": cl["secret"], "code_verifier": verifier})
    if not tok.get("refresh_token"):
        raise ApiError("Google returned no refresh token; remove Farocast's access in your Google account and connect again")
    _TOKEN.update(value=tok.get("access_token"), expires=time.time() + float(tok.get("expires_in") or 3600))
    return {"refresh_token": tok["refresh_token"], "channel": channel(pc).get("title")}


def access_token() -> str:
    if _TOKEN.get("value") and _TOKEN.get("expires", 0) > time.time() + 60:
        return _TOKEN["value"]
    cl = client()
    rt = secret("YOUTUBE_REFRESH_TOKEN")
    if not rt:
        raise NotConnected("YouTube is not connected yet: press Connect YouTube (setup wizard, step Platforms).")
    try:
        tok = call("POST", TOKEN_URL, form={"grant_type": "refresh_token", "refresh_token": rt,
                                            "client_id": cl["id"], "client_secret": cl["secret"]})
    except ApiError as exc:
        if "invalid_grant" in str(exc):  # revoked, or 7 days old while the consent screen is in Testing
            raise ApiError("YouTube sign-in expired: press Connect YouTube again (an app in Google's Testing mode "
                           "signs you out after 7 days).") from None
        raise
    _TOKEN.update(value=tok["access_token"], expires=time.time() + float(tok.get("expires_in") or 3600))
    return _TOKEN["value"]


def channel(pc: Dict[str, Any]) -> Dict[str, Any]:
    r = call("GET", f"{API}/channels?part=snippet&mine=true", token=access_token())
    items = r.get("items") or []
    if not items:
        raise ApiError("the Google account you connected has no YouTube channel")
    return {"id": items[0]["id"], "title": items[0]["snippet"]["title"]}


def check(pc: Dict[str, Any]) -> Dict[str, Any]:
    ch = channel(pc)
    return {"ok": True, "account": ch["title"], "id": ch["id"]}


def upload(path: pathlib.Path, meta: Dict[str, Any], pc: Dict[str, Any]) -> Dict[str, Any]:
    a = _api(pc)
    size = path.stat().st_size
    privacy = meta.get("privacy") or a.get("privacy") or "private"
    body = {"snippet": {"title": meta["title"][:100], "description": (meta.get("description") or "")[:5000],
                        "tags": meta.get("tags") or [], "categoryId": str(a.get("category_id") or 22)},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": bool(a.get("made_for_kids", False))}}
    lang = meta.get("language") or a.get("language")  # so Studio does not ask for the video's language later
    if lang:
        body["snippet"].update(defaultLanguage=lang, defaultAudioLanguage=lang)
    synthetic = meta.get("synthetic") if meta.get("synthetic") is not None else a.get("synthetic")
    if synthetic is not None:  # YouTube's "altered or synthetic content" disclosure, sent only when you set it
        body["status"]["containsSyntheticMedia"] = bool(synthetic)
    tok = access_token()
    st, hdrs, _ = send("POST", f"{UPLOAD}?uploadType=resumable&part=snippet,status", json.dumps(body).encode(),
                       {"Authorization": f"Bearer {tok}", "Content-Type": "application/json",
                        "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/*"})
    session = hdrs.get("location")
    if not session:
        raise ApiError("YouTube did not open an upload session")
    part = max(1, int(float(a.get("chunk_mb") or 16) * 4)) * 256 * 1024  # a multiple of 256 KiB, as YouTube asks
    offset, result = 0, None
    with path.open("rb") as f:
        while offset < size:
            f.seek(offset)
            data = f.read(part)
            st, hdrs, raw = send("PUT", session, data, {"Authorization": f"Bearer {tok}",
                                                        "Content-Range": f"bytes {offset}-{offset + len(data) - 1}/{size}"})
            if st == 308:
                rng = hdrs.get("range")
                offset = int(rng.split("-")[1]) + 1 if rng else 0
                continue
            result = json.loads(raw or b"{}")
            break
    if not result or not result.get("id"):
        raise ApiError("the YouTube upload ended without a video id")
    vid = result["id"]
    return {"id": vid, "url": f"https://www.youtube.com/watch?v={vid}",
            "privacy": (result.get("status") or {}).get("privacyStatus") or privacy}


# ---------- after the upload: custom thumbnail and captions ----------

def set_thumbnail(video_id: str, image: pathlib.Path, pc: Dict[str, Any]) -> None:
    """thumbnails.set. Refused with 403 while custom thumbnails are not enabled for the channel."""
    ctype = "image/png" if image.suffix.lower() == ".png" else "image/jpeg"
    send("POST", f"{THUMBNAILS}?{urllib.parse.urlencode({'videoId': video_id})}", image.read_bytes(),
         {"Authorization": f"Bearer {access_token()}", "Content-Type": ctype})


def insert_caption(video_id: str, path: pathlib.Path, language: str, name: str, pc: Dict[str, Any]) -> str:
    """captions.insert as multipart/related (the snippet, then the file). Needs the youtube.force-ssl scope; a sign-in
    with only youtube.upload is refused with 403. Returns the caption track's id."""
    import secrets as _s
    b = "farocast" + _s.token_hex(12)
    snippet = json.dumps({"snippet": {"videoId": video_id, "language": language, "name": name}})
    body = (f"--{b}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{snippet}\r\n"
            f"--{b}\r\nContent-Type: application/octet-stream\r\n\r\n").encode() + path.read_bytes() + f"\r\n--{b}--\r\n".encode()
    _, _, raw = send("POST", f"{CAPTIONS}?part=snippet&uploadType=multipart", body,
                     {"Authorization": f"Bearer {access_token()}", "Content-Type": f"multipart/related; boundary={b}"})
    return str(json.loads(raw or b"{}").get("id") or "")


# Two refusals seen on real channels, as a plain cause and fix. Matched on Google's own wording.
HINTS = (
    ("insufficient authentication scopes", "the YouTube sign-in lacks the captions permission: add the scope "
     "youtube.force-ssl to your OAuth consent screen and press Connect YouTube again"),
    ("permissions to upload and set custom video thumbnails", "custom thumbnails are not enabled for this channel: "
     "verify it in YouTube Studio > Settings > Channel > Feature eligibility (phone verification, done by you while "
     "that channel is selected)"),
)


def hint(err: Any) -> str:
    """A plain sentence on the cause and fix of a known YouTube refusal, or "" for any other error."""
    low = str(err).lower()
    return next((h for needle, h in HINTS if needle in low), "")


# ---------- reading numbers and comments back (YouTube Data API v3, scope youtube.readonly) ----------

_ID = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/live/|/embed/)([A-Za-z0-9_-]{11})")


def video_id(url: str) -> Optional[str]:
    m = _ID.search(url or "")
    return m.group(1) if m else None


def metrics(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {views, reactions (likes), comments}} from videos.list statistics, 50 videos a call. Impressions need
    the separate YouTube Analytics API, which is not read."""
    tok = access_token()
    ids = {u: video_id(u) for u in urls}
    stats: Dict[str, Dict[str, Any]] = {}
    want = sorted({i for i in ids.values() if i})
    for i in range(0, len(want), 50):
        q = urllib.parse.urlencode({"part": "statistics", "id": ",".join(want[i:i + 50])})
        for it in call("GET", f"{API}/videos?{q}", token=tok).get("items") or []:
            stats[it["id"]] = it.get("statistics") or {}
    out: Dict[str, Dict[str, Any]] = {}
    for u, vid in ids.items():
        st = stats.get(vid) if vid else None
        if not vid:
            out[u] = {"error": "no YouTube video id in the link"}
        elif st is None:
            out[u] = {"error": "YouTube did not return this video (removed, or not visible to this account)"}
        else:
            out[u] = {"views": int_or_none(st.get("viewCount")), "reactions": int_or_none(st.get("likeCount")),
                      "comments": int_or_none(st.get("commentCount"))}
    return out


def comments(urls: List[str], pc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{url: {"comments": [...], "count": n}} from commentThreads.list with the replies of each thread."""
    tok = access_token()
    me = channel(pc)["id"]
    pages = int(((pc.get("api") or {}).get("comment_pages")) or 5)
    out: Dict[str, Dict[str, Any]] = {}
    for u in urls:
        vid = video_id(u)
        if not vid:
            out[u] = {"error": "no YouTube video id in the link"}
            continue
        try:
            out[u] = _thread(vid, tok, me, pages)
        except ApiError as exc:
            out[u] = ({"comments": [], "count": 0, "note": "comments are turned off on this video"}
                      if "commentsDisabled" in str(exc) or "disabled comments" in str(exc) else {"error": str(exc)})
    return out


def _thread(vid: str, tok: str, me: str, pages: int) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []

    def row(c, parent):
        s = c.get("snippet") or {}
        author = (s.get("authorChannelId") or {}).get("value")
        return {"external_id": c["id"], "url": f"https://www.youtube.com/watch?v={vid}&lc={c['id']}",
                "parent_external_id": parent, "author_name": s.get("authorDisplayName"),
                "author_url": s.get("authorChannelUrl"), "author_is_me": bool(me and author == me),
                "text": s.get("textOriginal") or s.get("textDisplay") or "", "posted_at": s.get("publishedAt"),
                "reactions": s.get("likeCount")}

    page, total = None, 0
    for _ in range(pages):
        q = {"part": "snippet,replies", "videoId": vid, "maxResults": 100, "textFormat": "plainText", "order": "time"}
        if page:
            q["pageToken"] = page
        d = call("GET", f"{API}/commentThreads?{urllib.parse.urlencode(q)}", token=tok)
        for th in d.get("items") or []:
            sn = th.get("snippet") or {}
            top = sn.get("topLevelComment") or {}
            rows.append(row(top, None))
            n = int(sn.get("totalReplyCount") or 0)
            total += 1 + n
            replies = (th.get("replies") or {}).get("comments") or []
            if n > len(replies):  # a thread carries five replies at most
                q2 = urllib.parse.urlencode({"part": "snippet", "parentId": top["id"], "maxResults": 100, "textFormat": "plainText"})
                replies = call("GET", f"{API}/comments?{q2}", token=tok).get("items") or replies
            rows += [row(x, top["id"]) for x in replies]
        page = d.get("nextPageToken")
        if not page:
            break
    return {"comments": rows, "count": total}
