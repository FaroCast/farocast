"""Metrics agent and Insights: reads each live post's numbers, through the official API where Farocast has a reader
(Bluesky, Mastodon, YouTube, Vimeo, Facebook, Instagram, TikTok) and otherwise through the browser worker (the pages
you see when logged in), keeps them as a time series, and asks the local model what the numbers suggest. Per platform
`metrics.read_method` (api, browser or manual) decides, and the path that read each number is kept on the snapshot.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import pathlib
import threading
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException

from agent.runtime import chat_json, worker

router = APIRouter()
_LOCK = threading.Lock()
_STATE: Dict[str, Any] = {"running": False, "started": None, "ended": None, "result": None, "error": None}
FIELDS = ("impressions", "views", "reactions", "comments", "reposts", "shares", "saves", "clicks", "followers_gained")


def _app():
    from studio_api import app as A  # noqa: WPS433
    return A


# The browser worker's own readers (core/worker/worker.mjs): the fallback when an API is not connected or refuses.
BROWSER_METRICS = ("x", "linkedin", "substack", "medium", "linkedin_newsletter")
BROWSER_COMMENTS = ("x", "linkedin")


def read_method(c, platform: str, what: str = "metrics") -> str:
    """api, browser or manual, from `metrics.read_method`; unset, the API where Farocast has a reader, else the browser."""
    from platform_api import reads
    m = ((c.get("metrics") or {}).get("read_method") or {}).get(platform)
    if m in ("api", "browser", "manual"):
        return m
    return "api" if reads(platform, what) else "browser"


def refresh(actor: str = "studio") -> Dict[str, Any]:
    """One pass of the metrics agent. Returns counts and the path taken per platform; failures per post are kept,
    not raised. An API that is not connected falls back to the browser where the worker has a reader for that
    platform; without one the platform is reported as not connected and nothing is counted as failed."""
    if not _LOCK.acquire(blocking=False):
        raise HTTPException(409, "metrics are already being read")
    A = _app()
    c = A.cfg()
    m = c.get("metrics") or {}
    _STATE.update(running=True, started=A.now().isoformat(), ended=None, error=None)
    try:
        cutoff = A.now() - dt.timedelta(days=int(m.get("max_age_days", 120)))
        L = A.ledger
        with A.db() as s:
            pubs = s.query(L.Publication).filter(L.Publication.platform.in_(m.get("platforms") or [])).all()
            pubs = [p for p in pubs if p.published_at is None or
                    (p.published_at if p.published_at.tzinfo else p.published_at.replace(tzinfo=dt.timezone.utc)) >= cutoff]
            pubs.sort(key=lambda p: p.published_at or dt.datetime.min, reverse=True)
            # The browser opens one page per post, so its share stays capped; an API call is cheap and has its own cap.
            api_pubs = [p for p in pubs if read_method(c, p.platform) == "api"][: int(m.get("api_max_posts", 200))]
            pubs = [p for p in pubs if read_method(c, p.platform) == "browser"][: int(m.get("max_posts_per_run", 40))] + api_pubs
            targets: Dict[str, Dict[str, Any]] = {}
            for p in pubs:
                targets.setdefault(p.platform, {})[p.url] = p.id
        result: Dict[str, Any] = {}
        from platform_api import reads
        from platform_api._http import NotConnected
        for platform, by_url in targets.items():
            path = read_method(c, platform)
            api_read = reads(platform, "metrics") if path == "api" else None
            note = None
            got = None
            if api_read:
                try:
                    got = api_read(list(by_url), (c.get("platforms") or {}).get(platform) or {})
                except NotConnected as exc:
                    note = str(exc)[:300]
                    if platform not in BROWSER_METRICS:
                        result[platform] = {"read": 0, "failed": 0, "path": "api", "connected": False, "note": note}
                        continue
                except Exception as exc:  # the API refused as a whole: the browser tries where it can
                    note = str(exc)[:300]
                    if platform not in BROWSER_METRICS:
                        result[platform] = {"read": 0, "failed": len(by_url), "path": "api", "error": note}
                        continue
            if got is None:
                path = "browser"
                try:
                    r = worker(f"{platform}.metrics", {"urls": list(by_url)}, c, timeout=60 + 30 * len(by_url))
                    got = ((r.get("result") or r).get("metrics")) or {}
                except Exception as exc:  # worker down or task missing: report it for this platform
                    result[platform] = {"read": 0, "failed": len(by_url), "path": path, "error": str(exc)[:200],
                                        **({"api_error": note} if note else {})}
                    continue
            ok = failed = 0
            with A.db() as s:
                for url, vals in got.items():
                    if url not in by_url or not isinstance(vals, dict) or vals.get("error") or \
                            not any(vals.get(f) is not None for f in FIELDS):
                        failed += 1
                        continue
                    s.add(L.MetricSnapshot(publication_id=by_url[url], source=path, raw={**vals, "path": path},
                                           **{f: vals.get(f) for f in FIELDS if vals.get(f) is not None}))
                    ok += 1
                res = {"read": ok, "failed": failed, "path": path, **({"api_error": note} if note else {})}
                s.add(L.AuditEvent(actor=actor, action="metrics_read", entity_type="platform", entity_id=platform, after=res))
                s.commit()
            result[platform] = res
        _STATE["result"] = result
        return result
    except Exception as exc:
        _STATE["error"] = str(exc)[:300]
        raise
    finally:
        _STATE.update(running=False, ended=A.now().isoformat())
        _LOCK.release()


@router.post("/api/metrics/refresh")
def metrics_refresh():
    if _STATE["running"]:
        return {"started": False, "state": _STATE}
    threading.Thread(target=lambda: _safe(refresh), name="metrics", daemon=True).start()
    return {"started": True}


def _safe(fn, *a):
    try:
        fn(*a)
    except Exception as exc:  # recorded in _STATE
        print("metrics:", exc, flush=True)


def _title(item, topic, url: str) -> str:
    """The post's own title; for a post typed in Studio its opening words; for a slug with no file, the project's title."""
    from studio_api.library import is_slug
    t = item.title if item else None
    if not t or t.startswith(("http://", "https://")):
        t = _opening((item.extra or {}).get("text")) if item else None
    if (not t or is_slug(t)) and topic is not None and topic.title and not is_slug(topic.title):
        t = topic.title
    # "Who Signs for the Decision - LinkedIn Post": the platform is shown beside the title already
    t = _PLATFORM_SUFFIX.sub("", t).strip() if t else t
    return t or url


_PLATFORM_SUFFIX = re.compile(r"(?:\s*[-|:]\s*(?:LinkedIn|Twitter|X|Medium|Substack|Newsletter)(?:\s+(?:post|thread|article|newsletter|edition))?"
                              r"|\s+(?:LinkedIn|Twitter|X|Medium|Substack|Newsletter)\s+(?:post|thread|article|newsletter|edition)|\s+Twitter)\s*$", re.I)


def _opening(text: Optional[str]) -> Optional[str]:
    """The opening words of a post typed in Studio, used as its title (late import: library imports the app)."""
    from studio_api.library import post_title
    return post_title(text)


@router.get("/api/metrics/status")
def metrics_status():
    return _STATE


def posts_with_numbers(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Every publication with its latest reading and the one before it."""
    A = _app()
    L = A.ledger
    with A.db() as s:
        snaps = s.query(L.MetricSnapshot).order_by(L.MetricSnapshot.captured_at.desc()).all()
        latest: Dict[Any, List] = {}
        for sn in snaps:
            latest.setdefault(sn.publication_id, []).append(sn)
        out = []
        for p in s.query(L.Publication).all():
            item = s.get(L.ContentItem, p.content_item_id) if p.content_item_id else None
            topic = s.get(L.Topic, item.topic_id) if item else None
            sn = (latest.get(p.id) or [None, None]) + [None]
            cur, prev = sn[0], sn[1]
            row = {"id": str(p.id), "platform": p.platform, "url": p.url, "published_at": A.iso(p.published_at),
                   "title": _title(item, topic, p.url), "topic": topic.slug if topic else None,
                   "topic_title": topic.title if topic else None, "read_at": A.iso(cur.captured_at) if cur else None,
                   "source": cur.source if cur else None, "kind": item.kind if item else None,
                   "item_id": str(item.id) if item else None}
            for f in FIELDS:
                row[f] = getattr(cur, f) if cur else None
                row[f"{f}_before"] = getattr(prev, f) if prev else None
            out.append(row)
    out.sort(key=lambda r: r["published_at"] or "", reverse=True)
    return out[:limit] if limit else out


