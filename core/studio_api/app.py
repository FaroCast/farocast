"""Farocast Studio API: the local backend behind the Studio UI (single user, binds to localhost by default).

Every value comes from settings (shared/cf_config); the folder stays the source of truth, the ledger indexes it.
Run: ./farocast start (serves the API and the built UI on one port).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib
import re
import shutil
import sys
import urllib.request
import uuid
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core"))
sys.path.insert(0, str(ROOT / "shared"))

import yaml  # noqa: E402
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402

import cf_config  # noqa: E402
from studio_api import security  # noqa: E402
from agent import override, runner  # noqa: E402
from agent.runtime import session_factory  # noqa: E402
from content_lint import lint_text, load_config as lint_config  # noqa: E402
from content_lint.images import image_findings  # noqa: E402
from db import ledger  # noqa: E402
from db.ledger_io import import_calendar, import_catalogue  # noqa: E402

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
SECRET_KEY = re.compile(r"(api_key|token|secret|password)$", re.I)

app = FastAPI(title="Farocast Studio API")
_boot = cf_config.load()


async def _local_guard(request, call_next):
    """Host, origin and token checks for the local API (studio_api/security.py)."""
    bad = security.check(request.method, request.url.path, request.headers, _boot)
    if bad:
        return JSONResponse(bad[1], status_code=bad[0])
    return await call_next(request)


# The guard sits inside CORS, so a refusal still carries CORS headers and the UI can show why.
app.add_middleware(BaseHTTPMiddleware, dispatch=_local_guard)
app.add_middleware(CORSMiddleware, allow_origins=[f"http://localhost:{_boot['studio']['ui_port']}",
                                                  f"http://127.0.0.1:{_boot['studio']['ui_port']}"],
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   allow_headers=["content-type", security.TOKEN_HEADER, security.CLIENT_HEADER, "authorization"])


def cfg() -> Dict[str, Any]:
    return cf_config.load()


def workspace_root(c=None) -> pathlib.Path:
    c = c or cfg()
    root = (c.get("workspace") or {}).get("root")
    if not root:
        raise HTTPException(400, "No workspace linked yet. Set it in Settings > Workspace.")
    return pathlib.Path(root).expanduser()


def db():
    return session_factory(cfg())()


def now():
    return dt.datetime.now(dt.timezone.utc)


def real_time(value: Optional[str]) -> dt.datetime:
    """The time something really went up, as UTC. Without a zone it is the studio's own. Never in the future."""
    if not value:
        return now()
    try:
        t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(400, "give the time like 2026-12-19 18:30")
    if t.tzinfo is None:
        from zoneinfo import ZoneInfo
        t = t.replace(tzinfo=ZoneInfo((cfg().get("studio") or {}).get("timezone") or "UTC"))
    t = t.astimezone(dt.timezone.utc)
    if t > now() + dt.timedelta(minutes=5):
        raise HTTPException(400, "that time is still to come; give the time it went up")
    return t


def iso(t: Optional[dt.datetime]) -> Optional[str]:
    """ISO time in UTC; SQLite returns times without a zone, and they are stored as UTC."""
    if t is None:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).isoformat()


def mask(node: Any, name: str = "") -> Any:
    """Settings for display: secret fields show whether they are set, never their value."""
    if isinstance(node, dict):
        return {k: mask(v, str(k)) for k, v in node.items()}
    if isinstance(node, list):
        return [mask(v, name) for v in node]
    if SECRET_KEY.search(name) and isinstance(node, str):
        m = re.fullmatch(r"\$\{([A-Z0-9_]+)\}", node)
        if m:
            import os
            return {"env": m.group(1), "set": bool(os.environ.get(m.group(1)))}
        return {"env": None, "set": bool(node)}
    return node


# ---------- health ----------

FEATURES = {"clips": "clips", "library": "library", "agents": "agents", "videos": "video", "forms": "forms", "chief": "chief",
            "queue": "work_queue"}  # optional pages: name in the menu -> settings section whose `enabled` turns it on


def features(c=None) -> Dict[str, bool]:
    """Which optional parts are turned on. All are off until you turn them on in the settings."""
    c = c or cfg()
    return {name: bool((c.get(section) or {}).get("enabled")) for name, section in FEATURES.items()}


def require(section: str, label: str) -> None:
    """Refuse a request to an optional part that is off."""
    if not (cfg().get(section) or {}).get("enabled"):
        raise HTTPException(409, f"{label} is off. Turn it on in Settings ({section}.enabled: true).")

@app.get("/api/health")
def health():
    c = cfg()
    out: Dict[str, Any] = {"time": now().isoformat(), "workspace": (c.get("workspace") or {}).get("root")}
    out["features"] = features(c)
    try:
        url = f'http://{c["browser"]["worker_host"]}:{c["browser"]["worker_port"]}/health'
        with urllib.request.urlopen(url, timeout=5) as r:
            w = json.loads(r.read())
        out["browser"] = {"running": True, "connected": w.get("connected"), "busy": w.get("busy")}
    except Exception as exc:
        out["browser"] = {"running": False, "error": str(exc)[:120]}
    from agent.runtime import _routing
    routing = _routing(c)
    out["models"] = {job: (f'{s["provider"]}:{s["model"]}' if s else None) for job, s in routing["jobs"].items()}
    with db() as s:
        out["counts"] = {"topics": s.query(ledger.Topic).count(), "items": s.query(ledger.ContentItem).count(),
                         "publications": s.query(ledger.Publication).count(),
                         "waiting_approval": s.query(ledger.ScheduleEntry).filter_by(status="planned", approved_by=None).count()}
    return out


# ---------- settings ----------

class SettingsPatch(BaseModel):
    app: Optional[Dict[str, Any]] = None
    workspace: Optional[Dict[str, Any]] = None


