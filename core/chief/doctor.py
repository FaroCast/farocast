"""The chief's doctor: an error code (or a plain error text) to the next route and guidance in plain words.

The table lives in doctor.yaml beside this file, so a new case is a line there, not code. advise() always answers: an
unknown code gets the detail as it came, with "report" as the next move.
"""
from __future__ import annotations

import functools
import pathlib
import re
from typing import Any, Dict, List, Optional

import yaml

FILE = pathlib.Path(__file__).with_name("doctor.yaml")


@functools.lru_cache(maxsize=1)
def table() -> Dict[str, Dict[str, Any]]:
    return (yaml.safe_load(FILE.read_text(encoding="utf-8")) or {}).get("codes") or {}


def classify(text: str) -> Optional[str]:
    """The first code whose words stand in the text, or None."""
    low = (text or "").lower()
    for code, v in table().items():
        if any(w in low for w in v.get("match") or []):
            return code
    return None


NAMES = {"youtube": "YouTube", "tiktok": "TikTok", "linkedin": "LinkedIn", "openalex": "OpenAlex", "arxiv": "arXiv"}


def _fill(say: str, values: Dict[str, Any]) -> str:
    blank = {"platform": "the platform", "model": "A model server", "fallback": "the next model"}

    def one(m):
        v = str(values.get(m.group(1)) or blank.get(m.group(1), ""))
        return NAMES.get(v, v.capitalize() if m.group(1) == "platform" and v in PLATFORMS else v)
    out = re.sub(r"\{(\w+)\}", one, say).replace(" ()", "")
    return out[:1].upper() + out[1:] if say.startswith("{platform}") else out   # a sentence that opens with a name


PLATFORMS = ("youtube", "vimeo", "facebook", "instagram", "tiktok", "linkedin", "patreon", "substack", "medium", "rumble",
             "openverse", "wikimedia", "openalex", "arxiv", "wikipedia", "pexels", "pixabay")   # web services name their own limits too


def advise(code: Optional[str], detail: str = "", **values: Any) -> Dict[str, Any]:
    """{code, next, say} for an error. A generic code (tool_error, account_error, team_failed) whose detail names a known
    cause (an expired sign-in, a quota) is read as that cause."""
    detail = " ".join(str(detail or "").split())[:300]
    known = table()
    if code in (None, "", "tool_error", "account_error", "team_failed", "search_failed") or code not in known:
        code = classify(detail) or code or "tool_error"
    if not values.get("platform"):  # "youtube token refresh: HTTP 401" names its platform
        values["platform"] = next((x for x in PLATFORMS if re.search(rf"\b{x}\b", detail.lower())), "")
    values.setdefault("reset", "YouTube resets it at midnight Pacific time" if values.get("platform") == "youtube" else "")
    v = known.get(code) or {"next": "report", "say": "{detail}"}
    return {"code": code, "next": v.get("next") or "report", "say": _fill(v.get("say") or "{detail}", {"detail": detail, **values})}


def from_route(route: List[str], model: Optional[str]) -> List[Dict[str, Any]]:
    """What the model chain met on the way to an answer: servers that did not answer, plain-text answers."""
    out = []
    for line in route or []:
        if line.startswith("skipped "):
            name, _, why = line[len("skipped "):].partition(": ")
            out.append(advise("model_server_down", why, model=name, fallback=model or "no other model"))
        elif " failed: " in line:
            name, _, why = line.partition(" failed: ")
            out.append(advise("model_server_down", why, model=name, fallback=model or "no other model"))
        elif "plain text" in line and "taken as a question" not in line:
            name = line.split(" answered")[0]
            out.append(advise("model_plain_text", line[len(name):].strip(" ,"), model=name))
    seen, keep = set(), []
    for x in out:
        if (x["code"], x["say"]) not in seen:
            seen.add((x["code"], x["say"]))
            keep.append(x)
    return keep