@router.get("/api/insights/posts")
def insights_posts():
    return posts_with_numbers()


ADVICE_SYSTEM = """You advise a writer on what their own numbers suggest. You get their recent posts with platform,
date, title and counts (impressions, reactions, comments, reposts, saves). Base every point on these numbers only;
name the posts and figures you rely on; say when the sample is too small to tell. Plain sentences, no hype. Answer with JSON only:
{"summary": "<two or three sentences>",
 "working": [{"point": "...", "evidence": "..."}],
 "not_working": [{"point": "...", "evidence": "..."}],
 "next": [{"action": "...", "why": "..."}]}"""


def _advice_file(c) -> pathlib.Path:
    p = pathlib.Path(c["storage"]["backups_dir"]).expanduser().parent / "insights"
    p.mkdir(parents=True, exist_ok=True)
    return p / "advice-latest.json"


@router.post("/api/insights/advice")
def insights_advice():
    A = _app()
    c = A.cfg()
    n = int((c.get("insights") or {}).get("advice_posts", 60))
    rows = [r for r in posts_with_numbers() if r["read_at"]][:n]
    if len(rows) < 3:
        raise HTTPException(400, "fewer than three posts have numbers yet; read the metrics first")
    lines = [f'{r["published_at"][:10] if r["published_at"] else "?"} | {r["platform"]} | {str(r["title"])[:90]} | '
             f'impr {r["impressions"]} | react {r["reactions"]} | comm {r["comments"]} | repost {r["reposts"]} | saves {r["saves"]}'
             for r in rows]
    try:
        out = chat_json("weekly_analysis", ADVICE_SYSTEM, "\n".join(lines), c, max_tokens=3000)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)[:300])
    out["at"] = A.now().isoformat()
    out["posts"] = len(rows)
    _advice_file(c).write_text(json.dumps(out, indent=1))
    return out