@app.get("/api/settings")
def get_settings():
    raw = cf_config.load_raw()
    ws = {}
    try:
        wp = workspace_root() / raw["workspace"].get("config_dir", ".farocast") / "workspace.yaml"
        ws = yaml.safe_load(wp.read_text()) if wp.exists() else {}
    except HTTPException:
        pass
    if isinstance(ws, dict):  # empty boxes for account details a platform asks for (a LinkedIn page), so they can be filled in
        accounts = ws.setdefault("accounts", {}) if isinstance(ws.get("accounts", {}), dict) else {}
        for p, pc in (raw.get("platforms") or {}).items():
            if pc.get("account_fields") and isinstance(accounts.get(p, {}), dict):
                accounts[p] = {**{k: "" for k in pc["account_fields"]}, **(accounts.get(p) or {})}
    from agent.runtime import routing_path
    routing = yaml.safe_load(routing_path(cfg()).read_text())
    return {"app": mask(raw), "workspace": ws, "models": routing,
            "files": {"defaults": str(ROOT / "config/defaults.yaml"), "local": str(cf_config.local_path())}}


@app.put("/api/settings")
def put_settings(patch: SettingsPatch):
    saved = []
    if patch.app:
        try:
            saved.append(str(cf_config.save_local(patch.app)))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    if patch.workspace:
        root = workspace_root()
        wp = root / cfg()["workspace"].get("config_dir", ".farocast") / "workspace.yaml"
        current = yaml.safe_load(wp.read_text()) if wp.exists() else {}
        if wp.exists():
            shutil.copy2(wp, wp.with_suffix(f".yaml.bak-{dt.datetime.now():%Y%m%d-%H%M%S}"))
        wp.parent.mkdir(parents=True, exist_ok=True)
        tmp = wp.with_suffix(".yaml.tmp")
        tmp.write_text(yaml.safe_dump(cf_config.deep_merge(current or {}, patch.workspace), sort_keys=False, allow_unicode=True))
        tmp.replace(wp)
        saved.append(str(wp))
    return {"saved": saved}


class ModelsPatch(BaseModel):
    models: Dict[str, Any]


@app.put("/api/models")
def put_models(patch: ModelsPatch):
    """Edit the model routing (slots, and which slot or model does which job). Written to $FAROCAST_HOME/models.yaml,
    starting from the shipped default the first time; the previous file is kept as a backup."""
    from agent.runtime import routing_path, user_routing_path
    src, path = routing_path(cfg()), user_routing_path()
    current = yaml.safe_load(src.read_text()) or {}
    merged = cf_config.deep_merge(current, {k: v for k, v in patch.models.items() if k != "jobs"})
    if "jobs" in patch.models:  # the job list is sent whole, so a removed fallback or option really goes
        merged["jobs"] = patch.models["jobs"]
    for job, spec in (merged.get("jobs") or {}).items():
        if not spec.get("slot") and not (spec.get("provider") and spec.get("model")):
            raise HTTPException(400, f"job {job}: give a slot, or a provider and a model")
    if "backup" in merged and not merged["backup"]:  # a preset or the form removed the shared backup
        merged.pop("backup")
    elif merged.get("backup") and not (merged["backup"].get("slot") or (merged["backup"].get("provider") and merged["backup"].get("model"))):
        raise HTTPException(400, "backup: give a slot, or a provider and a model")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_suffix(f".yaml.bak-{dt.datetime.now():%Y%m%d-%H%M%S}"))
    head = "".join(l for l in src.read_text().splitlines(True) if l.startswith("#"))
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(head + yaml.safe_dump(merged, sort_keys=False, allow_unicode=True))
    tmp.replace(path)
    return {"saved": [str(path)]}


# ---------- workspace and library ----------

@app.post("/api/workspace/scan")
def scan_workspace():
    root = workspace_root()
    c = cfg()
    content = (c.get("workspace_settings") or {}).get("content") or {}
    with db() as s:
        result = import_catalogue(s, root, actor="studio:scan")
        cal = root / content.get("calendar", "content-calendar.csv")
        result["calendar_rows"] = import_calendar(s, cal) if cal.exists() else 0
        s.commit()
    return result


@app.get("/api/topics")
def topics():
    with db() as s:
        items = s.query(ledger.ContentItem).all()
        pubs = {p.content_item_id: p for p in s.query(ledger.Publication).all()}
        by_topic: Dict[Any, List] = defaultdict(list)
        for it in items:
            by_topic[it.topic_id].append(it)
        out = []
        for t in s.query(ledger.Topic).all():
            its = by_topic.get(t.id, [])
            platforms = {}
            for it in its:
                p = pubs.get(it.id)
                platforms[it.platform] = {"status": it.status, "url": p.url if p else None}
            last = max((pubs[i.id].published_at for i in its if i.id in pubs and pubs[i.id].published_at), default=None)
            out.append({"slug": t.slug, "title": t.title or t.slug, "status": t.status, "items": len(its),
                        "live": sum(1 for i in its if i.id in pubs), "platforms": platforms,
                        "last_published": iso(last)})
    have = {t["slug"] for t in out}
    try:  # project folders in the workspace that the ledger has not seen yet (a new workspace, a folder made by hand)
        from studio_api.library import scan
        for p in scan(cfg()):
            if p["slug"] not in have and not p.get("parent"):
                out.append({"slug": p["slug"], "title": p["title"], "status": p["stage"], "items": p["counts"]["posts"],
                            "live": p["counts"]["live"], "platforms": {}, "last_published": None})
    except Exception:  # an unreadable folder never hides the ledger's topics
        pass
    out.sort(key=lambda x: (x["last_published"] or "", x["slug"]), reverse=True)
    return out


