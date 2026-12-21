"""YouTube through the YouTube Data API v3, with your own Google Cloud OAuth client (Desktop app type).

Keys (Settings > Keys): YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET from the OAuth client; YOUTUBE_REFRESH_TOKEN is
written by Connect YouTube (Google's sign-in in your browser, PKCE, back to 127.0.0.1). Uploads are resumable, in parts
of `api.chunk_mb`, and private by default: Google keeps every video uploaded through an unverified API project
private until the project passes YouTube's API audit. docs/platforms.md explains the setup.
"""
from __future__ import annotations

import base64
import hashlib
import json
import pathlib
import time
import urllib.parse
from typing import Any, Dict

from ._http import ApiError, call, secret, send

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"
_TOKEN: Dict[str, Any] = {}  # access token in memory only: {"value", "expires"}


def _api(pc: Dict[str, Any]) -> Dict[str, Any]:
    return pc.get("api") or {}


def client() -> Dict[str, str]:
    cid, sec = secret("YOUTUBE_CLIENT_ID"), secret("YOUTUBE_CLIENT_SECRET")
    if not cid or not sec:
        raise ApiError("YouTube needs your own Google Cloud OAuth client (Desktop app): put its client id and secret "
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
        raise ApiError("YouTube is not connected yet: press Connect YouTube (setup wizard, step Platforms).")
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
