"""How well a search result fits what was asked: whole words of the query in its title and snippet.

Shared by the chief's web search (core/chief/tools.py) and the team's research step (team/specialists.py), so
that a result on another subject is left out before any model summarises it.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List


def _words(text: str) -> List[str]:
    from materials.search import STOP
    got = [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP and (len(w) > 2 or w.isdigit())]
    return list(dict.fromkeys(got))


def _stem(w: str) -> str:
    return w[:-2] if w.endswith("es") and len(w) > 4 else w[:-1] if w.endswith("s") and len(w) > 3 else w


def _whole(text: str, words) -> set:
    """The words of `words` that stand in the text as whole words (plural or not): "wind" is not in "Windows"."""
    have = {_stem(x) for x in re.findall(r"[a-z0-9]+", (text or "").lower())}
    return {w for w in words if _stem(w) in have}


def rank(found: List[Dict[str, Any]], query: str, request: str = "", least: float = 0.5) -> tuple:
    """(results best first, how many were left out). A result counts by the query's words that stand in its title (twice)
    and its snippet as whole words; one with less than `least` of them is off the topic (a search for
    maintenance crews brought conflicts of interest between owners). Words of the request only break ties."""
    words, extra = _words(query), [w for w in _words(request) if w not in _words(query)]
    if not words:
        return found, 0
    out = []
    for i, x in enumerate(found):
        title, body = _whole(x.get("title") or "", words), _whole(x.get("snippet") or "", words)
        share = len(title | body) / len(words)
        if share < least:
            continue
        score = round(share + .5 * len(title) / len(words) + .1 * len(_whole(f"{x.get('title')} {x.get('snippet')}", extra)) / max(1, len(extra)), 3)
        out.append((-score, i, x | {"score": score}))
    return [x for _, _, x in sorted(out, key=lambda y: (y[0], y[1]))], len(found) - len(out)