@app.get("/api/topics/{slug}")
def topic(slug: str):
    with db() as s:
        t = s.query(ledger.Topic).filter_by(slug=slug).first()
        if not t:
            raise HTTPException(404, "topic not found")
        items = s.query(ledger.ContentItem).filter_by(topic_id=t.id).all()
        pubs = {p.content_item_id: p for p in s.query(ledger.Publication).filter(
            ledger.Publication.content_item_id.in_([i.id for i in items])).all()}
        return {"slug": t.slug, "title": t.title, "status": t.status, "notes": t.notes, "items": [
            {"id": str(i.id), "platform": i.platform, "kind": i.kind, "status": i.status, "title": i.title,
             "source_path": i.source_path, "url": pubs[i.id].url if i.id in pubs else None,
             "published_at": iso(pubs[i.id].published_at) if i.id in pubs else None}
            for i in items]}


# ---------- compose, approvals, publishing ----------

class Draft(BaseModel):
    text: str
    platform: str
    general: bool = False
    review: bool = True
    source: Optional[str] = None  # the article the post comes from; the review reports contradictions with it
    # Images that go with the post but are not in its text: {"path": ..., "alt": ...}, the path relative to the
    # workspace or the media folder. The image check also reads images embedded in the text.
    images: List[Dict[str, Any]] = []


def _attached(images: List[Dict[str, Any]], bases: List[pathlib.Path]) -> List[Dict[str, Any]]:
    out = []
    for im in images or []:
        rel = str(im.get("path") or "")
        hit = None
        for base in bases if rel else []:
            cand = (base / rel).resolve()
            if cand.is_file() and base.resolve() in cand.parents:
                hit = cand
                break
        out.append({"src": rel, "alt": im.get("alt"), "path": str(hit) if hit else None})
    return out


@app.post("/api/compose/check")
def compose_check(d: Draft):
    findings = lint_text(d.text, d.platform, lint_config(workspace_root()), general=d.general)
    bases = [workspace_root(), media_root()]
    findings += image_findings(d.text, d.platform, cfg(), bases, _attached(d.images, bases))
    out: Dict[str, Any] = {"findings": [f.__dict__ for f in findings]}
    if d.review and not any(f.severity == "error" for f in findings):
        try:
            out["review"] = runner.review(d.text, cfg(), d.platform, d.source)
        except Exception as exc:
            out["review"] = {"ok": None, "error": str(exc)[:300]}
    return out


class PlatformPost(BaseModel):
    platform: str
    text: str


class QueueRequest(BaseModel):
    posts: List[PlatformPost]  # one per chosen platform; texts may differ per platform
    general: bool = False
    topic: str = "general-posts"
    scheduled_for: Optional[str] = None  # ISO time; empty means "right after approval"


@app.post("/api/queue")
def queue(q: QueueRequest):
    if not q.posts:
        raise HTTPException(400, "choose at least one platform")
    group = str(uuid.uuid4())
    when = dt.datetime.fromisoformat(q.scheduled_for.replace("Z", "+00:00")).astimezone(dt.timezone.utc) if q.scheduled_for else now()
    ids = []
    with db() as s:
        t = s.query(ledger.Topic).filter_by(slug=q.topic).first() or ledger.Topic(slug=q.topic, title=q.topic, status="draft")
        s.add(t); s.flush()
        for p in q.posts:
            item = ledger.ContentItem(topic_id=t.id, platform=p.platform, kind="post", status="draft", title=library.post_title(p.text),
                                      body_sha256=hashlib.sha256(p.text.encode()).hexdigest(),
                                      extra={"text": p.text, "general": q.general, "group": group})
            s.add(item); s.flush()
            e = ledger.ScheduleEntry(content_item_id=item.id, platform=p.platform, scheduled_for=when, method="live", status="planned")
            s.add(e); s.flush()
            ids.append(str(e.id))
        s.add(ledger.AuditEvent(actor="studio", action="queued", entity_type="post_group", entity_id=group,
                                after={"platforms": [p.platform for p in q.posts]}))
        s.commit()
    return {"group": group, "entries": ids}


def destination(platform: str, c=None) -> Dict[str, Any]:
    """Where a post on this platform goes, in words and as a link, from the workspace accounts (Approvals shows it)."""
    c = c or cfg()
    pc = (c.get("platforms") or {}).get(platform) or {}
    acc = ((c.get("workspace_settings") or {}).get("accounts") or {}).get(platform) or {}
    fill = lambda t: t.format(**{k: v for k, v in acc.items() if isinstance(v, str)}) if t else None
    try:
        if platform == "x" and acc.get("handle"):
            return {"label": f'@{acc["handle"]} on X', "url": fill(pc.get("profile_url"))}
        if platform == "linkedin" and acc.get("profile"):
            return {"label": f'your LinkedIn feed (in/{acc["profile"]})', "url": fill(pc.get("profile_url"))}
        if platform == "substack":
            pub = acc.get("main") or (acc.get("publications") or [None])[0]
            if pub:
                url = (pc.get("url_template") or "").format(publication=pub)
                return {"label": f"{pub}.substack.com", "url": url}
        if platform == "medium" and (acc.get("profile_url") or acc.get("handle")):
            url = acc.get("profile_url") or f'https://medium.com/@{acc["handle"]}'
            return {"label": url.split("//")[-1], "url": url}
        if platform == "instagram" and acc.get("handle"):
            return {"label": f'@{acc["handle"]} on Instagram', "url": fill(pc.get("profile_url"))}
        if platform == "linkedin_page" and (acc.get("page_url") or acc.get("admin_url")):
            name = str(acc.get("name") or "").strip()
            url = acc.get("page_url") or acc["admin_url"]
            # open_url: where you start the post (the page's admin view), when it differs from the page itself
            return {"label": f"{name} LinkedIn page" if name else "your LinkedIn page", "url": url,
                    "open_url": acc.get("admin_url") or url}
        if platform == "bluesky" and pc.get("handle"):
            h = pc["handle"].lstrip("@")
            return {"label": f"@{h} on Bluesky", "url": f"https://bsky.app/profile/{h}"}
        if platform == "mastodon" and pc.get("base_url"):
            host = pc["base_url"].split("//")[-1].rstrip("/")
            return {"label": f"your account on {host}", "url": pc["base_url"]}
        if pc.get("method") == "manual" and pc.get("upload_url"):  # video hosts: you upload, Farocast keeps the record
            return {"label": f"{platform}, uploaded by you", "url": pc["upload_url"]}
    except (KeyError, IndexError, ValueError):
        pass
    names = {"x": "X", "linkedin": "LinkedIn", "linkedin_newsletter": "LinkedIn newsletter", "linkedin_page": "LinkedIn page"}
    return {"label": f"your {names.get(platform, platform.title())} account", "url": None}