@router.get("/api/insights/advice")
def insights_advice_latest():
    f = _advice_file(_app().cfg())
    return json.loads(f.read_text()) if f.exists() else None


# ---------- coverage: which numbers Studio reads on each platform ----------

@router.get("/api/insights/coverage")
def coverage():
    """Per platform: live posts, posts with numbers, which numbers are read, when, and how (or that nothing reads them)."""
    A = _app()
    c = A.cfg()
    readers = (c.get("insights") or {}).get("readers") or {}
    on = set((c.get("metrics") or {}).get("platforms") or [])
    rows = posts_with_numbers()
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        b = out.setdefault(r["platform"], {"platform": r["platform"], "live": 0, "read": 0, "fields": set(), "last": None, "via": {}})
        b["live"] += 1
        if r["read_at"]:
            b["read"] += 1
            via = r.get("source") or "browser"
            b["via"][via] = b["via"].get(via, 0) + 1
            b["fields"].update(f for f in FIELDS if r.get(f) is not None)
            b["last"] = max(filter(None, [b["last"], r["read_at"]]))
    for p, b in out.items():
        b["fields"] = [f for f in FIELDS if f in b["fields"]]
        b["reader"] = readers.get(p) or ("Read from the platform" if p in on else "No reader yet")
        b["enabled"] = p in on
        b["method"] = read_method(c, p) if p in on else None
    return sorted(out.values(), key=lambda b: -b["live"])


# ---------- audience: who comments, about what ----------

def _insights_dir(c) -> pathlib.Path:
    return _advice_file(c).parent


