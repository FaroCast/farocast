"""Comments: reads the comments under live posts (X and LinkedIn through the browser worker, Substack through its
public JSON, Bluesky and Mastodon through their official APIs), keeps them in the ledger as an inbox, drafts replies with the local model in the owner's voice, and
replies through the browser only when the owner clicks Post reply in Studio.

Only posts whose comment count went up since the last read are opened, so a browser run stays short. Settings live
under `comments:` in config/defaults.yaml.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib
import re
import threading
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import rulefiles
from agent.runtime import chat_json, worker
from content_lint import lint_text, load_config as lint_config

router = APIRouter()
_LOCK = threading.Lock()
_STATE: Dict[str, Any] = {"running": False, "started": None, "ended": None, "result": None, "error": None}
STATUSES = ("new", "seen", "replied", "ignored", "flagged")
_URL = re.compile(r"https?://\S+")


def _app():
    from studio_api import app as A  # noqa: WPS433 (deferred: app.py imports this module)
    return A


def _cc(c) -> Dict[str, Any]:
    return c.get("comments") or {}


def _first_url(url: str) -> Optional[str]:
    """Some ledger links carry a note after the link ("<url> ; single tweet <url>"); the first link is the post."""
    m = _URL.search(url or "")
    return m.group(0).rstrip(";,") if m else None


def _state_file(c) -> pathlib.Path:
    p = pathlib.Path(c["storage"]["backups_dir"]).expanduser().parent / "comments"
    p.mkdir(parents=True, exist_ok=True)
    return p / "read-state.json"


def _load_state(c) -> Dict[str, Any]:
    f = _state_file(c)
    try:
        return json.loads(f.read_text()) if f.exists() else {}
    except ValueError:
        return {}


def _save_state(c, st: Dict[str, Any]) -> None:
    f = _state_file(c)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(st, indent=1))
    tmp.replace(f)


def _aware(t: Optional[dt.datetime]) -> Optional[dt.datetime]:
    return None if t is None else (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc))


def _parse_time(v: Any) -> Optional[dt.datetime]:
    if not v or not isinstance(v, str):
        return None
    try:
        return _aware(dt.datetime.fromisoformat(v.replace("Z", "+00:00")))
    except ValueError:
        return None


_REL = {"s": 1, "m": 60, "min": 60, "h": 3600, "hr": 3600, "d": 86400, "w": 604800, "mo": 2592000, "y": 31536000, "yr": 31536000}


def _parse_shown_time(v: Any, now: dt.datetime) -> Optional[dt.datetime]:
    """The time a page shows instead of a timestamp: "5h", "3d", "2w", "1mo" (relative), "Aug 20" or "Aug 20, 2025".
    Approximate by nature; kept for sorting only, the shown text stays in raw."""
    if not v or not isinstance(v, str):
        return None
    t = v.strip().split("•")[0].strip().rstrip(".")
    m = re.fullmatch(r"(\d+)\s*(s|m|min|h|hr|d|w|mo|y|yr)", t)
    if m:
        return now - dt.timedelta(seconds=int(m.group(1)) * _REL[m.group(2)])
    for fmt in ("%b %d, %Y", "%b %d"):
        try:
            d = dt.datetime.strptime(t, fmt)
        except ValueError:
            continue
        if fmt == "%b %d":
            d = d.replace(year=now.year)
            if d.replace(tzinfo=dt.timezone.utc) > now:
                d = d.replace(year=now.year - 1)
        return d.replace(tzinfo=dt.timezone.utc)
    return None


def _ext_id(row: Dict[str, Any]) -> str:
    if row.get("external_id"):
        return str(row["external_id"])[:255]
    key = f'{row.get("author_url") or row.get("author_name")}|{(row.get("text") or "").strip()}|{row.get("posted_at") or row.get("time_text") or ""}'
    return "h:" + hashlib.sha256(key.encode()).hexdigest()[:40]


# ---------- choosing which posts to open ----------

def _targets(s, platform: str, c, force: bool) -> List[Dict[str, Any]]:
    """Publications on `platform` worth opening: never read for comments (opened once), or with a comment count
    above the one seen at the last read. Newest first, capped (Substack is not capped: it is one JSON call each)."""
    A = _app()
    L = A.ledger
    cc = _cc(c)
    cutoff = A.now() - dt.timedelta(days=int(cc.get("max_age_days", 120)))
    state = _load_state(c)
    pubs = [p for p in s.query(L.Publication).filter(L.Publication.platform == platform).all()
            if p.published_at is None or _aware(p.published_at) >= cutoff]
    pubs.sort(key=lambda p: _aware(p.published_at) or dt.datetime.min.replace(tzinfo=dt.timezone.utc), reverse=True)
    out = []
    for p in pubs:
        url = _first_url(p.url)
        if not url or (platform == "substack" and ".substack.com/" not in url):
            continue  # some Substack rows in the ledger point at the Medium copy
        snaps = (s.query(L.MetricSnapshot).filter_by(publication_id=p.id)
                 .order_by(L.MetricSnapshot.captured_at.desc()).limit(2).all())
        latest = snaps[0].comments if snaps else None
        before = snaps[1].comments if len(snaps) > 1 else None
        seen = state.get(str(p.id))
        if force:
            why = "asked for all"
        elif seen is None:
            why = "never read"
        elif latest is not None and latest > int(seen.get("count") or 0):
            why = f"comments {seen.get('count')} -> {latest}"
        elif latest is not None and before is not None and latest > before and _parse_time(seen.get("at")) and \
                _aware(snaps[0].captured_at) > _parse_time(seen.get("at")):
            why = f"comments {before} -> {latest} since the last metrics read"
        else:
            continue
        out.append({"id": p.id, "url": url, "latest": latest, "why": why})
    return out if platform == "substack" else out[: int(cc.get("max_posts_per_run", 15))]


# ---------- storing what was read ----------

def _upsert(s, pub_id, platform: str, rows: List[Dict[str, Any]]) -> Dict[str, int]:
    """Insert new comments; for known ones only refresh last_seen_at (and text if edited). Never touches a status
    the owner set; a `new` comment that the owner has answered on the platform becomes `replied`."""
    A = _app()
    L = A.ledger
    now = A.now()
    answered = {r.get("parent_external_id") for r in rows if r.get("author_is_me")}
    new = updated = 0
    for r in rows:
        eid = _ext_id(r)
        text = (r.get("text") or "").strip()
        row = s.query(L.Comment).filter_by(platform=platform, external_id=eid).first()
        if row:
            row.last_seen_at = now
            if r.get("author_name") and r["author_name"] != row.author_name:
                row.author_name = r["author_name"][:300]  # the page's name, if it now reads better
            if text and text != row.text:
                row.raw = {**(row.raw or {}), "edited_from": row.text}
                row.text = text
                updated += 1
            if row.status == "new" and eid in answered:
                row.status = "replied"
            continue
        status = "seen" if r.get("author_is_me") else ("replied" if eid in answered else "new")
        s.add(L.Comment(publication_id=pub_id, platform=platform, external_id=eid, url=r.get("url"),
                        parent_external_id=r.get("parent_external_id"), author_name=(r.get("author_name") or "")[:300] or None,
                        author_url=r.get("author_url"), author_is_me=bool(r.get("author_is_me")), text=text,
                        posted_at=_parse_time(r.get("posted_at")) or _parse_shown_time(r.get("time_text"), now),
                        first_seen_at=now, last_seen_at=now, status=status,
                        raw={k: v for k, v in r.items() if k not in ("text",)}))
        new += 1
    return {"new": new, "updated": updated}


# ---------- Substack: public JSON, no browser ----------

def _get_json(url: str, cc) -> Any:
    sc = cc.get("substack") or {}
    req = urllib.request.Request(url, headers={"user-agent": sc.get("user_agent") or "Mozilla/5.0 Farocast",
                                               "accept": "application/json"})
    with urllib.request.urlopen(req, timeout=float(sc.get("timeout_seconds", 10))) as r:
        return json.loads(r.read())


def _substack_comments(url: str, cc) -> Dict[str, Any]:
    sc = cc.get("substack") or {}
    u = urllib.parse.urlparse(url)
    m = re.match(r"/p/([^/?#]+)", u.path)
    if not u.hostname or not u.hostname.endswith(".substack.com") or not m:
        return {"skip": "not a substack.com post link"}
    base = f"https://{u.hostname}"
    post = _get_json(base + sc.get("post_path", "/api/v1/posts/{slug}").format(slug=m.group(1)), cc)
    pid = post.get("id")
    mine = {b.get("id") for b in post.get("publishedBylines") or []}
    out: List[Dict[str, Any]] = []
    if post.get("comment_count") == 0 and not sc.get("always_fetch"):
        return {"post_id": pid, "comments": out, "count": 0}
    data = _get_json(base + sc.get("comments_path", "/api/v1/post/{id}/comments?all_comments=true&sort=newest_first")
                     .format(id=pid), cc)

    def walk(items, parent):
        for c in items or []:
            if c.get("deleted") or c.get("body") is None:
                walk(c.get("children"), str(c.get("id")))
                continue
            handle = c.get("handle") or c.get("user_slug")
            out.append({"external_id": str(c["id"]), "url": f"{base}/p/{m.group(1)}/comment/{c['id']}",
                        "parent_external_id": parent, "author_name": c.get("name"),
                        "author_url": f"https://substack.com/@{handle}" if handle else None,
                        "author_is_me": c.get("user_id") in mine, "text": c.get("body") or "",
                        "posted_at": c.get("date"), "edited_at": c.get("edited_at"), "reactions": c.get("reaction_count")})
            walk(c.get("children"), str(c["id"]))

    walk(data.get("comments"), str(pid))
    return {"post_id": pid, "comments": out, "count": post.get("comment_count")}


# ---------- one pass ----------

def refresh_comments(actor: str = "studio", force: bool = False) -> Dict[str, Any]:
    """Read new comments on every enabled platform. Failures per post are counted, not raised."""
    if not _LOCK.acquire(blocking=False):
        raise HTTPException(409, "comments are already being read")
    A = _app()
    c = A.cfg()
    cc = _cc(c)
    L = A.ledger
    _STATE.update(running=True, started=A.now().isoformat(), ended=None, error=None, result=None)
    try:
        result: Dict[str, Any] = {}
        state = _load_state(c)
        from platform_api import reads
        from platform_api._http import NotConnected
        from studio_api.insights import BROWSER_COMMENTS, read_method
        for platform in cc.get("platforms") or []:
            how = "public" if platform == "substack" else read_method(c, platform, "comments")
            if how == "manual":
                result[platform] = {"checked": 0, "opened": 0, "comments": 0, "new": 0, "failed": 0, "path": "manual"}
                continue
            api_read = reads(platform, "comments") if how == "api" else None
            if how == "api" and not api_read and platform not in BROWSER_COMMENTS:
                continue  # no reader at all for this platform's comments (TikTok's API lists none)
            with A.db() as s:
                # Substack and the official APIs are cheap JSON calls, so every post in the window is checked.
                targets = _targets(s, platform, c, force=force or platform == "substack" or bool(api_read))
            res: Dict[str, Any] = {"checked": len(targets), "opened": 0, "comments": 0, "new": 0, "failed": 0,
                                   "path": "api" if api_read else how if how != "api" else "browser"}
            got: Dict[str, Any] = {}
            if not targets:
                result[platform] = res
                continue
            if platform == "substack":
                for t in targets:
                    try:
                        got[t["url"]] = _substack_comments(t["url"], cc)
                    except Exception as exc:  # one post failing never stops the rest
                        got[t["url"]] = {"error": str(exc)[:200]}
            elif api_read:
                try:
                    got = api_read([t["url"] for t in targets], (c.get("platforms") or {}).get(platform) or {})
                except Exception as exc:  # one platform failing never stops the rest; the browser tries where it can
                    if platform not in BROWSER_COMMENTS:
                        if isinstance(exc, NotConnected):
                            res.update(checked=0, connected=False, note=str(exc)[:300])
                        else:
                            res.update(failed=len(targets), error=str(exc)[:200])
                        result[platform] = res
                        continue
                    res.update(path="browser", api_error=str(exc)[:300])
                    api_read = None
            if platform != "substack" and not api_read:
                try:
                    r = worker(f"{platform}.comments", {"urls": [t["url"] for t in targets]}, c,
                               timeout=90 + 60 * len(targets))
                    if not r.get("ok", True):
                        raise RuntimeError(r.get("error", "worker task failed")[:200])
                    got = ((r.get("result") or r).get("comments")) or {}
                except Exception as exc:  # worker down, busy or task missing: report it for this platform
                    res.update(failed=len(targets), error=str(exc)[:200])
                    result[platform] = res
                    continue
            with A.db() as s:
                for t in targets:
                    g = got.get(t["url"]) or {"error": "no answer for this post"}
                    if g.get("skip"):
                        continue
                    if g.get("error"):
                        res["failed"] += 1
                        res.setdefault("errors", []).append(f'{t["url"]}: {g["error"]}'[:240])
                        continue
                    rows = g.get("comments") or []
                    if g.get("loaded") is False and (t["latest"] or 0) > 0:
                        # The metrics say there are comments but no list appeared: a slow page, try next time.
                        res["failed"] += 1
                        res.setdefault("errors", []).append(f'{t["url"]}: the comment list did not load')
                        continue
                    if platform != "substack" and not api_read:
                        res["opened"] += 1
                    up = _upsert(s, t["id"], platform, rows)
                    res["comments"] += len(rows)
                    res["new"] += up["new"]
                    state[str(t["id"])] = {"at": A.now().isoformat(),
                                           "count": max(int(t["latest"] or 0), len(rows), int(g.get("count") or 0))}
                if platform == "substack":
                    res["opened"] = 0
                s.add(L.AuditEvent(actor=actor, action="comments_read", entity_type="platform", entity_id=platform,
                                   after={k: v for k, v in res.items() if k != "errors"}))
                s.commit()
            _save_state(c, state)
            result[platform] = res
        _STATE["result"] = result
        return result
    except Exception as exc:
        _STATE["error"] = str(exc)[:300]
        raise
    finally:
        _STATE.update(running=False, ended=A.now().isoformat())
        _LOCK.release()


def _safe(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except Exception as exc:  # recorded in _STATE
        print("comments:", exc, flush=True)


@router.post("/api/comments/refresh")
def comments_refresh(all: bool = False):
    if _STATE["running"]:
        return {"started": False, "state": _STATE}
    _STATE.update(running=True, started=_app().now().isoformat(), ended=None)  # so a status read right after sees it
    threading.Thread(target=lambda: _safe(refresh_comments, "studio", force=all), name="comments", daemon=True).start()
    return {"started": True}


@router.get("/api/comments/status")
def comments_status():
    A = _app()
    with A.db() as s:
        n = s.query(A.ledger.Comment).filter_by(status="new", author_is_me=False).count()
    return {**_STATE, "new": n, "enabled": bool(_cc(A.cfg()).get("enabled"))}


# ---------- the inbox ----------

def _file_body(rel: str, cap: int = 6000) -> str:
    """The post text from its file in the workspace: front matter and the labelled lines at the top left out."""
    A = _app()
    from studio_api import library
    try:
        f = (A.workspace_root() / rel).resolve()
        if A.workspace_root().resolve() not in f.parents or not f.is_file():
            return ""
        raw = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    _h, body, front = library._head(raw)
    if not front:
        drop = {i for i, *_ in library.header_lines(raw)}
        body = "\n".join(l for i, l in enumerate(raw.splitlines()) if i not in drop)
    lines = [l for l in body.strip().splitlines()
             if not library._META_LINE.match(l.strip()) and not _LABEL_URL.match(l.strip())]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:cap]


# "**Single Tweet:** https://x.com/..." at the top of older files: a record of where it went, not part of the post
_LABEL_URL = re.compile(r"^\*\*[^*]{1,40}:?\*\*:?\s*https?://\S+$")


def _post_view(pub, item, topic) -> Dict[str, Any]:
    """The post a comment sits under, with its full text so Studio can show it like the platform does."""
    A = _app()
    from studio_api.insights import _title
    extra = (item.extra or {}) if item else {}
    text = extra.get("text") or (_file_body(item.source_path) if item and item.source_path else "")
    return {"id": str(pub.id), "url": _first_url(pub.url) or pub.url, "platform": pub.platform,
            "title": _title(item, topic, pub.url), "text": text,
            "published_at": A.iso(pub.published_at), "path": item.source_path if item else None,
            "topic": topic.slug if topic else None, "topic_title": topic.title if topic else None}


def _view(cm, pub=None, item=None, topic=None, replies=None) -> Dict[str, Any]:
    A = _app()
    return {"id": str(cm.id), "platform": cm.platform, "external_id": cm.external_id, "url": cm.url,
            "parent_external_id": cm.parent_external_id, "author_name": cm.author_name, "author_url": cm.author_url,
            "author_is_me": cm.author_is_me, "text": cm.text, "posted_at": A.iso(cm.posted_at),
            "time_text": (cm.raw or {}).get("time_text"), "first_seen_at": A.iso(cm.first_seen_at),
            "last_seen_at": A.iso(cm.last_seen_at), "status": cm.status, "reply_draft": cm.reply_draft,
            "reply_url": cm.reply_url, "replied_at": A.iso(cm.replied_at),
            "post": None if pub is None else _post_view(pub, item, topic),
            "replies": replies or []}


@router.get("/api/comments")
def comments_list(status: Optional[str] = None, platform: Optional[str] = None, limit: int = 300):
    A = _app()
    L = A.ledger
    with A.db() as s:
        q = s.query(L.Comment).filter(L.Comment.author_is_me.is_(False))
        if status:
            q = q.filter(L.Comment.status.in_(status.split(",")))
        if platform:
            q = q.filter(L.Comment.platform.in_(platform.split(",")))
        rows = q.all()
        rows.sort(key=lambda r: _aware(r.posted_at) or _aware(r.first_seen_at), reverse=True)
        rows = rows[:limit]
        pub_ids = {r.publication_id for r in rows}
        mine: Dict[Any, List] = {}
        for m in s.query(L.Comment).filter(L.Comment.author_is_me.is_(True), L.Comment.publication_id.in_(pub_ids)).all():
            mine.setdefault(m.publication_id, []).append(m)
        cache: Dict[Any, Any] = {}
        out = []
        for r in rows:
            if r.publication_id not in cache:
                pub = s.get(L.Publication, r.publication_id)
                item = s.get(L.ContentItem, pub.content_item_id) if pub and pub.content_item_id else None
                topic = s.get(L.Topic, item.topic_id) if item else None
                cache[r.publication_id] = (pub, item, topic)
            pub, item, topic = cache[r.publication_id]
            replies = [{"id": str(m.id), "text": m.text, "url": m.url, "posted_at": A.iso(m.posted_at),
                        "direct": m.parent_external_id == r.external_id}
                       for m in mine.get(r.publication_id, []) if m.parent_external_id == r.external_id]
            v = _view(r, pub, item, topic, replies)
            v["owner_replies_on_post"] = len(mine.get(r.publication_id, []))
            out.append(v)
        # the latest numbers read for each post, shown on the post card
        nums: Dict[str, Dict[str, Any]] = {}
        for pid in pub_ids:
            m = s.query(L.MetricSnapshot).filter_by(publication_id=pid).order_by(L.MetricSnapshot.captured_at.desc()).first()
            if m:
                nums[str(pid)] = {"impressions": m.impressions, "reactions": m.reactions, "comments": m.comments,
                                  "reposts": m.reposts, "read_at": A.iso(m.captured_at)}
        for v in out:
            if v["post"]:
                v["post"]["numbers"] = nums.get(v["post"]["id"])
    return out


class CommentPatch(BaseModel):
    status: Optional[str] = None
    reply_draft: Optional[str] = None


def _get(s, comment_id: str):
    A = _app()
    try:
        cm = s.get(A.ledger.Comment, uuid.UUID(comment_id))
    except ValueError:
        cm = None
    if not cm:
        raise HTTPException(404, "comment not found")
    return cm


@router.patch("/api/comments/{comment_id}")
def comment_patch(comment_id: str, body: CommentPatch):
    A = _app()
    with A.db() as s:
        cm = _get(s, comment_id)
        if body.status is not None:
            if body.status not in STATUSES:
                raise HTTPException(400, f"status must be one of {', '.join(STATUSES)}")
            if body.status != cm.status:
                s.add(A.ledger.AuditEvent(actor="studio", action="comment_status", entity_type="comment",
                                          entity_id=comment_id, before={"status": cm.status}, after={"status": body.status}))
                cm.status = body.status
        if body.reply_draft is not None:
            cm.reply_draft = body.reply_draft
        s.commit()
        return _view(cm)


REPLY_SYSTEM = """You draft a reply to a comment under the owner's own post, in the owner's voice. The owner will
read and edit it before anything is sent. Rules from the owner:

{rules}

For this reply: answer the comment itself, in one to three short plain sentences (under {limit} characters). Thank
the person only if it is natural, once. Follow the owner's rules above for style. Do not invent facts that are not in the post or the comment. If the comment is spam or hostile, say so in
"note" and keep the reply empty. Answer with JSON only: {{"text": "<the reply>", "note": "<optional note to the owner>"}}"""


def _post_text(s, cm) -> str:
    A = _app()
    L = A.ledger
    pub = s.get(L.Publication, cm.publication_id)
    item = s.get(L.ContentItem, pub.content_item_id) if pub and pub.content_item_id else None
    if not item:
        return ""
    if (item.extra or {}).get("text"):
        return item.extra["text"]
    if item.source_path:
        try:
            root = A.workspace_root().resolve()
            f = (root / item.source_path).resolve()
            if root in f.parents and f.exists():
                from studio_api.writing import front_matter
                return front_matter(f.read_text(encoding="utf-8"))[1]
        except HTTPException:
            return ""
    return item.title or ""


@router.post("/api/comments/{comment_id}/draft")
def comment_draft(comment_id: str):
    """The local model writes a short reply in the owner's voice. It is stored as the draft; nothing is posted."""
    A = _app()
    c = A.cfg()
    cc = _cc(c)
    with A.db() as s:
        cm = _get(s, comment_id)
        post = _post_text(s, cm)[: int(cc.get("draft_post_chars", 6000))]
        thread = [f"{x.author_name or 'someone'}{' (owner)' if x.author_is_me else ''}: {x.text}"
                  for x in s.query(A.ledger.Comment).filter_by(publication_id=cm.publication_id).all()
                  if x.id != cm.id and (x.parent_external_id == cm.external_id or x.external_id == cm.parent_external_id)]
        platform, author, text = cm.platform, cm.author_name, cm.text
    try:
        folder = rulefiles.rules_dir(A.workspace_root(), c.get("workspace_settings"))
        rules = rulefiles.rules_for(folder, platform, "reply") or rulefiles.rules_for(folder, platform, "derive")
    except HTTPException:
        rules = ""
    limit = int(((cc.get(platform) or {}).get("reply_char_limit")) or (c.get("platforms") or {}).get(platform, {}).get("char_limit") or 1000)
    user = (f"Platform: {platform}\n\nThe post:\n{post or '(text not available)'}\n\n"
            + (f"Around this comment:\n" + "\n".join(thread[:10]) + "\n\n" if thread else "")
            + f"Comment by {author or 'someone'}:\n{text}")
    try:
        r = chat_json("reply", REPLY_SYSTEM.format(rules=rules or "(none set)", limit=limit), user, c,
                      max_tokens=int(cc.get("draft_max_tokens", 1500)))
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)[:300])
    draft = (r.get("text") or "").strip()
    findings = []
    if draft:
        try:
            findings = [f.__dict__ for f in lint_text(draft, platform, lint_config(A.workspace_root()), general=True)]
        except Exception:  # the checker is advice here, never a blocker
            findings = []
    with A.db() as s:
        cm = _get(s, comment_id)
        cm.reply_draft = draft
        s.add(A.ledger.AuditEvent(actor="studio", action="comment_draft", entity_type="comment", entity_id=comment_id,
                                  after={"model": r.get("_model"), "chars": len(draft)}))
        s.commit()
    return {"text": draft, "note": r.get("note"), "model": r.get("_model"), "findings": findings, "limit": limit}