def offered(platform: str, c=None) -> bool:
    """Whether Studio offers this platform as a place to post. A platform with requires_account (a LinkedIn page) is
    offered only once its accounts entry in the workspace settings has one of those fields filled in."""
    c = c or cfg()
    need = ((c.get("platforms") or {}).get(platform) or {}).get("requires_account")
    if not need:
        return True
    acc = ((c.get("workspace_settings") or {}).get("accounts") or {}).get(platform) or {}
    return isinstance(acc, dict) and any(str(acc.get(k) or "").strip() for k in need)


def day0_extras(c=None) -> List[Dict[str, str]]:
    """publishing.day0_extra_posts from the workspace settings, each as {platform, links_to, link_key}: a post on that
    platform on the day an article (or video) goes live, linking to it. links_to names the platform whose live link the
    post carries (substack, medium, youtube ...); link_key is the front-matter field that holds that link. Entries for a
    platform Studio does not know or does not offer (a LinkedIn page not set up yet) are left out, never an error."""
    c = c or cfg()
    rows = ((c.get("workspace_settings") or {}).get("publishing") or {}).get("day0_extra_posts") or []
    keys = (c.get("layout") or {}).get("url_keys") or {}
    known = c.get("platforms") or {}
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        plat, to = str(r.get("platform") or ""), str(r.get("links_to") or r.get("link") or "")
        if plat not in known or not to or not offered(plat, c):
            continue
        out.append({"platform": plat, "links_to": to, "link_key": (keys.get(to) or [f"{to}_url"])[0]})
    return out


def _run_view(r, full=False):
    if r is None:
        return None
    out = {"id": str(r.id), "status": r.status, "trigger": r.trigger, "current_step": r.current_step,
           "started_at": iso(r.started_at), "ended_at": iso(r.ended_at), "error": r.error}
    if full:
        out["steps"], out["result"] = r.steps or [], r.result
    else:
        out["steps"] = [{k: st.get(k) for k in ("name", "status", "ms", "detail")} for st in (r.steps or [])]
    return out


def _entry_view(e, item, topic, run=None, c=None):
    return {"run": _run_view(run), "destination": destination(e.platform, c), "group": (item.extra or {}).get("group") if item else None,"id": str(e.id), "platform": e.platform, "status": e.status, "scheduled_for": iso(e.scheduled_for),
            "approved_by": e.approved_by, "live_url": e.live_url, "error": e.error, "method": e.method,
            "text": (item.extra or {}).get("text") if item else None, "topic": topic.slug if topic else None,
            "general": (item.extra or {}).get("general", False) if item else False,
            "override": override.active(item.extra, (item.extra or {}).get("text")) if item else None}


@app.get("/api/schedule")
def schedule(status: Optional[str] = None, id: Optional[str] = None, since_hours: Optional[float] = None):
    with db() as s:
        q = s.query(ledger.ScheduleEntry)
        if id:
            q = q.filter(ledger.ScheduleEntry.id == uuid.UUID(id))
        if since_hours:  # also show what went live recently, so a finished post does not vanish from the page
            q = q.filter(ledger.ScheduleEntry.updated_at >= now() - dt.timedelta(hours=since_hours))
        if status:
            q = q.filter(ledger.ScheduleEntry.status.in_(status.split(",")))
        out, c = [], cfg()
        for e in q.order_by(ledger.ScheduleEntry.scheduled_for).all():
            item = s.get(ledger.ContentItem, e.content_item_id) if e.content_item_id else None
            topic = s.get(ledger.Topic, item.topic_id) if item else None
            run = s.query(ledger.PublishRun).filter_by(schedule_entry_id=e.id).order_by(ledger.PublishRun.started_at.desc()).first()
            out.append(_entry_view(e, item, topic, run, c))
        return out


class Decision(BaseModel):
    by: str
    note: Optional[str] = None
    # Approve anyway: each part must be asked for on purpose, with a reason; see agent/override.py.
    override_review: bool = False  # skip the model review for this text
    override_lint: bool = False    # let errors from the writer's own automatic checks pass for this text
    reason: Optional[str] = None


def _entry(s, entry_id):
    e = s.get(ledger.ScheduleEntry, uuid.UUID(entry_id))
    if not e:
        raise HTTPException(404, "post not found")
    return e


def _due(e) -> bool:
    t = e.scheduled_for if e.scheduled_for.tzinfo else e.scheduled_for.replace(tzinfo=dt.timezone.utc)
    return t <= now()


