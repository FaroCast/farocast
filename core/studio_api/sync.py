"""Platform sync: reads what is live on each platform, matches it to the post files in the content folder, and fills in
the missing links (after a backup), so the Library and the ledger show what really went out.

Articles (Medium, Substack, the LinkedIn newsletter) are matched by title; feed posts (LinkedIn, X) by their opening
text. A Substack or newsletter copy of an article first published elsewhere, with no file of its own, is written into the article's
file as `substack_url` or `newsletter_url`.
"""
from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
import pathlib
import re
import shutil
import threading
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agent.runtime import worker

router = APIRouter()
_LOCK = threading.Lock()
_STATE: Dict[str, Any] = {"running": False, "started": None, "ended": None, "lists": {}, "error": None}
ARTICLE = ("medium", "substack", "linkedin_newsletter")
WORKER_TASK = {"medium": "medium.list", "linkedin_newsletter": "linkedin_newsletter.list", "linkedin": "linkedin.list", "x": "x.list"}
# Where a live copy goes when the project has no file of that platform: into the main article's file, under this key.
MIRROR_KEY = {"substack": "substack_url", "linkedin_newsletter": "newsletter_url", "medium": "medium_url"}


def _app():
    from studio_api import app as A  # noqa: WPS433
    return A


def _dir(c) -> pathlib.Path:
    p = pathlib.Path(c["storage"]["backups_dir"]).expanduser().parent / "sync"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _canon(u: str) -> str:
    """One form per post link: no scheme, www, query, fragment or trailing slash; LinkedIn posts by activity id,
    X posts by status id (any handle or host), YouTube videos by video id."""
    u = str(u or "").strip()
    m = re.search(r"activity[:-](\d{15,})", u)
    if m:
        return f"li:{m.group(1)}"
    m = re.search(r"(?:x|twitter)\.com/[^/]+/status/(\d+)", u)
    if m:
        return f"x:{m.group(1)}"
    m = re.search(r"(?:youtube\.com/(?:watch\?(?:[^#\s]*&)?v=|shorts/|live/|embed/)|youtu\.be/)([\w-]{6,})", u, re.I)
    if m:  # the video's id stands in the query, which is cut off below; ids are case sensitive
        return f"yt:{m.group(1)}"
    u = re.sub(r"^https?://", "", u.lower())
    u = re.sub(r"^www\.", "", u)
    return re.split(r"[?#]", u)[0].rstrip("/")


