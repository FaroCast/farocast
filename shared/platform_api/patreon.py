"""Patreon, read only, through its API v2 with the Creator's Access Token (Settings > Keys:
PATREON_CREATOR_ACCESS_TOKEN).

Register a client at patreon.com/portal/registration/register-clients; the page shows a Creator's Access Token for
your own campaign. Patreon's API reads a campaign, its members and its posts but cannot make a post, so a Patreon post
is always made in Patreon's own editor (platforms.patreon.method stays manual). This module reads the campaign, its
member count and its latest posts for Settings and Insights; it never writes.
"""
from __future__ import annotations

import urllib.parse
from typing import Any, Dict, List

from ._http import ApiError, call, secret

API = "https://www.patreon.com/api/oauth2/v2"


def _token() -> str:
    t = secret("PATREON_CREATOR_ACCESS_TOKEN")
    if not t:
        raise ApiError("Patreon needs the Creator's Access Token of your client (Settings > Keys, "
                       "PATREON_CREATOR_ACCESS_TOKEN). docs/tutorials/patreon.md explains where to find it.")
    return t


def _base(pc: Dict[str, Any]) -> str:
    return str((pc.get("api") or {}).get("base") or API).rstrip("/")


def campaign(pc: Dict[str, Any]) -> Dict[str, Any]:
    """The creator's campaign: id, name, page and member count."""
    q = urllib.parse.urlencode({"fields[campaign]": "creation_name,vanity,url,patron_count,published_at,is_monthly"})
    d = call("GET", f"{_base(pc)}/campaigns?{q}", token=_token())
    rows = d.get("data") or []
    if not rows:
        raise ApiError("this Patreon account has no campaign yet")
    a = rows[0].get("attributes") or {}
    return {"id": rows[0].get("id"), "name": a.get("creation_name") or a.get("vanity"), "url": a.get("url"),
            "patron_count": a.get("patron_count"), "published_at": a.get("published_at")}


def posts(pc: Dict[str, Any], campaign_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    """The campaign's latest posts: title, date, link, and whether only members may see it."""
    q = urllib.parse.urlencode({"fields[post]": "title,published_at,url,is_paid,is_public", "page[count]": str(limit)})
    d = call("GET", f"{_base(pc)}/campaigns/{urllib.parse.quote(str(campaign_id))}/posts?{q}", token=_token())
    out = []
    for r in d.get("data") or []:
        a = r.get("attributes") or {}
        url = a.get("url") or ""
        out.append({"id": r.get("id"), "title": a.get("title"), "published_at": a.get("published_at"),
                    "url": url if url.startswith("http") else f"https://www.patreon.com{url}" if url else None,
                    "members_only": a.get("is_public") is False, "paid": bool(a.get("is_paid"))})
    return out


def check(pc: Dict[str, Any]) -> Dict[str, Any]:
    c = campaign(pc)
    return {"ok": True, "account": c["name"], "id": c["id"], "patron_count": c["patron_count"]}


def summary(pc: Dict[str, Any]) -> Dict[str, Any]:
    """Campaign and latest posts in one answer, for Settings and Insights."""
    camp = campaign(pc)
    n = max(1, min(int((pc.get("api") or {}).get("posts") or 20), 100))
    ps = posts(pc, camp["id"], n)
    return {"campaign": camp, "posts": ps, "members_only": sum(1 for p in ps if p["members_only"])}