@app.post("/api/schedule/{entry_id}/approve")
def approve(entry_id: str, d: Decision, request: Request):
    ov = None
    with db() as s:
        e = _entry(s, entry_id)
        if e.status == "posted":
            raise HTTPException(400, "this post is already live")
        item = s.get(ledger.ContentItem, e.content_item_id)
        extra = dict(item.extra or {}) if item else {}
        extra.pop("override", None)  # every approval decides afresh; an old override never carries over
        if d.override_review or d.override_lint:
            last = s.query(ledger.PublishRun).filter_by(schedule_entry_id=e.id).order_by(ledger.PublishRun.started_at.desc()).first()
            try:
                ov = override.make(extra.get("text", ""), d.by, d.reason, review=d.override_review, lint=d.override_lint,
                                   found=(last.error if last else None) or e.error)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
            extra["override"] = ov
        if item:
            item.extra = extra
        e.approved_by, e.approved_at, e.status, e.error = d.by, now(), "queued", None
        via = security.client_of(request.headers)  # the token-holding client that sent it (studio, cli, an agent)
        s.add(ledger.AuditEvent(actor=d.by, action="approved_anyway" if ov else "approved", entity_type="schedule_entry",
                                entity_id=entry_id, note=(ov or {}).get("reason") or d.note, after={**(ov or {}), "via": via}))
        s.commit()
        due, platform = _due(e), e.platform
    if ov:
        from agent import activity
        parts = " and ".join(p for p, on in (("the model review", ov["review"]), ("your automatic checks", ov["lint"])) if on)
        activity.emit("approval.override", f"Approved anyway on {platform}: overrides {parts}", override.describe(ov),
                      level="warn", source="studio", data={"entry": entry_id, "via": via, **{k: ov[k] for k in ("review", "lint", "by", "at", "reason", "found")}})
    run = runner.start(entry_id, "approval") if due else None  # due now: start at once, not at the next scheduler tick
    return {"ok": True, "run": run}


@app.post("/api/schedule/{entry_id}/reject")
def reject(entry_id: str, d: Decision):
    with db() as s:
        e = _entry(s, entry_id)
        e.status = "cancelled"
        s.add(ledger.AuditEvent(actor=d.by, action="rejected", entity_type="schedule_entry", entity_id=entry_id, note=d.note))
        s.commit()
    return {"ok": True}


@app.post("/api/schedule/{entry_id}/publish")
def publish_now(entry_id: str):
    """Start (or join) the publish run for an approved post; returns at once with the run id to follow."""
    with db() as s:
        e = _entry(s, entry_id)
        if e.status == "failed":
            e.status, e.error = "queued", None
            s.commit()
    try:
        return runner.start(entry_id, "manual")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/schedule/{entry_id}/rehearse")
def rehearse(entry_id: str):
    """Run every step without posting: rules, model review, typing and reading back in the browser."""
    try:
        return runner.start(entry_id, "rehearsal")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


class EditText(BaseModel):
    text: str


@app.put("/api/schedule/{entry_id}")
def edit_entry(entry_id: str, body: EditText):
    with db() as s:
        e = _entry(s, entry_id)
        if e.status == "posted":
            raise HTTPException(400, "already live; edit it on the platform")
        item = s.get(ledger.ContentItem, e.content_item_id)
        item.extra = {k: v for k, v in {**(item.extra or {}), "text": body.text}.items() if k != "override"}  # new text, new checks
        item.body_sha256 = hashlib.sha256(body.text.encode()).hexdigest()
        s.add(ledger.AuditEvent(actor="studio", action="edited", entity_type="schedule_entry", entity_id=entry_id))
        s.commit()
    return {"ok": True}


class MarkPosted(BaseModel):
    url: str
    by: str


@app.post("/api/schedule/{entry_id}/mark_posted")
def mark_posted(entry_id: str, body: MarkPosted):
    if not body.url.startswith("http"):
        raise HTTPException(400, "paste the full link of the live post")
    with db() as s:
        e = _entry(s, entry_id)
        item = s.get(ledger.ContentItem, e.content_item_id)
        e.status, e.live_url, e.error, e.method = "posted", body.url, None, "manual"
        item.status = "published"
        from .sync import _canon
        if not any(_canon(q.url) == _canon(body.url) for q in s.query(ledger.Publication).filter_by(platform=e.platform).all()):
            s.add(ledger.Publication(content_item_id=item.id, platform=e.platform, url=body.url, published_at=now()))
        s.add(ledger.AuditEvent(actor=body.by, action="marked_posted", entity_type="schedule_entry", entity_id=entry_id,
                                after={"url": body.url}))
        s.commit()
    return {"ok": True}


@app.get("/api/calendar")
def calendar(start: str, end: str):
    """What went live (the ledger's publications) between two dates, for the calendar.

    Queued posts still come from /api/schedule; this adds the record of what was published, so past weeks are not empty.
    """
    try:
        a = dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc)
        b = dt.datetime.fromisoformat(end).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        raise HTTPException(400, "start and end are dates like 2026-12-01")
    with db() as s:
        rows = (s.query(ledger.Publication, ledger.ContentItem, ledger.Topic)
                .outerjoin(ledger.ContentItem, ledger.Publication.content_item_id == ledger.ContentItem.id)
                .outerjoin(ledger.Topic, ledger.ContentItem.topic_id == ledger.Topic.id)
                .filter(ledger.Publication.published_at >= a, ledger.Publication.published_at < b)
                .order_by(ledger.Publication.published_at).all())
        return [{"id": str(p.id), "platform": p.platform, "url": p.url, "at": iso(p.published_at),
                 "title": insights._title(i, t, p.url),
                 "topic": t.slug if t else None, "path": i.source_path if i else None} for p, i, t in rows]


@app.get("/api/runs")
def runs(limit: int = 50, entry: Optional[str] = None):
    with db() as s:
        q = s.query(ledger.PublishRun)
        if entry:
            q = q.filter_by(schedule_entry_id=uuid.UUID(entry))
        return [_run_view(r) | {"platform": r.platform, "entry": str(r.schedule_entry_id)}
                for r in q.order_by(ledger.PublishRun.started_at.desc()).limit(limit).all()]


@app.get("/api/runs/{run_id}")
def run_detail(run_id: str):
    with db() as s:
        r = s.get(ledger.PublishRun, uuid.UUID(run_id))
        if not r:
            raise HTTPException(404, "run not found")
        return _run_view(r, full=True) | {"platform": r.platform, "entry": str(r.schedule_entry_id)}


