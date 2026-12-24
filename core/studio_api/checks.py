"""Checks before publishing (Approvals): AI-text signals and plagiarism, experimental and off by default. They never
block a post; they only warn.

- Local, nothing leaves this computer: the AI-text heuristic (content_lint.originality) and a comparison with the
  writer's own archive (word shingles over the content folder).
- Optional, only on click and after a confirm that says where the text goes: an outside AI detector (a plug-in with
  its own key), and a web search for a few short quoted phrases (never the whole text) through a configured search API.
Keys come from Farocast's key file (Settings > Keys) by the names in settings and are never sent back or logged.
"""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from content_lint import load_config as lint_config
from content_lint.originality import ArchiveIndex, ai_text_signals, web_phrases

router = APIRouter()
EXPERIMENTAL = "Experimental. A warning to look at, never a verdict; publishing is not blocked."
_INDEX: Dict[str, ArchiveIndex] = {}
_LOCK = threading.Lock()


def _app():
    from studio_api import app as A
    return A


def _cc(c: Dict[str, Any]) -> Dict[str, Any]:
    return c.get("checks") or {}


def _key(c: Dict[str, Any], name: str) -> str:
    import cf_config
    if not name:
        return ""
    return os.environ.get(name) or cf_config.read_env_file(cf_config.secrets_path()).get(name, "")


def _http(method: str, url: str, headers: Dict[str, str], body: Optional[bytes], timeout: float) -> Tuple[int, bytes]:
    """The one network call of this module, replaced in tests."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(2_000_000)
    except urllib.error.HTTPError as e:
        return e.code, (e.read(20_000) if e.fp else b"")


def _archive(c: Dict[str, Any]) -> ArchiveIndex:
    from studio_api import files as F
    pc = _cc(c).get("plagiarism") or {}
    root = _app().workspace_root(c).resolve()
    k = int(pc.get("shingle_words", 8))
    with _LOCK:
        idx = _INDEX.get(f"{root}:{k}")
        if idx is None:
            idx = _INDEX[f"{root}:{k}"] = ArchiveIndex(k)
        idx.build(root, pc.get("extensions") or [".md", ".markdown", ".txt"], lambda p: F._hidden(p, c),
                  int(pc.get("max_files", 5000)))
    return idx


def _sent_to(label: str, what: str) -> str:
    return f"{what} will be sent to {label}."


class CheckReq(BaseModel):
    text: str = Field(min_length=1, max_length=400_000)
    platform: Optional[str] = None
    path: Optional[str] = None   # the file the text came from, left out of the archive comparison


@router.get("/api/checks/settings")
def check_settings():
    """What is on, and where each optional check would send text (shown before anything runs)."""
    c = _app().cfg()
    cc = _cc(c)
    ai = cc.get("ai_text") or {}
    pl = cc.get("plagiarism") or {}
    web = pl.get("web") or {}
    wp = (web.get("providers") or {}).get(web.get("provider") or "") or {}
    return {"note": EXPERIMENTAL, "ai_text": bool(ai.get("enabled")), "plagiarism": bool(pl.get("enabled")),
            "detectors": [{"id": k, "label": v.get("label", k), "ready": bool(_key(c, v.get("key_name", ""))),
                           "key_name": v.get("key_name"), "sent_to": _sent_to(v.get("label", k), "The whole text")}
                          for k, v in (ai.get("providers") or {}).items() if v.get("enabled")],
            "web": ({"provider": web.get("provider"), "label": wp.get("label", web.get("provider")),
                     "ready": bool(wp.get("url")) and (not wp.get("key_name") or bool(_key(c, wp["key_name"]))),
                     "sent_to": _sent_to(wp.get("label", web.get("provider")), f"Up to {int(web.get('phrases', 3))} short quoted phrases")}
                    if pl.get("enabled") and web.get("provider") else None)}


@router.post("/api/checks/run")
def run(b: CheckReq):
    """The local checks: AI-text signals and the comparison with the writer's own archive. Nothing leaves the computer."""
    A = _app()
    c = A.cfg()
    cc = _cc(c)
    ai = cc.get("ai_text") or {}
    pl = cc.get("plagiarism") or {}
    out: Dict[str, Any] = {"note": EXPERIMENTAL, "ai_text": None, "plagiarism": None, "local": True}
    if not ai.get("enabled") and not pl.get("enabled"):
        out["off"] = "Both checks are off (Settings > Writing > checks; experimental)."
        return out
    if ai.get("enabled"):
        try:
            lc = lint_config(A.workspace_root(c))
        except HTTPException:
            lc = lint_config(None)
        watch = (c.get("profile") or {}).get("watch_words") or []
        out["ai_text"] = ai_text_signals(b.text, lc, watch, int(ai.get("min_words", 80)))
    if pl.get("enabled"):
        idx = _archive(c)
        r = idx.compare(b.text, exclude=b.path, min_overlap=float(pl.get("min_overlap", 0.08)))
        r["files_compared"] = len(idx.files)
        out["plagiarism"] = r
    return out


class ExternalReq(CheckReq):
    provider: str
    confirm: bool = False


def _dig(d: Any, path: str) -> Any:
    for part in [p for p in path.split(".") if p]:
        if isinstance(d, list) and part.isdigit() and int(part) < len(d):
            d = d[int(part)]
        elif isinstance(d, dict):
            d = d.get(part)
        else:
            return None
    return d


