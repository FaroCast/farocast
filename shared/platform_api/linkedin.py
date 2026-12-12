"""LinkedIn through its official "Share on LinkedIn" product: posts to your own feed with your own developer app.

You need a LinkedIn developer app (developer.linkedin.com) with two products added, "Share on LinkedIn" (scope
w_member_social) and "Sign In with LinkedIn using OpenID Connect" (scopes openid and profile, used once to learn your
member id). Its client id and secret go in Settings > Keys (LINKEDIN_CLIENT_ID, LINKEDIN_CLIENT_SECRET), and its
Authorized redirect URL must be Farocast's callback on this computer (see `redirect_uri`). Connecting runs LinkedIn's
3-legged OAuth flow in your browser; the access token is kept in $FAROCAST_HOME/secrets.env like every other key.

Posting uses the Posts API (POST /rest/posts, with a Linkedin-Version header), which LinkedIn documents as the
replacement for ugcPosts; `endpoint: ugc` in settings switches to POST /v2/ugcPosts, the path the Share on LinkedIn
page shows. Text posts and link posts (an article card with the link and a title) are supported. Numbers and comments
are not read through the API: LinkedIn keeps the scope for reading them (r_member_social) for approved partners.
"""
from __future__ import annotations

import re
import time
import urllib.parse
from typing import Any, Dict, Optional

from ._http import ApiError, call, secret

AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
SCOPES = "openid profile w_member_social"
_URL = re.compile(r"https?://[^\s)\]>]+")


def _api(pc: Dict[str, Any]) -> Dict[str, Any]:
    return pc.get("api") or {}


def api_base(pc: Dict[str, Any]) -> str:
    return (_api(pc).get("base_url") or "https://api.linkedin.com").rstrip("/")


def redirect_uri(pc: Dict[str, Any], host: str = "127.0.0.1", port: int = 8765) -> str:
    """The callback LinkedIn sends you back to; it must be listed exactly in your app's Authorized redirect URLs."""
    return _api(pc).get("redirect_uri") or f"http://{host}:{port}/api/connect/linkedin/callback"


def client() -> Dict[str, str]:
    cid, sec = secret("LINKEDIN_CLIENT_ID"), secret("LINKEDIN_CLIENT_SECRET")
    if not cid or not sec:
        raise ApiError("LinkedIn needs your own developer app: put its client id and secret in Settings > Keys "
                       "(LINKEDIN_CLIENT_ID, LINKEDIN_CLIENT_SECRET). docs/platforms.md explains how to create one.")
    return {"id": cid, "secret": sec}


def authorize_url(pc: Dict[str, Any], redirect: str, state: str) -> str:
    q = {"response_type": "code", "client_id": client()["id"], "redirect_uri": redirect, "state": state,
         "scope": _api(pc).get("scopes") or SCOPES}
    return f"{AUTH_URL}?{urllib.parse.urlencode(q)}"


def exchange(code: str, pc: Dict[str, Any], redirect: str) -> Dict[str, Any]:
    """Trade the authorization code for an access token, then learn whose it is. Returns what to store (no printing)."""
    cl = client()
    tok = call("POST", TOKEN_URL, form={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
                                        "client_id": cl["id"], "client_secret": cl["secret"]})
    if not tok.get("access_token"):
        raise ApiError("LinkedIn did not return an access token")
    me = userinfo(pc, tok["access_token"])
    return {"access_token": tok["access_token"], "expires_at": int(time.time()) + int(tok.get("expires_in") or 0),
            "member_urn": f"urn:li:person:{me['sub']}", "name": me.get("name") or me.get("sub")}


def userinfo(pc: Dict[str, Any], token: str) -> Dict[str, Any]:
    me = call("GET", f"{api_base(pc)}/v2/userinfo", token=token)
    if not me.get("sub"):
        raise ApiError("LinkedIn did not say who signed in; add the 'Sign In with LinkedIn using OpenID Connect' product to your app")
    return me


def _token() -> str:
    t = secret("LINKEDIN_ACCESS_TOKEN")
    if not t:
        raise ApiError("LinkedIn is not connected yet. Use Connect LinkedIn in the setup wizard (/studio/welcome, step Platforms).")
    exp = secret("LINKEDIN_TOKEN_EXPIRES_AT")
    if exp.isdigit() and int(exp) and int(exp) < time.time():
        raise ApiError("Your LinkedIn connection has expired (LinkedIn tokens last about 60 days). Connect LinkedIn again "
                       "in the setup wizard (/studio/welcome, step Platforms).")
    return t


def _member() -> str:
    urn = secret("LINKEDIN_MEMBER_URN")
    if not urn.startswith("urn:li:person:"):
        raise ApiError("LinkedIn is connected without a member id. Connect LinkedIn again in the setup wizard (/studio/welcome, step Platforms).")
    return urn


def check(pc: Dict[str, Any]) -> Dict[str, Any]:
    me = userinfo(pc, _token())
    return {"ok": True, "account": me.get("name") or me.get("sub")}


def _link_card(text: str, pc: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """The first link in the post becomes an article card, titled with the post's opening words (LinkedIn's API
    does not read the page to make a preview, so Farocast gives it a title)."""
    if not _api(pc).get("link_card", True):
        return None
    m = _URL.search(text)
    if not m:
        return None
    url = m.group(0).rstrip(".,;:!?")
    first = next((ln.strip() for ln in text.splitlines() if ln.strip() and url not in ln), "") or url
    return {"source": url, "title": first[:200]}


def post_body(text: str, pc: Dict[str, Any], author: str) -> Dict[str, Any]:
    """The request body for a member post, for the Posts API or (endpoint: ugc) for ugcPosts."""
    card = _link_card(text, pc)
    visibility = _api(pc).get("visibility") or "PUBLIC"
    if (_api(pc).get("endpoint") or "posts") == "ugc":
        share: Dict[str, Any] = {"shareCommentary": {"text": text}, "shareMediaCategory": "ARTICLE" if card else "NONE"}
        if card:
            share["media"] = [{"status": "READY", "originalUrl": card["source"], "title": {"text": card["title"]}}]
        return {"author": author, "lifecycleState": "PUBLISHED", "specificContent": {"com.linkedin.ugc.ShareContent": share},
                "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": visibility}}
    body: Dict[str, Any] = {"author": author, "commentary": text, "visibility": visibility,
                            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
                            "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}
    if card:
        body["content"] = {"article": card}
    return body


def post(text: str, pc: Dict[str, Any]) -> Dict[str, Any]:
    limit = int(pc.get("char_limit", 3000))
    if len(text) > limit:
        raise ApiError(f"the post is {len(text)} characters; LinkedIn allows {limit}")
    token, author = _token(), _member()
    ugc = (_api(pc).get("endpoint") or "posts") == "ugc"
    headers = {"X-Restli-Protocol-Version": "2.0.0"}
    if not ugc:
        headers["Linkedin-Version"] = str(_api(pc).get("version") or "202611")
    url = f"{api_base(pc)}/v2/ugcPosts" if ugc else f"{api_base(pc)}/rest/posts"
    body, h = call("POST", url, post_body(text, pc, author), token=token, headers=headers, with_headers=True)
    urn = h.get("x-restli-id") or (body or {}).get("id")
    if not urn:
        raise ApiError("LinkedIn accepted the post but did not return its id; check your feed before trying again")
    return {"url": f"https://www.linkedin.com/feed/update/{urn}/", "id": urn}