@router.get("/api/insights/audience")
def audience():
    A = _app()
    L = A.ledger
    c = A.cfg()
    with A.db() as s:
        cms = s.query(L.Comment).filter(L.Comment.author_is_me.is_(False)).all()
        people: Dict[str, Dict[str, Any]] = {}
        per_platform: Dict[str, int] = {}
        per_week: Dict[str, int] = {}
        for cm in cms:
            name = cm.author_name or "Someone"
            p = people.setdefault(name, {"name": name, "url": cm.author_url, "comments": 0, "posts": set(), "platforms": set(), "last": None})
            p["comments"] += 1
            p["posts"].add(str(cm.publication_id))
            p["platforms"].add(cm.platform)
            when = cm.posted_at or cm.first_seen_at
            p["last"] = max(filter(None, [p["last"], A.iso(when)]))
            per_platform[cm.platform] = per_platform.get(cm.platform, 0) + 1
            if when:
                monday = (when - dt.timedelta(days=when.weekday())).date().isoformat()
                per_week[monday] = per_week.get(monday, 0) + 1
        answered = sum(1 for cm in cms if cm.status == "replied")
    top = sorted(({**v, "posts": len(v["posts"]), "platforms": sorted(v["platforms"])} for v in people.values()),
                 key=lambda v: (-v["comments"], -v["posts"]))
    lf = _labels_file(c)
    labels = label_summary(cms, json.loads(lf.read_text()) if lf.exists() else {})
    f = _insights_dir(c) / "audience-themes.json"
    return {"labels": labels, "comments": len(cms), "people": len(people), "returning": sum(1 for v in top if v["posts"] > 1),
            "answered": answered, "per_platform": per_platform, "per_week": dict(sorted(per_week.items())),
            "top": top[:15], "themes": json.loads(f.read_text()) if f.exists() else None}


THEMES_SYSTEM = """You read the comments people left under a writer's posts and report what the audience cares
about. Base every point on the comments given; quote a few words where it helps; never invent. No emojis, no em
dashes. JSON only:
{"summary": "<two or three sentences>",
 "themes": [{"theme": "...", "comments": <how many>, "example": "<a few words quoted>"}],
 "questions": ["questions readers asked that a future post could answer"],
 "objections": ["where readers disagreed or pushed back"],
 "follow_ups": [{"idea": "a post the comments ask for", "why": "..."}]}"""