@router.post("/api/checks/detector")
def detector(b: ExternalReq):
    """An outside AI detector. Without confirm it only says what would be sent where; with confirm it sends the text."""
    A = _app()
    c = A.cfg()
    ai = _cc(c).get("ai_text") or {}
    if not ai.get("enabled"):
        raise HTTPException(400, "The AI-text check is off.")
    pc = (ai.get("providers") or {}).get(b.provider)
    if not pc or not pc.get("enabled"):
        raise HTTPException(400, f"{b.provider} is not a detector that is turned on")
    label = pc.get("label", b.provider)
    text = b.text[:int(pc.get("max_chars", 50000))]
    if not b.confirm:
        return {"confirm_needed": True, "sent_to": _sent_to(label, f"The whole text ({len(text):,} characters)"), "provider": b.provider}
    key = _key(c, pc.get("key_name", ""))
    if not key:
        raise HTTPException(400, f"No key yet: add {pc.get('key_name')} under Settings > Keys")
    body = {pc.get("text_field", "text"): text, **(pc.get("extra") or {})}
    headers = {"content-type": "application/json", "accept": "application/json"}
    if pc.get("key_in") == "body":
        body[pc.get("key_field", "key")] = key
    else:
        headers[pc.get("key_field", "authorization")] = (pc.get("key_prefix") or "") + key
    status, raw = _http("POST", pc["url"], headers, json.dumps(body).encode(), float(pc.get("timeout_seconds", 30)))
    try:
        data = json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        data = {}
    if status >= 400:
        msg = _dig(data, "error.message") or _dig(data, "error") or _dig(data, "msg") or raw[:200].decode("utf-8", "replace")
        raise HTTPException(502, f"{label} answered {status}: {str(msg)[:300]}")
    score = _dig(data, pc.get("score_path", "score"))
    try:
        score = round(float(score) * float(pc.get("score_scale", 100)), 1)
    except (TypeError, ValueError):
        score = None
    _audit("check_sent", label, {"chars": len(text), "kind": "ai_detector"})
    return {"provider": b.provider, "label": label, "score": score, "note": f"{label}'s own estimate. {EXPERIMENTAL}"}


class WebReq(CheckReq):
    confirm: bool = False


@router.post("/api/checks/web")
def web(b: WebReq):
    """Searches the web for a few short quoted phrases of the text. Without confirm it lists the phrases and where they go."""
    A = _app()
    c = A.cfg()
    pl = _cc(c).get("plagiarism") or {}
    w = pl.get("web") or {}
    if not pl.get("enabled") or not w.get("provider"):
        raise HTTPException(400, "The web check is off (checks.plagiarism.web.provider is empty).")
    pc = (w.get("providers") or {}).get(w["provider"]) or {}
    label = pc.get("label", w["provider"])
    rng = w.get("phrase_words") or [8, 14]
    phrases = web_phrases(b.text, int(w.get("phrases", 3)), int(rng[0]), int(rng[-1]))
    if not b.confirm:
        return {"confirm_needed": True, "phrases": phrases, "sent_to": _sent_to(label, "These phrases, in quotes,")}
    if not pc.get("url"):
        raise HTTPException(400, f"{label} has no address set (checks.plagiarism.web.providers.{w['provider']}.url)")
    key = _key(c, pc["key_name"]) if pc.get("key_name") else ""
    if pc.get("key_name") and not key:
        raise HTTPException(400, f"No key yet: add {pc['key_name']} under Settings > Keys")
    results = []
    for ph in phrases:
        hits = SEARCH.get(w["provider"], _search_searxng)(pc, f'"{ph}"', key)
        found = [h for h in hits if ph.lower()[:40] in (h.get("snippet") or "").lower()]
        results.append({"phrase": ph, "hits": hits[:int(pc.get("count", 5))], "exact_in_snippet": len(found)})
    _audit("check_sent", label, {"phrases": len(phrases), "kind": "web_search"})
    return {"provider": w["provider"], "label": label, "results": results,
            "note": "A hit means the words appear on that page; open it to judge. Your own published posts show up too."}


def _search_brave(pc: Dict[str, Any], q: str, key: str) -> List[Dict[str, str]]:
    url = pc["url"] + "?" + urllib.parse.urlencode({"q": q, "count": int(pc.get("count", 5))})
    status, raw = _http("GET", url, {"accept": "application/json", "x-subscription-token": key}, None,
                        float(pc.get("timeout_seconds", 20)))
    if status >= 400:
        raise HTTPException(502, f"{pc.get('label', 'Brave Search')} answered {status}")
    data = json.loads(raw.decode("utf-8") or "{}")
    return [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("description", "")}
            for r in ((data.get("web") or {}).get("results") or [])]


def _search_searxng(pc: Dict[str, Any], q: str, key: str) -> List[Dict[str, str]]:
    url = pc["url"].rstrip("/") + "/search?" + urllib.parse.urlencode({"q": q, "format": "json"})
    status, raw = _http("GET", url, {"accept": "application/json"}, None, float(pc.get("timeout_seconds", 20)))
    if status >= 400:
        raise HTTPException(502, f"{pc.get('label', 'SearXNG')} answered {status}")
    data = json.loads(raw.decode("utf-8") or "{}")
    return [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")}
            for r in (data.get("results") or [])]


SEARCH = {"brave": _search_brave, "searxng": _search_searxng}


def _audit(action: str, entity: str, after: Dict[str, Any]) -> None:
    A = _app()
    with A.db() as s:
        s.add(A.ledger.AuditEvent(actor="studio:checks", action=action, entity_type="check", entity_id=entity[:100], after=after))
        s.commit()