@app.get("/api/runs/{run_id}/screenshot")
def run_screenshot(run_id: str, path: str):
    base = runner.runs_dir(cfg()) / run_id
    f = pathlib.Path(path).resolve()
    if base.resolve() not in f.parents or not f.exists():
        raise HTTPException(404, "no screenshot")
    return FileResponse(f)


@app.post("/api/browser/snapshot")
def browser_snapshot():
    """Screenshot of the tab the agents control, as it is now. Waits for a running task to finish first."""
    c = cfg()
    d = runner.runs_dir(c) / "browser"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{now().strftime('%Y%m%d-%H%M%S')}.png"
    try:
        req = urllib.request.Request(f'http://{c["browser"]["worker_host"]}:{c["browser"]["worker_port"]}/run',
                                     data=json.dumps({"task": "browser.snapshot", "args": {"path": str(path)}}).encode(),
                                     headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.loads(r.read())
    except Exception as exc:
        raise HTTPException(503, f"The browser worker is not answering: {exc}")
    if not res.get("ok"):
        raise HTTPException(502, res.get("error", "snapshot failed")[:300])
    return {**res["result"], "image": f"/api/runs/browser/screenshot?path={path}"}


@app.post("/api/ledger/export")
def ledger_export():
    """Every ledger table (topics, posts, schedule, publications, metrics, comments, audit log) written as CSV files, so the calendar and audit
    log can be read outside Studio. Into the Farocast home folder, exports/ledger-<time>/."""
    from db.ledger_io import export_all
    out = pathlib.Path(cf_config.cf_home()) / "exports" / f"ledger-{now().strftime('%Y%m%d-%H%M%S')}"
    with db() as s:
        counts = export_all(s, out)
    return {"folder": str(out), "tables": counts, "rows": sum(counts.values())}


from studio_api import writing  # noqa: E402  (rules, ideas, briefs, derive, topic files)
from studio_api import settings_extra  # noqa: E402  (keys, model lists, drop-down choices)
from studio_api import library  # noqa: E402  (projects from the content folder, audit)
from studio_api import insights  # noqa: E402  (metrics agent, Insights advice)
from studio_api import comments  # noqa: E402  (comments inbox, reply drafts, replies)
from studio_api import sync  # noqa: E402  (what is live on each platform, matched to the files)
from studio_api import files  # noqa: E402  (Files view: browse, edit and search the workspace)
from studio_api import hub  # noqa: E402  (Home, notifications, the update run)
from studio_api import brainstorm  # noqa: E402  (research an idea, outline it, make it a project)
from studio_api import images  # noqa: E402  (Images: generate, search the web, save with provenance, collection)
from studio_api import profile  # noqa: E402  (Writer profile: measured style and the confirmed graph)
app.include_router(writing.router)
app.include_router(files.router)
app.include_router(hub.router)
app.include_router(brainstorm.router)
app.include_router(images.router)
app.include_router(profile.router)
app.include_router(settings_extra.router)
app.include_router(library.router)
app.include_router(insights.router)
app.include_router(comments.router)
app.include_router(sync.router)
from studio_api import setup as setup_routes  # noqa: E402  (first-run wizard, model privacy)
app.include_router(setup_routes.router)
from studio_api import connect  # noqa: E402  (OAuth connections: LinkedIn)
app.include_router(connect.router)
from studio_api import clips  # noqa: E402  (Clips: the clip log, off unless clips.enabled)
app.include_router(clips.router)
from studio_api import materials  # noqa: E402  (Library: what was once found, with search, off unless library.enabled)
app.include_router(materials.router)
from studio_api import agents as team_api  # noqa: E402  (Agents: the team, its log and its jobs, off unless agents.enabled)
from studio_api import writer_graph  # noqa: E402  (the writer graph the agents read, with the team)
app.include_router(team_api.router)
app.include_router(writer_graph.router)
from studio_api import video  # noqa: E402  (Videos: narrated demo videos from a script, off unless video.enabled)
app.include_router(video.router)
from studio_api import model_presets  # noqa: E402  (Settings > Models: presets, where text goes)
app.include_router(model_presets.router)
from studio_api import remote_storage  # noqa: E402  (a bucket or folder as the workspace: pull, Update live)
from studio_api import tutorials  # noqa: E402  (docs/tutorials, opened from Settings > How to connect)
app.include_router(remote_storage.router)
app.include_router(tutorials.router)
from studio_api import checks  # noqa: E402  (AI-text and copied-text checks before publishing, experimental)
app.include_router(checks.router)
from studio_api import gifs  # noqa: E402  (Images > Make a GIF, made on this computer)
app.include_router(gifs.router)
from studio_api import patreon  # noqa: E402  (Patreon, read only)
app.include_router(patreon.router)
from studio_api import guests  # noqa: E402  (Guests: the people in the shows and clips)
from studio_api import graphs  # noqa: E402  (Shared graphs: export, import, search across)
app.include_router(guests.router)
app.include_router(graphs.router)
from studio_api import forms as forms_api  # noqa: E402  (Settings > Forms: fill a form, leave the final press)
app.include_router(forms_api.router)
from studio_api import chief as chief_api  # noqa: E402  (the chief agent: Home chat, farocast chief; off unless chief.enabled)
from studio_api import workqueue as work_api  # noqa: E402  (Home > Queue: what work is left, claims; off unless work_queue.enabled)
app.include_router(chief_api.router)
app.include_router(work_api.router)


@app.get("/api/capabilities")
def capabilities():
    """What each platform can do right now: posted automatically, typed for a check only, or manual."""
    c = cfg()
    ws = (c.get("workspace_settings") or {}).get("publishing") or {}
    tasks = runner.worker_tasks(c)
    out = {}
    from platform_api import ADAPTERS
    consent = (c.get("safety") or {}).get("browser_consent") or {}
    for p, pc in (c.get("platforms") or {}).items():
        if not offered(p, c):  # a LinkedIn page only once the workspace names it
            continue
        m, on = pc.get("method", "manual"), pc.get("enabled", True)
        if m == "api":
            post = dry = bool(on and p in ADAPTERS)
        elif m == "browser":
            post, dry = bool(on and consent.get(p) and f"{p}.post" in tasks), bool(on and consent.get(p) and f"{p}.dry_run" in tasks)
        else:
            post = dry = False
        out[p] = {"method": m, "enabled": on, "post": post, "dry_run": dry,
                  "char_limit": pc.get("char_limit"), "link_length": pc.get("link_length"),
                  "destination": destination(p, c)}
    return {"worker_running": bool(tasks), "platforms": out, "day0": ws.get("day0_platforms") or [],
            "day0_extra": day0_extras(c)}


# ---------- scheduler: approved posts whose time has come ----------

def _due_entries():
    with db() as s:
        rows = s.query(ledger.ScheduleEntry).filter(ledger.ScheduleEntry.status == "queued",
                                                    ledger.ScheduleEntry.approved_by.isnot(None),
                                                    ledger.ScheduleEntry.method == "live").all()
        if runner.in_quiet_hours(cfg()):
            return []  # quiet hours: due posts wait until they end
        return [str(e.id) for e in rows if _due(e)]


def _summary(result) -> tuple:
    """("LinkedIn 11 read, X 7 read 2 failed", worst level) from {platform: {read, failed, error}}."""
    parts, level = [], "info"
    for plat, r in (result or {}).items():
        if not isinstance(r, dict):
            continue
        got = r.get("read", r.get("checked", 0))
        bad = r.get("failed", 0)
        parts.append(f"{plat} {got} read" + (f", {r['new']} new" if r.get("new") else "") + (f", {bad} failed" if bad else "") + (f" ({r['error'][:80]})" if r.get("error") else ""))
        if bad or r.get("error"):
            level = "warn"
    return "; ".join(parts) or "nothing to read", level


def _scheduler_loop():
    import time
    from agent import activity
    last_audit = 0.0
    last_metrics = time.time()  # first read after one interval, not at every restart
    activity.emit("scheduler.up", "Scheduler started", "Checks run on their own while Studio is running.", source="scheduler",
                  notify=False)
    while True:
        sch = cfg().get("scheduler") or {}
        hours = float(sch.get("library_audit_hours") or 0)
        mh = float(sch.get("metrics_refresh_hours") or 0)
        if hours and time.time() - last_audit > hours * 3600:
            last_audit = time.time()
            try:
                with activity.job("audit", "Library audit (files only, no browser)", quiet=True) as j:
                    r = library.run_audit("scheduler")
                    ch = r.get("changes") if isinstance(r, dict) else None
                    j.done(f"{r.get('projects')} projects, {len(ch) if isinstance(ch, list) else ch} changes" if isinstance(r, dict) else "")
            except Exception as exc:  # an audit failure never stops publishing
                print("library audit:", exc, flush=True)
        if mh and time.time() - last_metrics > mh * 3600:
            last_metrics = time.time()
            plats = ", ".join((cfg().get("metrics") or {}).get("platforms") or [])
            try:
                with activity.job("metrics", "Scheduled check in your Chrome: post numbers", detail=plats) as j:
                    text, level = _summary(insights.refresh("scheduler"))
                    j.done(text, level=level)
            except Exception as exc:  # the worker may be busy or down; try at the next interval
                print("metrics:", exc, flush=True)
            if (cfg().get("comments") or {}).get("enabled"):
                try:
                    with activity.job("comments", "Scheduled check in your Chrome: new comments") as j:
                        text, level = _summary(comments.refresh_comments("scheduler"))  # opens only posts whose comment count went up
                        j.done(text, level=level)
                except Exception as exc:  # same as metrics: try again at the next interval
                    print("comments:", exc, flush=True)
        try:
            clips.remind()  # does nothing unless the clip log is on and remind_hours is set
        except Exception as exc:
            print("clips:", exc, flush=True)
        try:
            if sch.get("auto_publish", True):
                for entry_id in _due_entries():
                    runner.start(entry_id, "scheduler")  # joins a run already going instead of starting a second
        except Exception as exc:  # keep the loop alive; each run records its own failure
            print("scheduler:", exc, flush=True)
            activity.emit("scheduler.error", "Scheduler could not start a due post", str(exc)[:300], level="error",
                          source="scheduler")
        activity.STATE["next"] = {
            "library_audit": dt.datetime.fromtimestamp(last_audit + hours * 3600, dt.timezone.utc).isoformat(timespec="seconds") if hours else None,
            "metrics_and_comments": dt.datetime.fromtimestamp(last_metrics + mh * 3600, dt.timezone.utc).isoformat(timespec="seconds") if mh else None,
            "auto_publish": bool(sch.get("auto_publish", True)),
        }
        time.sleep(float(sch.get("poll_seconds", 30)))


@app.on_event("startup")
def _start_scheduler():
    import threading
    security.ensure_token()  # the API token the UI, the CLI and agents use; made once per install
    stale = runner.recover_stale()
    if stale:
        print(f"marked {stale} interrupted run(s) as stopped", flush=True)
    if (cfg().get("agents") or {}).get("enabled"):
        broken = team_api.O.recover(session_factory(cfg()))
        if broken:
            print(f"marked {broken} agent job(s) as stopped", flush=True)
    threading.Thread(target=_scheduler_loop, name="scheduler", daemon=True).start()


# ---------- media ----------

def media_root() -> pathlib.Path:
    c = cfg()
    md = (c.get("workspace_settings") or {}).get("content", {}).get("media_dir") or c["storage"]["media_dir"]
    p = pathlib.Path(md)
    return p if p.is_absolute() else workspace_root(c) / p


@app.get("/api/media")
def media_list(topic: Optional[str] = None):
    root = media_root()
    files = []
    if root.exists():
        for f in sorted(root.rglob("*")):
            if f.suffix.lower() in IMAGE_EXT and "/.thumbs/" not in str(f):
                rel = f.relative_to(root)
                if topic and rel.parts[0] != topic:
                    continue
                files.append({"path": str(rel), "topic": rel.parts[0] if len(rel.parts) > 1 else None,
                              "bytes": f.stat().st_size, "modified": dt.datetime.fromtimestamp(f.stat().st_mtime).isoformat()})
    return files


@app.post("/api/media")
async def media_upload(files: List[UploadFile] = File(...), topic: str = Form("inbox")):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,120}", topic):
        raise HTTPException(400, "topic must be lowercase letters, digits and hyphens")
    dest = media_root() / topic
    dest.mkdir(parents=True, exist_ok=True)
    saved = []
    for up in files:
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", pathlib.Path(up.filename or "file").name).strip("-.") or "file"
        if pathlib.Path(name).suffix.lower() not in IMAGE_EXT:
            raise HTTPException(400, f"{name}: only {sorted(IMAGE_EXT)}")
        target = dest / name
        k = 1
        while target.exists():
            target = dest / f"{pathlib.Path(name).stem}-{k}{pathlib.Path(name).suffix}"; k += 1
        tmp = target.with_suffix(target.suffix + ".part")
        with tmp.open("wb") as fh:
            shutil.copyfileobj(up.file, fh)
        tmp.replace(target)
        saved.append(str(target.relative_to(media_root())))
    with db() as s:
        s.add(ledger.AuditEvent(actor="studio", action="media_uploaded", entity_type="media", after={"files": saved}))
        s.commit()
    return {"saved": saved}


