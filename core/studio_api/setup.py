"""First-run wizard and the privacy view of the models.

The wizard (Studio > Welcome) has five steps, each saved on its own so the user can stop and come back:

1. workspace      the content folder, or a copy of the bundled sample workspace
2. models         local servers found on the usual ports, API keys, a test prompt, then the everyday and strong model
3. platforms      per platform: off, manual, official API or browser (browser only after the risk warning)
4. safety         daily caps, quiet hours and the checks that run on their own (all off until chosen here)
5. notifications  desktop pop-ups, with a test

Everything is written where Settings writes it: $FAROCAST_HOME/config.yaml, $FAROCAST_HOME/models.yaml and the key file.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import shutil
import time
from typing import Any, Dict, List, Optional

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import cf_config

router = APIRouter()

# Local model servers and the port each listens on by default (Settings > Models can point them elsewhere).
LOCAL_SERVERS = [
    ("ollama", "Ollama", "http://localhost:11434"),
    ("lmstudio", "LM Studio", "http://localhost:1234/v1"),
    ("llamacpp", "llama.cpp server", "http://localhost:8080/v1"),
    ("vllm", "vLLM", "http://localhost:8000/v1"),
]
# Hosted providers: the key name and models to start with (the list from the provider wins when it can be read).
HOSTED = {
    "openai": {"label": "OpenAI", "key": "OPENAI_API_KEY", "everyday": "gpt-4.1-mini", "strong": "gpt-4.1"},
    "anthropic": {"label": "Anthropic", "key": "ANTHROPIC_API_KEY", "everyday": "claude-haiku-5-5", "strong": "claude-sonnet-5-5"},
    "gemini": {"label": "Google Gemini", "key": "GEMINI_API_KEY", "everyday": "gemini-2.5-flash", "strong": "gemini-2.5-pro"},
    "openrouter": {"label": "OpenRouter", "key": "OPENROUTER_API_KEY", "everyday": "openai/gpt-4.1-mini", "strong": "anthropic/claude-sonnet-5-5"},
    "groq": {"label": "Groq", "key": "GROQ_API_KEY", "everyday": "llama-3.1-8b-instant", "strong": "llama-3.3-70b-versatile"},
}
# What each platform can do and how, for the Platforms step. The method list comes from settings.
PLATFORM_INFO = {
    "bluesky": {"label": "Bluesky", "can": ["post", "comments", "metrics"], "api_note": "Official AT Protocol API with an app password."},
    "mastodon": {"label": "Mastodon", "can": ["post", "comments", "metrics"], "api_note": "Official REST API with an access token from your server."},
    "x": {"label": "X", "can": ["post", "reply", "comments", "metrics"], "terms": "https://x.com/en/tos"},
    "linkedin": {"label": "LinkedIn", "can": ["post", "reply", "comments", "metrics"], "terms": "https://www.linkedin.com/legal/user-agreement",
                 "api_note": "Official Share on LinkedIn API with your own LinkedIn developer app; posts only."},
    "linkedin_page": {"label": "LinkedIn page", "can": [],
                      "api_note": "A company or showcase page you admin. You post it yourself; give the page's links in Settings > Workspace."},
    "substack": {"label": "Substack", "can": ["comments", "metrics"], "terms": "https://substack.com/tos"},
    "medium": {"label": "Medium", "can": ["metrics"], "terms": "https://policy.medium.com/medium-terms-of-service-9db0094a1e0f"},
    "instagram": {"label": "Instagram", "can": [], "terms": "https://help.instagram.com/581066165581870",
                  "api_note": "Reels through Meta's Graph API with your Page token; the account must be professional and linked to your Page."},
    "youtube": {"label": "YouTube", "can": ["post"], "api_note": "YouTube Data API with your own Google Cloud OAuth client; "
                "videos stay private until Google audits your project."},
    "vimeo": {"label": "Vimeo", "can": ["post"], "api_note": "Vimeo API with a personal access token that has the upload scope."},
    "facebook": {"label": "Facebook Page", "can": ["post"], "api_note": "Meta's Graph API with a Page access token; text posts and videos."},
    "tiktok": {"label": "TikTok", "can": ["post"], "api_note": "Content Posting API with your own TikTok app; posts stay "
               "visible only to you until TikTok audits the app."},
    "patreon": {"label": "Patreon", "can": [], "api_note": "You post it yourself in Patreon's editor; with the Creator's "
                "Access Token Studio reads the member count and latest posts (read only)."},
}
# Keys the wizard may store (Settings > Keys shows them all).
API_KEYS = {"BLUESKY_APP_PASSWORD", "MASTODON_TOKEN", "YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "VIMEO_ACCESS_TOKEN",
            "FACEBOOK_PAGE_ACCESS_TOKEN", "INSTAGRAM_ACCESS_TOKEN", "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET",
            "TIKTOK_ACCESS_TOKEN", "TIKTOK_REFRESH_TOKEN", "PATREON_CREATOR_ACCESS_TOKEN"}
# Account fields a platform keeps in settings (not secrets): shown and saved by the Platforms step.
ACCOUNT_FIELDS = {"bluesky": "handle", "mastodon": "base_url", "facebook": "page_id", "instagram": "user_id", "tiktok": "handle"}
BROWSER_WARNING = ("Browser automation drives your own signed-in Chrome. The platform's terms may not allow automated "
                   "use, and the platform can restrict or suspend accounts that use automation tools. Farocast never "
                   "stores your password and never reads other people's data, but you use this at your own risk and "
                   "you are responsible for how much it posts. Farocast is not affiliated with any platform.")


def _app():
    from studio_api import app as A  # late import: app imports this module
    return A


def _cfg() -> Dict[str, Any]:
    return cf_config.load()


def _save(changes: Dict[str, Any]) -> None:
    try:
        cf_config.save_local(changes)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


# ---------- status ----------

@router.get("/api/setup/status")
def status():
    c = _cfg()
    from agent.runtime import _routing
    r = _routing(c)
    ws = (c.get("workspace") or {}).get("root") or ""
    projects = None
    if ws and pathlib.Path(ws).expanduser().is_dir():
        try:
            from studio_api.library import project_dirs
            projects = len(project_dirs(c))
        except Exception:
            projects = None
    slots = {k: (f'{v["provider"]}:{v["model"]}' if v and v.get("provider") and v.get("model") else None)
             for k, v in ((yaml.safe_load(_routing_file().read_text()) or {}).get("slots") or {}).items()}
    plats = {p: {"enabled": bool(pc.get("enabled")), "method": pc.get("method")} for p, pc in (c.get("platforms") or {}).items()}
    return {"completed": bool((c.get("setup") or {}).get("completed")), "owner_name": (c.get("setup") or {}).get("owner_name", ""),
            "workspace": {"root": ws, "projects": projects}, "slots": slots, "jobs_ready": sum(1 for v in r["jobs"].values() if v),
            "platforms": plats, "scheduler": c.get("scheduler") or {}, "safety": c.get("safety") or {},
            "notifications": c.get("notifications") or {}, "experimental": c.get("experimental") or {}}


def _routing_file() -> pathlib.Path:
    from agent.runtime import routing_path
    return routing_path(_cfg())


# ---------- 1. workspace ----------

class Workspace(BaseModel):
    path: str
    sample: bool = False
    owner_name: Optional[str] = None


@router.post("/api/setup/workspace")
def set_workspace(body: Workspace):
    p = pathlib.Path(body.path).expanduser()
    if body.sample:
        src = pathlib.Path(__file__).resolve().parents[2] / "examples" / "workspace"
        if p.exists() and any(p.iterdir()):
            raise HTTPException(400, f"{p} is not empty. Choose a new folder for the sample.")
        shutil.copytree(src, p, dirs_exist_ok=True)
    if not p.is_dir():
        raise HTTPException(400, f"{p} is not a folder on this computer.")
    changes: Dict[str, Any] = {"workspace": {"root": str(p)}}
    if body.owner_name is not None:
        changes["setup"] = {"owner_name": body.owner_name.strip()[:80]}
    _save(changes)
    c = _cfg()
    from studio_api.library import project_dirs
    found = project_dirs(c)
    md = sum(1 for _ in p.rglob("*.md")) if p.exists() else 0
    return {"root": str(p), "projects": len(found), "markdown_files": md,
            "examples": [d.name for d, _parent in found[:6]]}


# ---------- 2. models ----------

def _get(url: str, key: str = "", timeout: float = 2.5) -> Any:
    import json
    import urllib.request
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"} if key else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


@router.get("/api/setup/probe")
def probe():
    """Which local model servers answer on their usual ports, the models they serve, and which API keys are set."""
    import re
    c = _cfg()
    provs = (c.get("llm") or {}).get("providers") or {}
    local: List[Dict[str, Any]] = []
    for name, label, default in LOCAL_SERVERS:
        base = ((provs.get(name) or {}).get("base_url") or default).rstrip("/")
        t0 = time.time()
        try:
            if name == "ollama":
                models = [m["name"] for m in _get(re.sub(r"/v1$", "", base) + "/api/tags").get("models", [])]
            else:
                models = [m["id"] for m in _get(base + "/models").get("data", [])]
            local.append({"provider": name, "label": label, "base_url": base, "found": True, "models": sorted(models),
                          "ms": int((time.time() - t0) * 1000)})
        except Exception as exc:
            local.append({"provider": name, "label": label, "base_url": base, "found": False, "models": [],
                          "error": str(exc)[:100]})
    secrets = cf_config.read_env_file(cf_config.secrets_path())
    import os
    hosted = [{"provider": p, "label": h["label"], "key": h["key"], "key_set": bool(secrets.get(h["key"]) or os.environ.get(h["key"])),
               "everyday": h["everyday"], "strong": h["strong"]} for p, h in HOSTED.items()]
    return {"local": local, "hosted": hosted}


class Server(BaseModel):
    provider: str
    base_url: str


@router.post("/api/setup/server")
def set_server(body: Server):
    """Where a model server runs when it is not on its usual local port (another computer on your network, say)."""
    import urllib.parse
    names = {n for n, _, _ in LOCAL_SERVERS}
    if body.provider not in names:
        raise HTTPException(400, f"provider must be one of {', '.join(sorted(names))}")
    url = body.base_url.strip().rstrip("/")
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
        raise HTTPException(400, "give the server address as http://host:port (no user name or password in it)")
    if body.provider != "ollama" and not u.path.endswith("/v1"):
        url += "/v1"  # OpenAI-compatible servers answer under /v1
    _save({"llm": {"providers": {body.provider: {"base_url": url}}}})
    return {"provider": body.provider, "base_url": url}


class Key(BaseModel):
    name: str
    value: str


@router.post("/api/setup/key")
def set_key(body: Key):
    if body.name not in {h["key"] for h in HOSTED.values()} | API_KEYS:
        raise HTTPException(400, "unknown key name")
    v = body.value.strip()
    if not v or "\n" in v or len(v) > 4000:
        raise HTTPException(400, "paste the key on one line")
    cf_config.set_secret(body.name, v)
    return {"name": body.name, "set": True}


class Pick(BaseModel):
    provider: str
    model: str


@router.post("/api/setup/test")
def test_model(body: Pick):
    """One short prompt to the chosen model: the reply, the time it took and where the text went."""
    from agent.runtime import _build, where
    c = _cfg()
    t0 = time.time()
    try:
        p, name, _base = _build({"provider": body.provider, "model": body.model}, c)
        r = p.chat([{"role": "user", "content": "Reply with one short sentence that says you are ready."}], max_tokens=60)
        text = (getattr(r, "text", None) or str(r))[:200]
        return {"ok": True, "reply": text.strip(), "ms": int((time.time() - t0) * 1000), "where": where(body.provider, c),
                "model": name}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300], "ms": int((time.time() - t0) * 1000), "where": where(body.provider, c)}


class Slots(BaseModel):
    everyday: Optional[Pick] = None
    strong: Optional[Pick] = None
    embeddings: Optional[Pick] = None


@router.post("/api/setup/models")
def set_models(body: Slots):
    """Fill the slots; jobs keep pointing at slots, so this one choice sets every job."""
    from agent.runtime import routing_path, user_routing_path
    src, dst = routing_path(_cfg()), user_routing_path()
    raw = yaml.safe_load(src.read_text()) or {}
    slots = raw.get("slots") or {}
    for k in ("everyday", "strong", "embeddings"):
        v = getattr(body, k)
        slots[k] = {"provider": v.provider, "model": v.model} if v and v.model else slots.get(k)
    if slots.get("everyday") and not slots.get("strong"):
        slots["strong"] = dict(slots["everyday"])  # one model for everything is a fine start
    raw["slots"] = slots
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        shutil.copy2(dst, dst.with_suffix(f".yaml.bak-{dt.datetime.now():%Y%m%d-%H%M%S}"))
    head = "".join(l for l in src.read_text().splitlines(True) if l.startswith("#"))
    dst.write_text(head + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True))
    return {"saved": str(dst), "slots": slots}


@router.get("/api/models/privacy")
def privacy():
    """For every job and slot: the model and whether text sent to it stays on this machine (or network)."""
    from agent.runtime import _routing, where
    c = _cfg()
    r = _routing(c)
    jobs = {j: ({"model": f'{s["provider"]}:{s["model"]}', "where": where(s["provider"], c)} if s else None)
            for j, s in r["jobs"].items()}
    raw = yaml.safe_load(_routing_file().read_text()) or {}
    slots = {k: ({"model": f'{v["provider"]}:{v["model"]}', "where": where(v["provider"], c)} if v else None)
             for k, v in (raw.get("slots") or {}).items()}
    return {"jobs": jobs, "slots": slots}


# ---------- 3. platforms ----------

@router.get("/api/setup/platforms")
def platforms():
    c = _cfg()
    consent = ((c.get("safety") or {}).get("browser_consent") or {})
    out = []
    for p, pc in (c.get("platforms") or {}).items():
        info = PLATFORM_INFO.get(p, {"label": p.title(), "can": []})
        out.append({"platform": p, **info, "enabled": bool(pc.get("enabled")), "method": pc.get("method", "manual"),
                    "methods": pc.get("methods") or ["manual"], "consent": consent.get(p),
                    "handle": pc.get("handle", ""), "base_url": pc.get("base_url", "") if p in ("bluesky", "mastodon") else "",
                    "account_field": ACCOUNT_FIELDS.get(p), "account_id": str(pc.get(ACCOUNT_FIELDS.get(p, ""), "") or "")})
    return {"platforms": out, "warning": BROWSER_WARNING}


class PlatformChoice(BaseModel):
    enabled: bool
    method: str
    accept_risk: bool = False
    handle: Optional[str] = None
    base_url: Optional[str] = None
    account_id: Optional[str] = None  # the value of ACCOUNT_FIELDS[platform] for platforms other than Bluesky and Mastodon


@router.post("/api/setup/platforms")
def set_platforms(body: Dict[str, PlatformChoice]):
    c = _cfg()
    have = c.get("platforms") or {}
    changes: Dict[str, Any] = {"platforms": {}}
    consent: Dict[str, Any] = {}
    for p, ch in body.items():
        if p not in have:
            raise HTTPException(400, f"unknown platform {p}")
        if ch.method not in (have[p].get("methods") or ["manual"]):
            raise HTTPException(400, f"{p} cannot post by {ch.method}")
        if ch.enabled and ch.method == "browser" and not ch.accept_risk and not ((c.get("safety") or {}).get("browser_consent") or {}).get(p):
            raise HTTPException(400, f"{p}: browser automation needs you to accept the warning first")
        entry: Dict[str, Any] = {"enabled": ch.enabled, "method": ch.method}
        if ch.handle is not None and p == "bluesky":
            entry["handle"] = ch.handle.strip().lstrip("@")
        if ch.base_url is not None and p == "mastodon":
            entry["base_url"] = ch.base_url.strip().rstrip("/")
        if ch.account_id is not None and p in ACCOUNT_FIELDS and p not in ("bluesky", "mastodon"):
            entry[ACCOUNT_FIELDS[p]] = ch.account_id.strip().lstrip("@")
        changes["platforms"][p] = entry
        if ch.method == "browser" and ch.accept_risk:
            consent[p] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    if consent:
        changes["safety"] = {"browser_consent": consent}
    _save(changes)
    return {"saved": list(body)}


@router.post("/api/setup/platforms/{platform}/check")
def check_platform(platform: str):
    """Sign in through the official API and say as whom; nothing is posted."""
    from platform_api import get as adapter
    from platform_api._http import ApiError
    ad = adapter(platform)
    if ad is None:
        raise HTTPException(400, f"{platform} has no API check; browser platforms are checked from Settings > Browser")
    try:
        return ad.check((_cfg().get("platforms") or {}).get(platform) or {})
    except ApiError as exc:
        return {"ok": False, "error": str(exc)}


# ---------- 4. safety and schedule ----------

class Safety(BaseModel):
    daily_caps: Optional[Dict[str, int]] = None
    quiet_start: Optional[str] = None
    quiet_end: Optional[str] = None
    metrics_hours: Optional[float] = None
    audit_hours: Optional[float] = None
    auto_publish: Optional[bool] = None


@router.post("/api/setup/safety")
def set_safety(body: Safety):
    import re
    changes: Dict[str, Any] = {"safety": {}, "scheduler": {}}
    if body.daily_caps is not None:
        changes["safety"]["daily_caps"] = {k: max(0, min(int(v), 100)) for k, v in body.daily_caps.items()}
    for v in (body.quiet_start, body.quiet_end):
        if v and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
            raise HTTPException(400, "quiet hours look like 22:00")
    if body.quiet_start is not None or body.quiet_end is not None:
        changes["safety"]["quiet_hours"] = {"start": body.quiet_start or "", "end": body.quiet_end or ""}
    if body.metrics_hours is not None:
        changes["scheduler"]["metrics_refresh_hours"] = max(0.0, float(body.metrics_hours))
    if body.audit_hours is not None:
        changes["scheduler"]["library_audit_hours"] = max(0.0, float(body.audit_hours))
    if body.auto_publish is not None:
        changes["scheduler"]["auto_publish"] = bool(body.auto_publish)
    _save({k: v for k, v in changes.items() if v})
    return {"saved": True}


# ---------- 5. notifications ----------

class Notify(BaseModel):
    desktop: bool = False  # one switch, off by default


@router.post("/api/setup/notifications")
def set_notifications(body: Notify):
    _save({"notifications": {"desktop": body.desktop}})
    return {"saved": True}


@router.post("/api/setup/notifications/test")
def test_notification():
    from agent import activity
    shown = activity.desktop("Farocast", "Notifications work. You will see one like this when something runs on its own.")
    activity.emit("setup.notify_test", "Test notification", "sent from the setup wizard", source="studio", notify=False)
    return {"shown": shown, "note": "" if shown else "This system has no notify-send (Linux) or osascript (macOS), "
                                                     "so pop-ups are skipped; the activity log still records everything."}


@router.post("/api/setup/finish")
def finish():
    _save({"setup": {"completed": True, "completed_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}})
    from agent import activity
    activity.emit("setup.done", "Setup finished", source="studio", notify=False)
    return {"completed": True}