@router.post("/api/insights/audience/themes")
def audience_themes():
    A = _app()
    L = A.ledger
    c = A.cfg()
    with A.db() as s:
        cms = s.query(L.Comment).filter(L.Comment.author_is_me.is_(False)).all()
        lines = []
        for cm in cms[-int((c.get("insights") or {}).get("theme_comments", 150)):]:
            pub = s.get(L.Publication, cm.publication_id)
            item = s.get(L.ContentItem, pub.content_item_id) if pub and pub.content_item_id else None
            lines.append(f"[{cm.platform}] on \"{_title(item, None, pub.url if pub else '')[:70]}\": {cm.text[:500]}")
    if len(lines) < 3:
        raise HTTPException(400, "fewer than three comments so far; check for new comments first")
    try:
        out = chat_json("weekly_analysis", THEMES_SYSTEM, "\n".join(lines), c, max_tokens=3000)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)[:300])
    out.update(at=A.now().isoformat(), comments=len(lines))
    (_insights_dir(c) / "audience-themes.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    return out


LABELS_SYSTEM = """You label readers' comments under a writer's posts, one label per numbered comment. sentiment is
positive, neutral or negative towards the post or the writer, not towards the subject: agreeing, thanking or praising is
positive even when the subject is grim, and a question or a correction asked politely is neutral; question is true when
the comment asks something the writer could answer; theme is one to three plain words naming the general subject (praise,
thanks, ai and jobs), the same words for comments on the same subject, and one of the themes already in use when it fits.
Base each label on that comment only. JSON only:
{"labels": [{"n": 1, "sentiment": "neutral", "question": false, "theme": "..."}]}"""
SENTIMENTS = ("positive", "neutral", "negative")


def _labels_file(c) -> pathlib.Path:
    return _insights_dir(c) / "comment-labels.json"


def _label_key(cm) -> str:
    import hashlib
    return f"{cm.id}:{hashlib.sha1((cm.text or '').encode()).hexdigest()[:8]}"  # a changed text is labelled again


def clean_labels(raw: Any, n: int) -> Dict[int, Dict[str, Any]]:
    """The model's labels for comments 1..n, checked: an unknown sentiment is neutral, a theme is short plain text."""
    out: Dict[int, Dict[str, Any]] = {}
    for x in (raw or {}).get("labels") or [] if isinstance(raw, dict) else []:
        try:
            k = int(x.get("n"))
        except (TypeError, ValueError, AttributeError):
            continue
        if 1 <= k <= n and k not in out:
            sen = str(x.get("sentiment") or "").strip().lower()
            out[k] = {"sentiment": sen if sen in SENTIMENTS else "neutral", "question": x.get("question") is True,
                      "theme": re.sub(r"\s+", " ", str(x.get("theme") or "")).strip()[:40].lower()}
    return out


@router.post("/api/insights/audience/labels")
def audience_labels():
    """Label the comments not labelled yet (sentiment, question, theme) with the comment_labels model job, in batches.
    Labels are kept in the insights folder, keyed by comment and text, so a comment is labelled once."""
    A = _app()
    L = A.ledger
    c = A.cfg()
    ic = c.get("insights") or {}
    f = _labels_file(c)
    have = json.loads(f.read_text()) if f.exists() else {}
    with A.db() as s:
        todo = [(_label_key(cm), cm.text or "") for cm in s.query(L.Comment).filter(L.Comment.author_is_me.is_(False)).all()
                if (cm.text or "").strip()]
    todo = [t for t in todo if t[0] not in have][: int(ic.get("label_max", 200))]
    size, done, failed = max(1, int(ic.get("label_batch", 25))), 0, []
    for i in range(0, len(todo), size):
        part = todo[i:i + size]
        try:
            used = sorted({v.get("theme") for v in have.values() if v.get("theme")})[:40]
            user = "\n".join(f"{k + 1}. {t[:600]}" for k, (_, t) in enumerate(part))
            if used:  # so one subject keeps one theme across batches, and the counts on the Audience tab mean something
                user += "\n\nThemes already in use: " + "; ".join(used)
            raw = chat_json("comment_labels", LABELS_SYSTEM, user, c, max_tokens=4000)  # thinking models need room
        except RuntimeError as exc:
            failed.append(str(exc)[:200])
            break
        got = clean_labels(raw, len(part))
        for k, (key, _) in enumerate(part):
            if k + 1 in got:
                have[key] = got[k + 1]
                done += 1
        f.write_text(json.dumps(have, indent=0, ensure_ascii=False))
    return {"labelled": done, "left": len(todo) - done, "errors": failed}


def label_summary(cms: List[Any], labels: Dict[str, Dict[str, Any]], limit: int = 10) -> Dict[str, Any]:
    """Counts of sentiment and themes over the labelled comments, and the questions nobody has answered yet."""
    sen = {k: 0 for k in SENTIMENTS}
    themes: Dict[str, int] = {}
    open_q = []
    n = 0
    for cm in cms:
        lab = labels.get(_label_key(cm))
        if not lab:
            continue
        n += 1
        sen[lab["sentiment"]] += 1
        if lab.get("theme"):
            themes[lab["theme"]] = themes.get(lab["theme"], 0) + 1
        if lab.get("question") and cm.status != "replied":
            open_q.append({"id": str(cm.id), "author": cm.author_name or "Someone", "platform": cm.platform, "url": cm.url,
                           "text": (cm.text or "")[:300]})
    top = sorted(themes.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
    return {"labelled": n, "sentiment": sen, "themes": [{"theme": t, "comments": k} for t, k in top], "open_questions": open_q[:limit]}


def _last_months(per_month: Dict[str, int], n: int = 12) -> Dict[str, int]:
    """Posts per month over the last n months up to the latest, a month without posts as 0, so the line keeps time."""
    if not per_month:
        return {}
    y, m = map(int, max(per_month).split("-"))
    keys = [f"{y + (m - 1 - k) // 12}-{(m - 1 - k) % 12 + 1:02d}" for k in range(n)][::-1]
    return {k: per_month.get(k, 0) for k in keys if k >= min(per_month)}


def writer_profile(rows: List[Dict[str, Any]], top: int = 5) -> Dict[str, Any]:
    """What the writer publishes, from the posts on record: where, how often, on which topics, and the best posts."""
    from studio_api import stats
    dates = sorted(dt.datetime.fromisoformat(r["published_at"]) for r in rows if r.get("published_at"))
    days = sorted({d.date() for d in dates})  # one article on five platforms in a day is one publishing day, not four zero gaps
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    per_platform: Dict[str, int] = {}
    per_month: Dict[str, int] = {}
    topics: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        per_platform[r["platform"]] = per_platform.get(r["platform"], 0) + 1
        if r.get("published_at"):
            m = r["published_at"][:7]
            per_month[m] = per_month.get(m, 0) + 1
        if r.get("topic"):
            t = topics.setdefault(r["topic"], {"topic": r["topic"], "title": r.get("topic_title") or r["topic"], "posts": 0})
            t["posts"] += 1
    scored = [r for r in rows if stats.engaged(r) is not None]
    best = sorted(scored, key=lambda r: -(stats.engaged(r) or 0))[:top]
    cells: Dict[tuple, Dict[str, List[float]]] = {}
    for r in rows:  # the typical post of each month and platform, by the month it went live
        if r.get("published_at") and r.get("read_at"):
            c = cells.setdefault((r["published_at"][:7], r["platform"]), {"engaged": [], "impressions": []})
            for k, v in (("engaged", stats.engaged(r)), ("impressions", r.get("impressions"))):
                if v is not None:
                    c[k].append(v)
    months = [{"month": m, "platform": pl, "posts": max(len(v["engaged"]), len(v["impressions"])),
               "engaged": stats.median(v["engaged"]) if v["engaged"] else None,
               "impressions": stats.median(v["impressions"]) if v["impressions"] else None}
              for (m, pl), v in sorted(cells.items())]
    keep = sorted({m["month"] for m in months})[-12:]
    return {"posts": len(rows), "first": dates[0].date().isoformat() if dates else None,
            "last": dates[-1].date().isoformat() if dates else None,
            "median_days_between": round(stats.median(gaps), 1) if gaps else None,
            "per_platform": dict(sorted(per_platform.items(), key=lambda kv: -kv[1])),
            "per_month": _last_months(per_month),
            "topics": sorted(topics.values(), key=lambda t: -t["posts"])[:8],
            "months": [m for m in months if m["month"] in keep],
            "best": [{"title": r["title"], "platform": r["platform"], "url": r["url"], "published_at": r["published_at"],
                      "engaged": stats.engaged(r)} for r in best]}


@router.get("/api/insights/writer")
def insights_writer():
    return writer_profile(posts_with_numbers())


# ---------- plan: what to write next ----------

PLAN_QUERIES = """From a writer's best-performing posts and what their readers comment on, return JSON
{"queries": [...]} with three short search queries (three to six words) to find what is being discussed now in
those subjects."""

PLAN_SYSTEM = """You help a writer plan the next articles. You get (1) their posts with the best numbers, (2) what
their readers comment on, (3) recent discussions and papers found by a search, numbered. Propose four to six topics
the writer is well placed to write. Every reason must point to the evidence given: a post and its figures, a
comment theme, or a numbered search result like [4]. Say when evidence is thin. Plain sentences, no hype.
JSON only:
{"summary": "<two sentences on the pattern>",
 "topics": [{"title": "...", "angle": "...", "why": "...", "platforms": ["substack", "linkedin", ...], "evidence": [numbers]}],
 "trends": [{"trend": "...", "evidence": [numbers]}]}"""


def _plan_file(c) -> pathlib.Path:
    return _insights_dir(c) / "plan-latest.json"


@router.post("/api/insights/plan")
def plan():
    A = _app()
    c = A.cfg()
    from studio_api import brainstorm as B
    rows = [r for r in posts_with_numbers() if r["read_at"]]
    best = sorted(rows, key=lambda r: -((r["reactions"] or 0) + (r["comments"] or 0) * 3 + (r["reposts"] or 0) * 2 + (r["impressions"] or 0) / 100))[:12]
    posts = "\n".join(f'- {r["platform"]} | {str(r["title"])[:90]} | impr {r["impressions"]} react {r["reactions"]} '
                      f'comm {r["comments"]} repost {r["reposts"]}' for r in best)
    tf = _insights_dir(c) / "audience-themes.json"
    themes = json.loads(tf.read_text()) if tf.exists() else {}
    talk = "\n".join(f'- {t.get("theme")} ({t.get("comments")} comments)' for t in themes.get("themes") or []) or "(no comment themes yet)"
    try:
        q = chat_json("ideas", PLAN_QUERIES, f"Best posts:\n{posts}\n\nComment themes:\n{talk}", c, max_tokens=600)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)[:300])
    d = _insights_dir(c) / f"plan-{A.now().strftime('%Y%m%d-%H%M%S')}"
    found: List[Dict[str, Any]] = []
    for i, query in enumerate([x for x in q.get("queries") or [] if isinstance(x, str)][:3]):
        for name, n in (("hackernews", 4), ("openalex", 3)):
            try:
                found += B.TOOLS[name](query, n, d, f"q{i + 1}")
            except Exception:  # a search service down: plan with what came back
                pass
    for i, x in enumerate(found):
        x["n"] = i + 1
    listing = "\n".join(f'[{x["n"]}] {x["title"]} ({x.get("year") or "n.d."}; {x["via"]}). {x.get("snippet") or ""}' for x in found)
    try:
        out = chat_json("weekly_analysis", PLAN_SYSTEM,
                        f"Best posts:\n{posts}\n\nComment themes:\n{talk}\n\nSearch results:\n{listing or '(none)'}", c, max_tokens=3500)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)[:300])
    out.update(at=A.now().isoformat(), sources=found, queries=q.get("queries"))
    _plan_file(c).write_text(json.dumps(out, indent=1, ensure_ascii=False))
    return out