class ReplyRequest(BaseModel):
    text: str
    approved: bool = False


@router.post("/api/comments/{comment_id}/reply")
def comment_reply(comment_id: str, body: ReplyRequest):
    """Type the reply under the comment in the browser. approved=false is a rehearsal: typed, read back, cleared.
    approved=true (the owner's click on Post reply) sends it once."""
    A = _app()
    c = A.cfg()
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "the reply is empty")
    with A.db() as s:
        cm = _get(s, comment_id)
        if cm.platform not in ("x", "linkedin"):
            raise HTTPException(400, f"replying on {cm.platform} is not automated; open the comment and reply there")
        pub = s.get(A.ledger.Publication, cm.publication_id)
        args = {"comment_url": cm.url, "post_url": _first_url(pub.url) if pub else None, "comment_id": cm.external_id,
                "author_name": cm.author_name, "comment_text": cm.text, "text": text, "approved": bool(body.approved)}
        platform = cm.platform
    try:
        r = worker(f"{platform}.reply", args, c, timeout=300)
    except Exception as exc:
        raise HTTPException(503, f"The browser worker is not answering: {exc}")
    if not r.get("ok"):
        with A.db() as s:
            s.add(A.ledger.AuditEvent(actor="studio", action="comment_reply_failed", entity_type="comment",
                                      entity_id=comment_id, note=str(r.get("error"))[:500],
                                      after={"approved": body.approved}))
            s.commit()
        raise HTTPException(502, str(r.get("error") or "reply failed")[:400])
    res = r.get("result") or {}
    with A.db() as s:
        cm = _get(s, comment_id)
        cm.reply_draft = text
        sent = body.approved and (res.get("posted") or res.get("already_live"))
        if sent:
            cm.status, cm.replied_at = "replied", A.now()
            cm.reply_url = res.get("url")
        s.add(A.ledger.AuditEvent(actor="studio", action="comment_replied" if sent else "comment_reply_rehearsed",
                                  entity_type="comment", entity_id=comment_id,
                                  after={k: v for k, v in res.items() if k in ("mode", "posted", "already_live", "url", "verified", "cleared", "would")}))
        s.commit()
    return {**res, "log": [x.get("text") for x in (r.get("log") or [])][-20:]}