@app.get("/api/media/file/{path:path}")
def media_file(path: str, thumb: bool = False):
    root = media_root().resolve()
    f = (root / path).resolve()
    if root not in f.parents or not f.exists():
        raise HTTPException(404, "not found")
    if thumb and f.suffix.lower() != ".gif":
        t = root / ".thumbs" / (hashlib.sha1(str(f).encode()).hexdigest() + ".jpg")
        if not t.exists() or t.stat().st_mtime < f.stat().st_mtime:
            from PIL import Image
            t.parent.mkdir(exist_ok=True)
            with Image.open(f) as im:
                im.thumbnail((480, 480)); im.convert("RGB").save(t, quality=82)
        return FileResponse(t)
    return FileResponse(f)


# ---------- activity and insights ----------

@app.get("/api/activity")
def activity_log(limit: int = 200, since: Optional[str] = None, level: str = "debug"):
    """The activity log, newest first: scheduled checks, publish runs step by step, browser tasks (see agent/activity.py)."""
    from agent import activity
    return activity.recent(min(limit, 2000), since, level)


@app.get("/api/activity/now")
def activity_now():
    """What runs at this moment: the API's own job, the browser worker's task with its lines so far, publish runs going,
    and when the next automatic check is due."""
    from agent import activity
    c = cfg()
    worker_now: Dict[str, Any] = {"reachable": False}
    try:
        with urllib.request.urlopen(runner._worker_url(c, "/progress"), timeout=3) as r:
            prog = json.loads(r.read())
        worker_now = {"reachable": True, "task": prog.get("task"), "started": prog.get("started"),
                      "lines": [x.get("text") for x in (prog.get("lines") or [])][-15:]}
    except Exception as exc:
        worker_now["error"] = str(exc)[:120]
    with db() as s:
        runs = s.query(ledger.PublishRun).filter_by(status="running").all()
        live = [{"id": str(r.id), "platform": r.platform, "trigger": r.trigger, "step": r.current_step,
                 "started": iso(r.started_at)} for r in runs]
    return {"job": activity.STATE.get("job"), "job_started": activity.STATE.get("job_started"),
            "worker": worker_now, "publish_runs": live, "next": activity.STATE.get("next") or {},
            "log_file": str(activity.log_path())}


