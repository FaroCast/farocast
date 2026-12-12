"""Approve anyway: an explicit, recorded decision to publish a post that a check held back.

The override lives in the post's content item (`extra["override"]`) and is tied to the exact text it was given for:
editing the text ends it. It says what it covers. `review` skips the model review; `lint` lets errors from the
writer's own automatic checks pass. Each part must be chosen on purpose, and a reason is required, so the gate stays
closed by default. Who, when, why and what the checks had found are kept with it and in the audit and activity logs.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any, Dict, Optional


def text_hash(text: Optional[str]) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()


def make(text: str, by: str, reason: Optional[str], review: bool = False, lint: bool = False,
         found: Optional[str] = None) -> Dict[str, Any]:
    reason = (reason or "").strip()
    if not (review or lint):
        raise ValueError("choose what to override: the model review, your automatic checks, or both")
    if not reason:
        raise ValueError("give a short reason for approving anyway; it is kept in the log")
    if not (by or "").strip():
        raise ValueError("say who approves it")
    return {"review": bool(review), "lint": bool(lint), "by": by.strip(), "reason": reason[:500],
            "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "text_sha256": text_hash(text),
            "found": (found or "")[:1000] or None}


def active(extra: Optional[Dict[str, Any]], text: Optional[str]) -> Optional[Dict[str, Any]]:
    """The override still in force for this text, or None (none given, or the text changed since)."""
    o = (extra or {}).get("override")
    if not isinstance(o, dict) or o.get("text_sha256") != text_hash(text):
        return None
    return o


def describe(o: Dict[str, Any]) -> str:
    return f'approved anyway by {o.get("by")} at {str(o.get("at", ""))[:16].replace("T", " ")} UTC: {o.get("reason")}'