@router.get("/api/insights/plan")
def plan_latest():
    f = _plan_file(_app().cfg())
    return json.loads(f.read_text()) if f.exists() else None


# ---------- one project: every platform part, its comments, and advice ----------

def _project_rows(slug: str) -> List[Dict[str, Any]]:
    return [r for r in posts_with_numbers() if r.get("topic") == slug]


def _project_file(c, slug: str) -> pathlib.Path:
    d = _insights_dir(c) / "projects"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{re.sub(r'[^a-z0-9-]+', '-', slug.lower())[:120]}.json"


@router.get("/api/insights/project/{slug}")
def project_detail(slug: str):
    A = _app()
    L = A.ledger
    c = A.cfg()
    rows = _project_rows(slug)
    if not rows:
        raise HTTPException(404, "no live posts for this project yet")
    ids = [r["id"] for r in rows]
    with A.db() as s:
        import uuid as _uuid
        cms = (s.query(L.Comment).filter(L.Comment.publication_id.in_([_uuid.UUID(i) for i in ids]))
               .order_by(L.Comment.first_seen_at.desc()).all())
        comments = [{"author": cm.author_name or "Someone", "platform": cm.platform, "text": cm.text[:400], "mine": cm.author_is_me,
                     "at": A.iso(cm.posted_at or cm.first_seen_at), "status": cm.status, "post": str(cm.publication_id)} for cm in cms]
    per: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        b = per.setdefault(r["platform"], {"platform": r["platform"], "posts": 0, "read": 0, "impressions": 0, "engaged": 0, "comments": 0})
        b["posts"] += 1
        if r["read_at"]:
            b["read"] += 1
            b["impressions"] += r["impressions"] or 0
            b["engaged"] += (r["reactions"] or 0) + (r["comments"] or 0) + (r["reposts"] or 0)
            b["comments"] += r["comments"] or 0
    for b in per.values():
        b["rate"] = round(b["engaged"] / b["impressions"], 4) if b["impressions"] else None
    dates = sorted(r["published_at"][:10] for r in rows if r["published_at"])
    f = _project_file(c, slug)
    from studio_api.hub import project_platforms
    return {"topic": slug, "title": rows[0].get("topic_title") or slug, "posts": rows, "platforms": list(per.values()),
            "comments": comments, "first": dates[0] if dates else None, "last": dates[-1] if dates else None,
            "missing": [p for p in project_platforms(c) if p not in per],
            "advice": json.loads(f.read_text()) if f.exists() else None}


