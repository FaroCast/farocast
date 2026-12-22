"""Connecting accounts that use OAuth (LinkedIn, YouTube): start the flow, take the callback, show and end the connection.

The callback runs on this computer (127.0.0.1) and checks a one-time `state` value against the one Farocast made when
the flow started, so a page elsewhere cannot finish a connection you did not start. Tokens go into
$FAROCAST_HOME/secrets.env and are never returned to the browser.
"""
from __future__ import annotations

import html
import secrets
import time
from typing import Any, Dict

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import cf_config

router = APIRouter()
_STATES: Dict[str, float] = {}  # state -> expiry (one sign-in attempt each, for state_minutes)
KEYS = ("LINKEDIN_ACCESS_TOKEN", "LINKEDIN_TOKEN_EXPIRES_AT", "LINKEDIN_MEMBER_URN", "LINKEDIN_MEMBER_NAME")


def _cfg() -> Dict[str, Any]:
    return cf_config.load()


def _pc(c) -> Dict[str, Any]:
    return (c.get("platforms") or {}).get("linkedin") or {}


def _redirect(c) -> str:
    from platform_api import linkedin
    st = c.get("studio") or {}
    return linkedin.redirect_uri(_pc(c), st.get("api_host") or "127.0.0.1", int(st.get("api_port") or 8765))


@router.get("/api/connect/linkedin/status")
def status():
    from platform_api._http import secret
    c = _cfg()
    exp = secret("LINKEDIN_TOKEN_EXPIRES_AT")
    return {"connected": bool(secret("LINKEDIN_ACCESS_TOKEN")), "name": secret("LINKEDIN_MEMBER_NAME") or None,
            "expires_at": int(exp) if exp.isdigit() else None,
            "has_app": bool(secret("LINKEDIN_CLIENT_ID") and secret("LINKEDIN_CLIENT_SECRET")),
            "redirect_uri": _redirect(c)}


@router.post("/api/connect/linkedin/start")
def start():
    """The LinkedIn sign-in page to open; LinkedIn sends you back to the callback below."""
    from platform_api import linkedin
    from platform_api._http import ApiError
    c = _cfg()
    now = time.time()
    for k in [k for k, t in _STATES.items() if t < now]:
        _STATES.pop(k, None)
    state = secrets.token_urlsafe(24)
    _STATES[state] = now + 60 * float(((_pc(c).get("api") or {}).get("state_minutes")) or 10)
    try:
        return {"url": linkedin.authorize_url(_pc(c), _redirect(c), state), "redirect_uri": _redirect(c)}
    except ApiError as exc:
        _STATES.pop(state, None)
        raise HTTPException(400, str(exc))


def _page(title: str, text: str, ok: bool) -> HTMLResponse:
    body = (f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
            f"<body style='font-family:system-ui;max-width:36rem;margin:4rem auto;line-height:1.5'>"
            f"<h1 style='font-size:1.3rem'>{html.escape(title)}</h1><p>{html.escape(text)}</p></body>")
    return HTMLResponse(body, status_code=200 if ok else 400)


@router.get("/api/connect/linkedin/callback")
def callback(state: str = "", code: str = "", error: str = "", error_description: str = ""):
    from agent import activity
    from platform_api import linkedin
    from platform_api._http import ApiError
    expiry = _STATES.pop(state, None) if state else None
    if expiry is None or expiry < time.time():
        return _page("LinkedIn was not connected", "This sign-in was not started from Farocast, or it took too long. "
                     "Start again from the setup wizard (/studio/welcome, step Platforms).", False)
    if error or not code:
        return _page("LinkedIn was not connected", error_description or error or "LinkedIn sent no code.", False)
    c = _cfg()
    try:
        got = linkedin.exchange(code, _pc(c), _redirect(c))
    except ApiError as exc:
        return _page("LinkedIn was not connected", str(exc), False)
    cf_config.set_secret("LINKEDIN_ACCESS_TOKEN", got["access_token"])
    cf_config.set_secret("LINKEDIN_TOKEN_EXPIRES_AT", str(got["expires_at"]))
    cf_config.set_secret("LINKEDIN_MEMBER_URN", got["member_urn"])
    cf_config.set_secret("LINKEDIN_MEMBER_NAME", got["name"])
    activity.emit("connect.linkedin", f"LinkedIn connected as {got['name']}", "Posting through the API is available once "
                  "LinkedIn is set to Official API (setup wizard or Settings > Platforms).", source="studio")
    return _page("LinkedIn is connected", f"Signed in as {got['name']}. You can close this tab and go back to Farocast. "
                 "Nothing was posted.", True)


@router.post("/api/connect/linkedin/disconnect")
def disconnect():
    for k in KEYS:
        cf_config.remove_secret(k)
    return {"connected": False}


# ---------- YouTube (Google OAuth for installed apps, with PKCE) ----------

_YT: Dict[str, Dict[str, Any]] = {}  # state -> {"expires", "verifier"}


