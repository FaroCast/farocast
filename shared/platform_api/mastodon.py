"""Mastodon (and compatible servers) through its REST API with an access token (Settings > Keys: MASTODON_TOKEN).

Create the token on your server: Preferences > Development > New application, scope write:statuses (and read:accounts
for the connection check).
"""
from __future__ import annotations

import hashlib
from typing import Any, Dict

from ._http import ApiError, call, secret


def _base(pc: Dict[str, Any]) -> str:
    base = (pc.get("base_url") or "").rstrip("/")
    if not base.startswith("https://"):
        raise ApiError("Mastodon needs your server's address, e.g. https://mastodon.social (Settings > Platforms).")
    return base


def _token() -> str:
    t = secret("MASTODON_TOKEN")
    if not t:
        raise ApiError("Mastodon needs an access token (Settings > Keys, MASTODON_TOKEN).")
    return t


def check(pc: Dict[str, Any]) -> Dict[str, Any]:
    me = call("GET", f"{_base(pc)}/api/v1/accounts/verify_credentials", token=_token())
    return {"ok": True, "account": me.get("acct")}


def post(text: str, pc: Dict[str, Any]) -> Dict[str, Any]:
    limit = int(pc.get("char_limit", 500))
    if len(text) > limit:
        raise ApiError(f"the post is {len(text)} characters; this server allows {limit}")
    # The same text never posts twice, even when a run is retried after a timeout.
    key = hashlib.sha256(text.encode()).hexdigest()[:32]
    r = call("POST", f"{_base(pc)}/api/v1/statuses", {"status": text, "visibility": "public"}, token=_token(),
             headers={"Idempotency-Key": key})
    return {"url": r.get("url"), "id": r.get("id")}