PROJECT_ADVICE = """You advise a writer on one of their projects: one topic published on several platforms. You get each
post with platform, date and numbers, the platforms it is not on yet, and the comments readers left. Base every point
on these figures and comments; name the post or comment you rely on; say when the numbers are too few to tell, and
remember that numbers mean different things on each platform (no impressions are read for some). Plain
sentences, no hype. JSON only:
{"summary": "<two or three sentences on how the project did>",
 "strongest": "<which platform or post did best and why you think so>",
 "readers": "<what the comments say, or that there are none>",
 "recommendations": [{"action": "...", "why": "..."}],
 "follow_ups": [{"idea": "a next post this project suggests", "why": "..."}]}"""


@router.post("/api/insights/project/{slug}/advice")
def project_advice(slug: str):
    A = _app()
    c = A.cfg()
    d = project_detail(slug)
    lines = [f'{(r["published_at"] or "?")[:10]} | {r["platform"]} | {str(r["title"])[:90]} | '
             + (f'impr {r["impressions"]} react {r["reactions"]} comm {r["comments"]} repost {r["reposts"]}' if r["read_at"] else "numbers not read")
             for r in d["posts"]]
    talk = "\n".join(f'- [{x["platform"]}] {x["author"]}{" (the writer)" if x["mine"] else ""}: {x["text"][:300]}' for x in d["comments"][:40])
    user = (f'Project: {d["title"]}\nPosts:\n' + "\n".join(lines) + f'\n\nNot published on: {", ".join(d["missing"]) or "none"}'
            + f'\n\nComments:\n{talk or "(none)"}')
    try:
        out = chat_json("weekly_analysis", PROJECT_ADVICE, user, c, max_tokens=2500)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)[:300])
    out["at"] = A.now().isoformat()
    _project_file(c, slug).write_text(json.dumps(out, indent=1, ensure_ascii=False))
    return out