@app.get("/api/audit")
def audit_log(limit: int = 50):
    with db() as s:
        rows = s.query(ledger.AuditEvent).order_by(ledger.AuditEvent.at.desc()).limit(limit).all()
        return [{"at": iso(r.at), "actor": r.actor, "action": r.action, "entity": r.entity_type, "entity_id": r.entity_id, "note": r.note,
                 "after": r.after} for r in rows]


@app.get("/api/insights/overview")
def insights_overview():
    with db() as s:
        pubs = s.query(ledger.Publication).all()
        by_platform = Counter(p.platform for p in pubs)
        by_month = Counter(p.published_at.strftime("%Y-%m") for p in pubs if p.published_at)
        snaps = s.query(ledger.MetricSnapshot).count()
    return {"publications_by_platform": dict(by_platform), "publications_by_month": dict(sorted(by_month.items())),
            "metric_snapshots": snaps}


# ---------- the built UI (ui/out), served on the same port as the API ----------

def _mount_ui() -> None:
    import os
    from fastapi.responses import RedirectResponse
    from fastapi.staticfiles import StaticFiles
    out = pathlib.Path(os.environ.get("FAROCAST_UI_DIR") or pathlib.Path(__file__).resolve().parents[2] / "ui" / "out")
    if not (out / "index.html").exists():
        @app.get("/", include_in_schema=False)
        def _no_ui():
            return {"farocast": "the API is running, but the UI is not built yet. Run: farocast build-ui"}
        return

    @app.get("/", include_in_schema=False)
    def _root():
        return RedirectResponse("/studio/")

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"], include_in_schema=False)
    def _api_not_found(rest: str):  # an unknown API path answers in JSON, not with the UI's 404 page
        raise HTTPException(404, f"no API endpoint /api/{rest}")

    app.mount("/", StaticFiles(directory=out, html=True), name="ui")


_mount_ui()