def _yt_pc(c) -> Dict[str, Any]:
    return (c.get("platforms") or {}).get("youtube") or {}


def _yt_redirect(c) -> str:
    from platform_api import youtube
    st = c.get("studio") or {}
    return youtube.redirect_uri(_yt_pc(c), st.get("api_host") or "127.0.0.1", int(st.get("api_port") or 8765))


@router.get("/api/connect/youtube/status")
def youtube_status():
    from platform_api._http import secret
    return {"connected": bool(secret("YOUTUBE_REFRESH_TOKEN")), "channel": secret("YOUTUBE_CHANNEL_NAME") or None,
            "has_app": bool(secret("YOUTUBE_CLIENT_ID") and secret("YOUTUBE_CLIENT_SECRET")),
            "redirect_uri": _yt_redirect(_cfg())}


@router.post("/api/connect/youtube/start")
def youtube_start():
    """Google's sign-in page to open; Google sends you back to the callback below on this computer."""
    from platform_api import youtube
    from platform_api._http import ApiError
    c = _cfg()
    now = time.time()
    for k in [k for k, v in _YT.items() if v["expires"] < now]:
        _YT.pop(k, None)
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    _YT[state] = {"expires": now + 600, "verifier": verifier}
    try:
        return {"url": youtube.authorize_url(_yt_pc(c), _yt_redirect(c), state, verifier), "redirect_uri": _yt_redirect(c)}
    except ApiError as exc:
        _YT.pop(state, None)
        raise HTTPException(400, str(exc))


@router.get("/api/connect/youtube/callback")
def youtube_callback(state: str = "", code: str = "", error: str = ""):
    from agent import activity
    from platform_api import youtube
    from platform_api._http import ApiError
    st = _YT.pop(state, None) if state else None
    if st is None or st["expires"] < time.time():
        return _page("YouTube was not connected", "This sign-in was not started from Farocast, or it took too long. "
                     "Start again from the setup wizard (/studio/welcome, step Platforms).", False)
    if error or not code:
        return _page("YouTube was not connected", error or "Google sent no code.", False)
    c = _cfg()
    try:
        got = youtube.exchange(code, _yt_pc(c), _yt_redirect(c), st["verifier"])
    except ApiError as exc:
        return _page("YouTube was not connected", str(exc), False)
    cf_config.set_secret("YOUTUBE_REFRESH_TOKEN", got["refresh_token"])
    cf_config.set_secret("YOUTUBE_CHANNEL_NAME", got.get("channel") or "")
    activity.emit("connect.youtube", f"YouTube connected as {got.get('channel')}", "Uploads through the API are available "
                  "once YouTube is set to Official API (setup wizard or Settings > Platforms).", source="studio")
    return _page("YouTube is connected", f"Signed in as {got.get('channel')}. You can close this tab and go back to "
                 "Farocast. Nothing was uploaded.", True)


@router.post("/api/connect/youtube/disconnect")
def youtube_disconnect():
    for k in ("YOUTUBE_REFRESH_TOKEN", "YOUTUBE_CHANNEL_NAME"):
        cf_config.remove_secret(k)
    return {"connected": False}


# ---------- Facebook Page and Instagram: a lasting Page token from a Graph API Explorer token ----------

class UserToken(BaseModel):
    token: str


@router.post("/api/connect/facebook/token")
def facebook_token(body: UserToken):
    """Swap a short user token for the Page's lasting token and save it. The Instagram account linked to the Page is
    taken too, but only when its username is the one set in platforms.instagram.username, so a token never points at
    another account by accident. No token is sent back."""
    from platform_api import facebook
    from platform_api._http import ApiError
    c = _cfg()
    pl = c.get("platforms") or {}
    try:
        got = facebook.lasting_page_token(pl.get("facebook") or {}, body.token)
    except ApiError as exc:
        raise HTTPException(400, str(exc))
    cf_config.set_secret("FACEBOOK_PAGE_ACCESS_TOKEN", got["page_token"])
    out: Dict[str, Any] = {"page": got["page"], "page_token": "saved", "instagram": None}
    ig = got["instagram"] or {}
    want = str((pl.get("instagram") or {}).get("username") or "").lstrip("@").lower()
    if not ig:
        out["instagram"] = "No Instagram account is linked to this Page."
    elif not want:
        out["instagram"] = f"@{ig.get('username')} is linked; set Instagram's username in Settings > Platforms to take it."
    elif str(ig.get("username") or "").lower() != want:
        out["instagram"] = f"@{ig.get('username')} is linked to this Page, not @{want}; nothing saved for Instagram."
    else:
        cf_config.set_secret("INSTAGRAM_ACCESS_TOKEN", got["page_token"])
        cf_config.save_local({"platforms": {"instagram": {"user_id": str(ig["id"])}}})
        out["instagram"] = f"@{ig.get('username')} saved."
    return out