# ---------- statistics: descriptive, trend, comparison, forecast, when to post (studio_api/stats.py) ----------

def _words_of(item_ids) -> Dict[str, int]:
    """Words in each post, from its text in Studio or its file, for the length buckets."""
    from studio_api.comments import _file_body
    A = _app()
    L = A.ledger
    out: Dict[str, int] = {}
    with A.db() as s:
        for iid in item_ids:
            try:
                it = s.get(L.ContentItem, uuid.UUID(iid))
            except (ValueError, TypeError):
                it = None
            if not it:
                continue
            text = (it.extra or {}).get("text") or (_file_body(it.source_path, cap=200000) if it.source_path else "")
            if text:
                out[iid] = len(re.findall(r"\w+", text))
    return out


def _tz(c):
    import zoneinfo
    name = ((c.get("insights") or {}).get("stats") or {}).get("timezone")
    if not name:
        A = _app()
        with A.db() as s:
            ps = s.query(A.ledger.PublishingSettings).first()
            name = ps.timezone if ps else None
    try:
        return zoneinfo.ZoneInfo(name) if name else dt.timezone.utc
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return dt.timezone.utc


@router.get("/api/insights/stats")
def insights_stats(platform: Optional[str] = None):
    """Plain-code statistics over every post with numbers, each finding in plain words with the posts it rests on."""
    from studio_api import stats
    c = _app().cfg()
    rows = [r for r in posts_with_numbers() if r["read_at"] and (not platform or r["platform"] in platform.split(","))]
    words = _words_of({r["item_id"] for r in rows if r.get("item_id")})
    return stats.analyse(rows, (c.get("insights") or {}).get("stats") or {}, _tz(c), words)
