"""Connecting accounts that use OAuth (LinkedIn): start the flow, take the callback, show and end the connection.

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
