"""Patreon, read only: the campaign, its member count and its latest posts, for Settings and Insights. Patreon's API
(v2) cannot make posts, so nothing here writes to Patreon; a Patreon post is made in Patreon's own editor
(platforms.patreon.method: manual). The starter rule file for Patreon posts is part of the platform pack
(examples/rules/platforms/platform-patreon.md).
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter()
NEXT_STEP = ("register a client at patreon.com/portal/registration/register-clients and save its Creator's Access "
             "Token as PATREON_CREATOR_ACCESS_TOKEN under Settings > Keys (read only; posts stay by hand)")


@router.get("/api/patreon/summary")
def summary():
    """Campaign name, page, member count and the latest posts (title, date, members only or public). Read only."""
    from platform_api import patreon as P
    from platform_api._http import ApiError, secret
    from studio_api import app as A
    if not secret("PATREON_CREATOR_ACCESS_TOKEN"):
        return {"connected": False, "next_step": NEXT_STEP, "tutorial": "patreon"}
    pc = (A.cfg().get("platforms") or {}).get("patreon") or {}
    try:
        return {"connected": True, "ok": True, **P.summary(pc)}
    except ApiError as exc:
        return {"connected": True, "ok": False, "error": str(exc)}