def _norm(s: str) -> str:
    s = re.sub(r"https?://\S+", " ", s or "")
    s = re.sub(r"[^\w\s]", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def _body(text: str) -> str:
    """The post's own words: no front matter, headings, metadata lines, comments or markup."""
    text = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    lines = []
    for ln in text.splitlines():
        t = ln.strip()
        if not t or t.startswith("#") or re.match(r"^\*\*[^*]{1,40}:\*\*", t) or t in ("---", "***"):
            continue
        t = re.sub(r"^(tweet|post)\s*\d+\s*[:.)]\s*|^\d+\s*/\s*\d*\s*", "", t, flags=re.I)
        t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
        t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
        lines.append(t)
    return " ".join(lines)


def _title_score(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ta, tb = set(a.split()), set(b.split())
    jac = len(ta & tb) / max(1, len(ta | tb))
    return max(difflib.SequenceMatcher(None, a, b).ratio(), jac, 0.9 if (a in b or b in a) and min(len(a), len(b)) > 20 else 0)


def _text_score(live: str, body: str) -> float:
    lv, bd = _norm(live), _norm(body)
    if len(lv) < 15 or len(bd) < 15:
        return 0.0
    for n in (80, 50):  # the file's opening words inside the live post, or the other way round
        if len(bd) >= n and bd[:n] in lv:
            return 0.97
        if len(lv) >= n and lv[:n] in bd:
            return 0.95
    return difflib.SequenceMatcher(None, lv[:200], bd[:200]).ratio()


# ---------- reading the platforms ----------

def substack_list(c) -> List[Dict[str, Any]]:
    acc = (c.get("workspace_settings") or {}).get("accounts", {}).get("substack") or {}
    pub = acc.get("main") or (acc.get("publications") or [None])[0]
    if not pub:
        return []
    size = int((c.get("sync") or {}).get("substack_page_size", 25))
    rows, cur = [], None
    for _ in range(40):
        q = {"sort": "new", "limit": str(size)}
        if cur:
            q["cursor"] = cur
        req = urllib.request.Request(f"https://{pub}.substack.com/api/v1/archive?" + urllib.parse.urlencode(q),
                                     headers={"User-Agent": "Mozilla/5.0 (Farocast sync)"})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read())
        posts = d.get("posts", []) if isinstance(d, dict) else d
        rows += [{"url": p.get("canonical_url") or f'https://{pub}.substack.com/p/{p["slug"]}', "title": p.get("title") or "",
                  "time": p.get("post_date"), "audience": p.get("audience")} for p in posts]
        cur = d.get("nextCursor") if isinstance(d, dict) else None
        if not cur or not posts:
            break
    return rows


def read_lists(c, platforms: List[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for p in platforms:
        try:
            if p == "substack":
                items = substack_list(c)
            else:
                r = worker(WORKER_TASK[p], {}, c, timeout=900)
                if r.get("error") or r.get("ok") is False:
                    raise RuntimeError(str(r.get("error") or r)[:300])
                items = ((r.get("result") or r).get("items")) or []
            out[p] = {"items": items, "error": None}
        except Exception as exc:  # one platform failing never stops the others
            out[p] = {"items": [], "error": str(exc)[:300]}
    return out


# ---------- matching ----------

def _posts(c) -> List[Dict[str, Any]]:
    from studio_api import library as Lb  # noqa: WPS433
    root = _app().workspace_root(c)
    posts = []
    for d, _par in Lb.project_dirs(c):
        p = Lb.scan_topic(d, c, full=True)
        for post in p["posts"]:
            f = root / post["path"]
            post["project"] = p["slug"]
            post["body"] = _body(f.read_text(encoding="utf-8", errors="replace"))
            posts.append(post)
    return posts


def match(c, lists: Dict[str, Any]) -> Dict[str, Any]:
    s = c.get("sync") or {}
    lo = float(s.get("min_score", 0.55))
    sure = float(s.get("auto_score", 0.85))
    url_keys = (c.get("layout") or {}).get("url_keys") or {}
    posts = _posts(c)
    known = {_canon(u) for u in {p["url"] for p in posts if p["url"]} | {u for p in posts for u in p["links"].values()} if u}
    is_known = lambda u: _canon(u) in known  # noqa: E731
    proposals, unmatched, already = [], {}, {}
    for plat, got in lists.items():
        items = got.get("items") or []
        already[plat] = sum(1 for i in items if is_known(i["url"]))
        unmatched[plat] = []
        best_for_file: Dict[str, Dict[str, Any]] = {}
        for it in items:
            if is_known(it["url"]):
                continue
            cands = []
            if plat in ARTICLE:
                for p in posts:
                    if p["platform"] == plat:
                        cands.append((_title_score(it.get("title", ""), p["title"]), p, (url_keys.get(plat) or ["url"])[0], False))
                    elif p["platform"] in ARTICLE and not p["links"].get(MIRROR_KEY[plat]):
                        cands.append((_title_score(it.get("title", ""), p["title"]) - 0.02, p, MIRROR_KEY[plat], True))
            else:
                for p in posts:
                    if p["platform"] == plat:
                        cands.append((_text_score(it.get("text", ""), p["body"]), p, (url_keys.get(plat) or ["url"])[0], False))
            cands = [x for x in cands if x[0] >= lo]
            if not cands:
                unmatched[plat].append({k: it.get(k) for k in ("url", "title", "time")} | {"text": (it.get("text") or "")[:160]})
                continue
            score, p, key, mirror = max(cands, key=lambda x: x[0])
            # A project with its own file for this platform gets the link there, not as a copy in the article.
            if mirror:
                own = [q for q in posts if q["project"] == p["project"] and q["platform"] == plat]
                if own:
                    q = next((q for q in own if not q["url"]), None)
                    if q is None:
                        continue  # that file already has its link
                    p, key, mirror = q, (url_keys.get(plat) or ["url"])[0], False
            if not mirror and p["url"]:
                continue  # the file already points at another live post; leave it to the owner
            fid = f'{p["path"]}#{key}'
            prev = best_for_file.get(fid)
            # For X threads the first tweet is the thread's link: on a tie keep the earliest.
            if prev and (prev["score"] > score or (prev["score"] == score and (prev.get("time") or "") <= (it.get("time") or ""))):
                continue
            best_for_file[fid] = {"id": hashlib.sha1(f'{fid}|{it["url"]}'.encode()).hexdigest()[:12], "platform": plat,
                                  "url": it["url"], "live_title": it.get("title") or (it.get("text") or "")[:140],
                                  "time": it.get("time"), "project": p["project"], "path": p["path"], "file_title": p["title"],
                                  "key": key, "mirror": mirror, "score": round(score, 3), "sure": score >= sure}
        proposals += list(best_for_file.values())
    proposals.sort(key=lambda x: (-x["score"], x["project"]))
    return {"proposals": proposals, "unmatched": unmatched, "already": already,
            "counts": {p: len(g.get("items") or []) for p, g in lists.items()},
            "errors": {p: g.get("error") for p, g in lists.items() if g.get("error")}}


def run(platforms: Optional[List[str]] = None, extra: Optional[Dict[str, List[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """`extra` holds lists read another way (by hand, or from a data export); they replace that platform's reading."""
    if not _LOCK.acquire(blocking=False):
        raise HTTPException(409, "a sync is already running")
    A = _app()
    c = A.cfg()
    platforms = platforms or ["substack", "medium", "linkedin_newsletter", "linkedin", "x"]
    _STATE.update(running=True, started=A.now().isoformat(), ended=None, error=None)
    try:
        extra = extra or {}
        lists = read_lists(c, [p for p in platforms if p not in extra])
        lists.update({p: {"items": items, "error": None, "source": "supplied"} for p, items in extra.items()})
        d = _dir(c)
        stamp = A.now().strftime("%Y%m%d-%H%M%S")
        (d / f"lists-{stamp}.json").write_text(json.dumps(lists, indent=1))
        res = match(c, lists)
        res["dates_filled"] = fill_dates(lists)
        res.update(at=A.now().isoformat(), lists_file=f"lists-{stamp}.json")
        (d / "latest.json").write_text(json.dumps(res, indent=1))
        _STATE["lists"] = res["counts"]
        with A.db() as s:
            s.add(A.ledger.AuditEvent(actor="studio:sync", action="platform_sync", entity_type="workspace", entity_id="sync",
                                      after={"counts": res["counts"], "proposals": len(res["proposals"]), "errors": res["errors"]}))
            s.commit()
        return res
    except Exception as exc:
        _STATE["error"] = str(exc)[:300]
        raise
    finally:
        _STATE.update(running=False, ended=A.now().isoformat())
        _LOCK.release()


# ---------- dates ----------

def _id_time(url: str) -> Optional[dt.datetime]:
    """X status ids and LinkedIn activity ids carry their creation time in their top bits."""
    m = re.search(r"/status/(\d{15,})", url)
    if m:
        return dt.datetime.fromtimestamp(((int(m.group(1)) >> 22) + 1288834974657) / 1000, dt.timezone.utc)
    m = re.search(r"activity[:-](\d{15,})", url)
    if m:
        return dt.datetime.fromtimestamp((int(m.group(1)) >> 22) / 1000, dt.timezone.utc)
    return None


def fill_dates(lists: Dict[str, Any]) -> int:
    """Give publications without a date the date the platform shows (or the one their id carries)."""
    A = _app()
    when: Dict[str, dt.datetime] = {}
    for got in lists.values():
        for it in got.get("items") or []:
            t = it.get("time")
            if t:
                try:
                    when[it["url"]] = dt.datetime.fromisoformat(str(t).replace("Z", "+00:00"))
                except ValueError:
                    pass
    n = 0
    with A.db() as s:
        for p in s.query(A.ledger.Publication).filter(A.ledger.Publication.published_at.is_(None)).all():
            t = when.get(p.url) or _id_time(p.url)
            if t:
                p.published_at = t
                n += 1
        s.commit()
    return n


# ---------- writing the links into the files ----------

LABEL = {"medium_url": "Medium URL", "substack_url": "Substack URL", "newsletter_url": "Newsletter URL",
         "linkedin_url": "LinkedIn URL", "thread_url": "Thread URL"}


def write_link(f: pathlib.Path, key: str, url: str, live_status: List[str]) -> str:
    text = f.read_text(encoding="utf-8")
    if text.startswith("---\n") and "\n---" in text[4:]:
        end = text.index("\n---", 4)
        head, rest = text[4:end], text[end:]
        if re.search(rf"^{re.escape(key)}:\s*\S", head, re.M):
            return "already set"
        if re.search(rf"^{re.escape(key)}:", head, re.M):
            head = re.sub(rf"^{re.escape(key)}:.*$", f'{key}: "{url}"', head, count=1, flags=re.M)
        else:
            head = head.rstrip("\n") + f'\n{key}: "{url}"'
        if key not in ("substack_url", "newsletter_url"):  # a mirror link says nothing about this file's own status
            m = re.search(r"^status:\s*\"?([^\"\n]*)", head, re.M)
            if m and not any(m.group(1).strip().lower().startswith(s) for s in live_status):
                head = re.sub(r"^status:.*$", "status: published", head, count=1, flags=re.M)
        new = "---\n" + head + rest
    else:
        # No front matter: add a line in the same style as the file's own detail lines, right after them.
        from studio_api import library as Lb  # noqa: WPS433
        heads = Lb.header_lines(text)
        label = LABEL.get(key, key)
        if any(Lb._key(lab) == Lb._key(label) or Lb._key(lab) == key for _i, lab, _v, _s in heads):
            return "already set"
        lines = text.splitlines(keepends=True)
        if heads:
            idx, _lab, _val, style = heads[-1]
            line = {"bold_in": f"**{label}:** {url}", "bold_out": f"**{label}**: {url}"}.get(style, f"{label}: {url}")
            trail = "  " if lines[idx].rstrip("\n").endswith("  ") else ""
            lines.insert(idx + 1, line + trail + "\n")
            new = "".join(lines)
        else:
            new = f'---\n{key}: "{url}"\n---\n' + text
    tmp = f.with_suffix(f.suffix + ".tmp")
    tmp.write_text(new, encoding="utf-8")
    tmp.replace(f)
    return "written"


class Apply(BaseModel):
    ids: List[str] = []
    sure: bool = False


@router.post("/api/sync/run")
def sync_run(platforms: Optional[str] = None):
    if _STATE["running"]:
        return {"started": False, "state": _STATE}
    plats = [p for p in (platforms or "").split(",") if p] or None
    threading.Thread(target=lambda: _safe(run, plats), name="sync", daemon=True).start()
    return {"started": True}


def _safe(fn, *a):
    try:
        fn(*a)
    except Exception as exc:  # kept in _STATE
        print("sync:", exc, flush=True)


@router.get("/api/sync/status")
def sync_status():
    return _STATE


@router.get("/api/sync/latest")
def sync_latest():
    f = _dir(_app().cfg()) / "latest.json"
    return json.loads(f.read_text()) if f.exists() else None


@router.post("/api/sync/apply")
def sync_apply(body: Apply):
    A = _app()
    c = A.cfg()
    f = _dir(c) / "latest.json"
    if not f.exists():
        raise HTTPException(400, "run a sync first")
    res = json.loads(f.read_text())
    chosen = [p for p in res["proposals"] if (body.sure and p["sure"]) or p["id"] in body.ids]
    if not chosen:
        raise HTTPException(400, "nothing chosen")
    root = A.workspace_root(c)
    bdir = pathlib.Path(c["storage"]["backups_dir"]).expanduser() / f'sync-{A.now().strftime("%Y%m%d-%H%M%S")}'
    live_status = (c.get("layout") or {}).get("live_status") or []
    done = []
    with A.db() as s:
        for p in chosen:
            path = (root / p["path"]).resolve()
            if root.resolve() not in path.parents or not path.is_file():
                done.append({"id": p["id"], "result": "file not found"})
                continue
            (bdir / p["path"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, bdir / p["path"])
            r = write_link(path, p["key"], p["url"], live_status)
            done.append({"id": p["id"], "path": p["path"], "key": p["key"], "url": p["url"], "result": r})
            s.add(A.ledger.AuditEvent(actor="studio:sync", action="link_filled", entity_type="file", entity_id=p["path"],
                                      after={"key": p["key"], "url": p["url"], "score": p["score"], "result": r}))
        s.commit()
    res["proposals"] = [p for p in res["proposals"] if p["id"] not in {d["id"] for d in done}]
    res.setdefault("applied", []).extend(done)
    f.write_text(json.dumps(res, indent=1))
    from studio_api import library as Lb  # noqa: WPS433
    audit = Lb.run_audit("studio:sync")
    lists_file = _dir(c) / res.get("lists_file", "")
    if res.get("lists_file") and lists_file.exists():
        fill_dates(json.loads(lists_file.read_text()))
    return {"applied": done, "backup": str(bdir), "audit": {k: audit.get(k) for k in ("changes", "by_stage") if k in audit}}
