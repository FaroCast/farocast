"""The chief's tool catalogue: one entry per Farocast capability it may run as a step.

Each tool has a name, a one-line purpose, an argument model (checked in code before anything runs), a risk level and
the function that runs it. Risk levels: `read` (looks only), `local` (makes files on this computer), `draft` (puts a
draft on a platform), `public` (anyone can see it). Phase 1 runs read and local tools only; a draft or public tool is
listed so that the model can name it, and naming one stops the run for your approval in Studio (see GATED). No code
here posts anything.

Every tool returns a ToolResult: {ok, result, error_code, detail}. `result["summary"]` is the short account the model
reads before its next decision; `result["files"]` lists files the step made.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import pathlib
import re
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable, Dict, List, Literal, Optional, Type

from pydantic import BaseModel, ConfigDict, Field

from team.relevance import _whole, _words, rank  # noqa: F401  (rank is used by web_search and the tests)

RISKS = ("read", "local", "draft", "public")


class ToolResult(BaseModel):
    ok: bool
    result: Any = None
    error_code: Optional[str] = None
    detail: str = ""


@dataclasses.dataclass
class Ctx:
    """What a tool gets: the database, the settings, the content folder, its own folder for files, and a stop flag."""
    sf: Any
    cfg: Dict[str, Any]
    root: Optional[pathlib.Path]
    folder: pathlib.Path
    stopped: Callable[[], bool] = lambda: False
    on_job: Callable[[str], None] = lambda job_id: None   # a team job started; the runner can stop it
    request: str = ""                                     # the writer's request, for ranking what a search found
    run_id: str = ""                                      # the chief run, so a queue claim names who holds it


@dataclasses.dataclass
class Tool:
    name: str
    purpose: str
    risk: str
    args: Type[BaseModel]
    run: Optional[Callable[[Ctx, BaseModel], ToolResult]] = None   # None: listed only, the run stops for your approval
    check: Optional[Callable[[Ctx, BaseModel], None]] = None        # extra checks of the arguments; raises ValueError
    label: str = ""                                                 # its plain name in Studio's chat; tool names stay out of it
    gives: tuple = ()                                               # fields of its result a later step may name ("$step1.paths[0]")


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


REF = re.compile(r"^\$step(\d+)\.([a-z_]+)(?:\[(\d+)\])?(?:\.([a-z_]+))?$")
_PLAIN_KEYS = ("path", "file", "main_article", "name", "url")   # what a reference to a whole record stands for


def refs_in(args: Dict[str, Any]) -> List[tuple]:
    """References to earlier steps in a step's arguments: (step, field, index or None, the text), for values like
    "$step1.files[0]"."""
    vals = [v for x in (args or {}).values() for v in (x if isinstance(x, list) else [x])]
    out = []
    for v in vals:
        m = REF.match(v.strip()) if isinstance(v, str) else None
        if m:
            out.append((int(m.group(1)), m.group(2), int(m.group(3)) if m.group(3) is not None else None, v.strip()))
    return out


def resolve(args: Dict[str, Any], results: Dict[int, Dict[str, Any]]) -> Dict[str, Any]:
    """The arguments with every reference replaced by the value it names. Raises ValueError with a plain reason."""
    def one(v, arg=""):
        m = REF.match(v.strip()) if isinstance(v, str) else None
        if not m:
            return v
        n, field, i, sub = int(m.group(1)), m.group(2), m.group(3), m.group(4)
        if n not in results:
            raise ValueError(f"{v}: step {n} has no result")
        got = results[n].get(field)
        if got is None:
            raise ValueError(f"{v}: step {n} gave no {field} (it gave: {', '.join(k for k, x in results[n].items() if k != 'summary' and x not in (None, [], '')) or 'nothing usable'})")
        if i is not None:
            if not isinstance(got, list) or int(i) >= len(got):
                raise ValueError(f"{v}: step {n} gave {len(got) if isinstance(got, list) else 'no list of'} {field}")
            got = got[int(i)]
        elif isinstance(got, list):
            got = got[0] if got else None
            if got is None:
                raise ValueError(f"{v}: step {n} gave an empty {field}")
        if isinstance(got, dict):  # "$step1.projects[0]" meant the project's name
            order = ("name",) + _PLAIN_KEYS if arg in ("project", "name", "topic") else _PLAIN_KEYS
            key = sub or next((k for k in order if got.get(k)), None)
            if not key or got.get(key) is None:
                raise ValueError(f"{v}: step {n} gave a record ({', '.join(got)}); name one of its fields, e.g. {field}[0].{next(iter(got), 'name')}")
            got = got[key]
        elif sub:
            raise ValueError(f"{v}: step {n} gave {field} without a field {sub}")
        return got
    return {k: [one(x, k) for x in v] if isinstance(v, list) else one(v, k) for k, v in (args or {}).items()}


_REF_IN_TEXT = re.compile(r"\$step\d+\.[a-z_]+(?:\[\d+\])?(?:\.[a-z_]+)?")


def fill_text(text: str, results: Dict[int, Dict[str, Any]], root: Optional[pathlib.Path] = None) -> str:
    """A report or question that names "$step3.texts[0]" gets the real value (the report read
    "The outline text is available as $step3.texts[0]"). A path inside the workspace is shown from the workspace on."""
    def one(m):
        whole = REF.match(m.group(0))
        if whole and not whole.group(3) and not whole.group(4) and isinstance((results.get(int(whole.group(1))) or {}).get(whole.group(2)), list):
            got = results[int(whole.group(1))][whole.group(2)] or ["nothing"]
        else:
            try:
                got = resolve({"x": m.group(0)}, results)["x"]
            except ValueError:
                return "its result"
        got = got if isinstance(got, list) else [got]
        shown = []
        for v in got[:5]:
            s = str(v)
            if root and s.startswith(str(root) + "/"):
                s = s[len(str(root)) + 1:]
            shown.append(s)
        return ", ".join(shown) + (f" and {len(got) - 5} more" if len(got) > 5 else "")
    return _REF_IN_TEXT.sub(one, text or "")


def fail(code: str, detail: str) -> ToolResult:
    return ToolResult(ok=False, error_code=code, detail=detail[:800])


def _cut(t: Any, n: int) -> str:
    t = " ".join(str(t or "").split())
    return t if len(t) <= n else t[: n - 3] + "..."


# ---------- read: library ----------

def _kinds():
    from db.materials import KINDS
    return Literal[tuple(KINDS) + ("",)]  # a kind the library does not have would find nothing and read as "none there"


class LibraryArgs(_Args):
    query: str = Field(min_length=2, max_length=200)
    kind: _kinds() = ""  # type: ignore[valid-type]
    limit: int = Field(8, ge=1, le=20)


_FIELDS = ("title", "people", "topics", "said", "english", "shows", "notes", "show", "channel", "credit")


def library_search(c: Ctx, a: LibraryArgs) -> ToolResult:
    """Whole words only. Another spelling of a word that sounds the same still counts."""
    from materials import search as F, store
    words = _words(a.query) or [w for w in re.findall(r"[a-z0-9]+", a.query.lower())]
    with c.sf() as s:
        F.ensure(s)
        ways = {w: {w} | {x for x in F.spellings(s, w) if F.alike(F.sound(w), F.sound(x))} for w in words}

        def keep(v):
            if v["permission"] in store.OFF or (a.kind and v["kind"] != a.kind):
                return False
            body = " ".join(" ".join(x) if isinstance(x, list) else str(x or "") for x in (v.get(f) for f in _FIELDS))
            return all(_whole(body, ways[w]) for w in words)
        got = F.find(s, c.cfg, a.query, keep=keep)
        from materials import agents as L
        keys = [v["key"] for v in got[: a.limit]]
        items = [x for x in L.offer(s, c.cfg, a.query, kinds=(a.kind,) if a.kind else (), limit=200) if x["key"] in keys] if keys else []
    lines = [f"{v['key']}: {_cut(v['title'], 80)} ({v['kind']}, {v['permission']})" for v in items]
    return ToolResult(ok=True, result={"items": items, "summary": f"{len(items)} library items with the whole words of '{a.query}'" + (": " + "; ".join(lines) if lines else ".")})


# ---------- read: web search ----------

SOURCES = ("openalex", "arxiv", "wikipedia", "hackernews", "searxng")


class WebArgs(_Args):
    query: str = Field(min_length=2, max_length=200)
    sources: List[Literal["openalex", "arxiv", "wikipedia", "hackernews", "searxng"]] = []
    n: int = Field(5, ge=1, le=10)


def _searxng_url(cfg: Dict[str, Any]) -> str:
    own = str((cfg.get("chief") or {}).get("searxng_url") or "")
    w = (((cfg.get("checks") or {}).get("plagiarism") or {}).get("web") or {}).get("providers") or {}
    return own or str((w.get("searxng") or {}).get("url") or "")


def _searxng(cfg: Dict[str, Any], q: str, n: int, d: pathlib.Path, tag: str) -> List[Dict[str, Any]]:
    from studio_api import brainstorm as B
    base = _searxng_url(cfg)
    if not base:
        raise LookupError("SearXNG has no address (chief.searxng_url)")
    url = base.rstrip("/") + "/search?" + urllib.parse.urlencode({"q": q, "format": "json"})
    req = urllib.request.Request(url, headers={"accept": "application/json", "User-Agent": "Farocast-Studio/0.1 (research)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read()
    raw = B._keep_raw(d, f"{tag}-searxng.json", url, body, f"web results for: {q}")  # saved before it is read
    rows = json.loads(raw.read_text(encoding="utf-8") or "{}").get("results") or []
    return [{"kind": "web", "title": x.get("title") or "", "url": x.get("url"), "snippet": (x.get("content") or "")[:900], "via": "SearXNG"} for x in rows[:n]]


def web_search(c: Ctx, a: WebArgs) -> ToolResult:
    from studio_api import brainstorm as B
    chosen = list(dict.fromkeys(a.sources or ((c.cfg.get("brainstorm") or {}).get("sources") or ["openalex", "wikipedia"])))
    found: List[Dict[str, Any]] = []
    errors: Dict[str, str] = {}
    for i, src in enumerate(chosen):
        if c.stopped():
            break
        try:
            got = _searxng(c.cfg, a.query, a.n, c.folder, f"q{i + 1}") if src == "searxng" else B.TOOLS[src](a.query, a.n, c.folder, f"q{i + 1}")
            found += [{k: x.get(k) for k in ("kind", "title", "url", "year", "venue", "authors", "via")} | {"snippet": _cut(x.get("snippet"), 300)} for x in got]
        except Exception as exc:  # one service down must not stop the others
            errors[src] = f"{type(exc).__name__}: {_cut(exc, 200)}"
    files = sorted(str(f) for f in (c.folder / "sources").glob("*")) if (c.folder / "sources").is_dir() else []
    found, dropped = rank(found, a.query, c.request, float((c.cfg.get("chief") or {}).get("web_min_share", 0.5)))
    if not found and errors:
        return ToolResult(ok=False, error_code="search_failed", detail="; ".join(f"{k}: {v}" for k, v in errors.items()), result={"files": files})
    top = "; ".join(f"[{i + 1}] {_cut(x['title'], 200)} ({x.get('via')}, {x.get('year') or 'no year'})" for i, x in enumerate(found[:8]))
    note = (f" Not answered: {', '.join(errors)}." if errors else "") + (f" {dropped} results were left out as off the topic." if dropped else "")
    return ToolResult(ok=True, result={"items": found, "errors": errors, "files": files,
                                       "summary": f"{len(found)} results for '{a.query}' from {', '.join(s for s in chosen if s not in errors) or 'nothing'}.{note} {top}".strip()})


# ---------- read: insights ----------

class InsightsArgs(_Args):
    what: Literal["posts", "advice", "plan"] = "posts"
    platform: str = ""
    limit: int = Field(10, ge=1, le=30)


def insights_read(c: Ctx, a: InsightsArgs) -> ToolResult:
    from studio_api import insights as I
    if a.what == "advice":
        got = I.insights_advice_latest()
        if not got:
            return fail("nothing_yet", "No advice was made yet. Press Advice on Studio > Insights first.")
        return ToolResult(ok=True, result={"advice": got, "summary": "Latest advice (" + str(got.get("at", "")) + "): " + _cut(got.get("summary"), 500)})
    if a.what == "plan":
        got = I.plan_latest()
        if not got:
            return fail("nothing_yet", "No posting plan was made yet.")
        return ToolResult(ok=True, result={"plan": got, "summary": "Latest posting plan: " + _cut(json.dumps(got, ensure_ascii=False), 500)})
    keep = ("platform", "title", "url", "published_at", "impressions", "reactions", "comments", "reposts", "read_at")
    rows = [{k: r.get(k) for k in keep} for r in I.posts_with_numbers() if not a.platform or r.get("platform") == a.platform][: a.limit]
    def num(v, unit):  # a platform that shows no number is not a zero
        return f"{v} {unit}" if v is not None else f"no {unit} figure"
    lines = [f"{r['platform']} {str(r['published_at'] or '')[:10]} {_cut(r['title'], 60)}: {num(r['impressions'], 'impressions')}, "
             f"{num(r['reactions'], 'reactions')}" for r in rows]
    per = {}
    for r in rows:
        per[r["platform"]] = per.get(r["platform"], 0) + 1
    # the verdict comes from code, so a small model does not rank five posts across platforms
    verdict = "; ".join(f"{pl} {n} posts, " + ("may be ranked within itself" if n >= 10 else "too early to rank") for pl, n in sorted(per.items()))
    return ToolResult(ok=True, result={"posts": rows, "per_platform": per, "summary": f"{len(rows)} posts with numbers"
                                       + (f". Per platform, never across platforms: {verdict}. Posts: " + "; ".join(lines) if lines else ".")})


# ---------- read: clips ----------

class ClipsArgs(_Args):
    q: str = ""
    permission: Literal["", "yes", "open", "no", "held"] = ""  # a made-up value ("public") found nothing and read as "none may go out"
    not_on: str = ""
    limit: int = Field(20, ge=1, le=50)


def clips_list(c: Ctx, a: ClipsArgs) -> ToolResult:
    from studio_api import clips as C
    got = C.clips(q=a.q, permission=a.permission, not_on=a.not_on, limit=a.limit)
    rows = [{k: x.get(k) for k in ("id", "title", "seconds", "show", "speaker", "permission", "posted")} for x in got["clips"]]
    lines = [f"{r['id']}: {_cut(r['title'], 60)} ({r['permission']}, on {', '.join(r['posted']) or 'nothing yet'})" for r in rows[:12]]
    return ToolResult(ok=True, result={"clips": rows, "total": got["total"], "summary": f"{got['total']} clips match, {len(rows)} shown" + (": " + "; ".join(lines) if lines else ".")})


# ---------- read: the content folder ----------

class FindArgs(_Args):
    query: str = Field(min_length=2, max_length=200)
    limit: int = Field(10, ge=1, le=30)


_DATE = re.compile(r"^(\d{4})-(\d{1,2}|[A-Za-z]{3})-(\d{1,2})")
_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
_NOT_NAME = {"substack", "medium", "linkedin", "newsletter", "x", "twitter", "thread", "post", "posts", "article", "articles", "main",
             "outline", "my", "the", "in", "on", "of", "from", "and", "folder", "project", "topic", "md"}


def file_date(name: str) -> Optional[dt.date]:
    """The date a post file's name starts with: 2026-12-05-... or 2025-Aug-23-..."""
    m = _DATE.match(name)
    if not m:
        return None
    y, mo, d = m.groups()
    month = int(mo) if mo.isdigit() else _MONTHS.get(mo.lower())
    try:
        return dt.date(int(y), month, int(d)) if month else None
    except ValueError:
        return None


def _posts(topic: pathlib.Path, folder: str) -> List[pathlib.Path]:
    d = topic / folder / "posts"
    return sorted((f for f in d.glob("*.md") if f.is_file() and file_date(f.name)), key=lambda f: (file_date(f.name), f.name)) if d.is_dir() else []


def main_article(root: pathlib.Path, topic: str, cfg: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """A project's main article: the newest dated post of the first article platform (layout.archive_platforms, in
    that order) that the project has."""
    t = root / topic
    order = list((cfg.get("layout") or {}).get("archive_platforms") or ["medium", "substack"])
    for platform in order:
        files = _posts(t, platform)
        if files:
            return {"path": str(files[-1].relative_to(root)), "platform": platform}
    return None


def _topics(root: pathlib.Path, cfg: Dict[str, Any]) -> List[str]:
    skip = set((cfg.get("layout") or {}).get("exclude") or ["00-misc", "docs", "internal", "references", "scripts", "shared-assets"])
    return sorted(d.name for d in root.iterdir() if d.is_dir() and not d.name.startswith(".") and d.name not in skip)


def workspace_find(c: Ctx, a: FindArgs) -> ToolResult:
    if not c.root or not c.root.is_dir():
        return fail("no_workspace", "No content folder is linked. Set it in Settings > Workspace.")
    q = a.query.strip().lower()
    q = q[len(c.root.name) + 1:] if q.startswith(c.root.name.lower() + "/") else q   # a path may start with the workspace folder itself
    words = [w for w in re.split(r"[^a-z0-9]+", q) if len(w) > 1]
    names = [w for w in words if w not in _NOT_NAME] or words
    projects = []
    for name in _topics(c.root, c.cfg):  # a project is a topic folder; the query may name it in words or as its slug
        if all(w in name.split("-") or w in name for w in names):
            art = main_article(c.root, name, c.cfg)
            projects.append({"name": name, "main_article": art["path"] if art else None, "from": art["platform"] if art else None})
    glob = "*/" + ((c.cfg.get("layout") or {}).get("posts_glob") or "*/posts/*.md")
    hits = []
    for f in sorted(list(c.root.glob(glob)) + list(c.root.glob("*/outline-*.md"))):
        rel = str(f.relative_to(c.root))
        if all(w in rel.lower() for w in words) or any(rel.startswith(p["name"] + "/") and all(w in rel.lower() for w in words if w in _NOT_NAME) for p in projects[:3]):
            hits.append(rel)
    if not projects:   # the query named a file, not a topic: its topic folder is the project
        for name in dict.fromkeys(h.split("/")[0] for h in hits):
            art = main_article(c.root, name, c.cfg)
            projects.append({"name": name, "main_article": art["path"] if art else None, "from": art["platform"] if art else None})
    mains = [p["main_article"] for p in projects[:3] if p["main_article"]]
    hits = (mains + [h for h in hits if h not in mains])[: a.limit]
    head = "; ".join(f"Project {p['name']}: main article ({p['from'].capitalize()}) {p['main_article']}" if p["main_article"] else f"Project {p['name']}: no article yet"
                     for p in projects[:5])
    summary = (head + ". " if head else "") + f"{len(hits)} files match '{a.query}'" + (": " + "; ".join(hits) if hits else ".")
    return ToolResult(ok=True, result={"paths": hits, "projects": projects[:10], "main_article": mains[0] if mains else None, "summary": summary})


# ---------- read: accounts and the browser worker ----------

class AccountArgs(_Args):
    platform: Literal["bluesky", "mastodon", "linkedin", "youtube", "vimeo", "facebook", "instagram", "tiktok", "patreon"]


def accounts_check(c: Ctx, a: AccountArgs) -> ToolResult:
    """Read-only: whose account the saved keys open, through the platform's API. Posts nothing; keys are never shown."""
    from platform_api import get as adapter
    from chief import doctor
    pc = (c.cfg.get("platforms") or {}).get(a.platform) or {}
    try:
        got = adapter(a.platform).check(pc)
    except Exception as exc:  # noqa: BLE001  (a missing key, a refused sign-in, no network: the reason goes to the doctor)
        err = f"{type(exc).__name__}: {_cut(exc, 300)}"
        return fail(doctor.classify(err) or "account_error", f"{a.platform}: {err}")
    if not got.get("ok", True):
        err = str(got.get("error") or "the check failed")
        return fail(doctor.classify(err) or "account_error", f"{a.platform}: {err}")
    keep = {k: v for k, v in got.items() if k in ("account", "id", "link", "scopes", "warning")}
    return ToolResult(ok=True, result=keep | {"platform": a.platform, "summary": f"{a.platform} is connected as {got.get('account')}"
                                                + (f"; {got['warning']}" if got.get("warning") else "") + "."})


class NoArgs(_Args):
    pass


def browser_status(c: Ctx, a: NoArgs) -> ToolResult:
    """Read-only: is the browser worker up, busy, connected to Chrome? Only its /health is read; no tab is opened."""
    b = c.cfg.get("browser") or {}
    url = f"http://{b.get('worker_host') or '127.0.0.1'}:{b.get('worker_port') or 8766}/health"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"accept": "application/json"}), timeout=4) as r:
            h = json.loads(r.read() or b"{}")
    except (OSError, ValueError) as exc:
        return fail("browser_not_connected", f"browser worker at {url}: {type(exc).__name__}: {_cut(exc, 200)}")
    busy, conn = h.get("busy"), h.get("connected")
    state = f"busy with {busy}" if busy else "free"
    rest = "connected to Chrome" if conn else "resting; it connects to Chrome when a browser task starts"
    res = {"busy": busy, "connected": conn, "tasks": len(h.get("tasks") or []), "summary": f"The browser worker is up and {state}, {rest}."}
    if busy:
        return ToolResult(ok=False, result=res, error_code="browser_busy", detail=f"busy with {busy}")
    return ToolResult(ok=True, result=res)


# ---------- the work queue (core/workqueue): what is left, and taking one item ----------

class QueueListArgs(_Args):
    kind: str = Field("", max_length=60)        # a kind or its start: "project.", "clip.no_cover"
    project: str = Field("", max_length=200)
    limit: int = Field(10, ge=1, le=30)


class QueueItemArgs(_Args):
    item_id: str = Field(min_length=3, max_length=300)
    note: str = Field("", max_length=500)


def holder(run_id: str) -> str:
    """The name a chief run claims queue items under."""
    return f"chief:{run_id[:8] or 'run'}"


def queue_list(c: Ctx, a: QueueListArgs) -> ToolResult:
    """Open work an agent may take (alone, or for the writer to approve after), best first. Items only the writer can do
    are left out; Studio > Queue shows them."""
    import workqueue as Q
    items = Q.pending(owner=["agent", "agent_then_you"], kinds=a.kind or None, project=a.project or None, limit=a.limit,
                      cfg=c.cfg, sf=c.sf, root=c.root)
    keep = ("id", "kind", "project", "title", "next", "owner", "priority", "tool", "platform", "status", "claimed_by")
    rows = [{k: d.get(k) for k in keep} for d in items]
    lines = [f"{d['id']}: {_cut(d['title'], 70)}; next: {_cut(d['next'], 80)}" + (f"; tool {d['tool']}" if d.get("tool") else "")
             + (f"; held by {d['claimed_by']}" if d.get("claimed_by") else "") for d in rows]
    return ToolResult(ok=True, result={"items": rows, "summary": f"{len(rows)} open items an agent may take" + (": " + " | ".join(lines) if lines else ".")})


def queue_claim(c: Ctx, a: QueueItemArgs) -> ToolResult:
    import workqueue as Q
    try:
        d = Q.claim(a.item_id, agent=holder(c.run_id), cfg=c.cfg, sf=c.sf, root=c.root)
    except Q.QueueError as exc:
        return fail("queue_taken" if isinstance(exc, Q.Taken) else "bad_input", f"{a.item_id}: {exc}")
    return ToolResult(ok=True, result={"item": d, "summary": f"Took {a.item_id} until {str(d.get('lease_until'))[:16]} UTC: {_cut(d.get('title'), 100)}. Next: {_cut(d.get('next'), 160)}"})


def queue_done(c: Ctx, a: QueueItemArgs) -> ToolResult:
    import workqueue as Q
    try:
        d = Q.done(a.item_id, by=holder(c.run_id), note=a.note, cfg=c.cfg, sf=c.sf, root=c.root)
    except Q.QueueError as exc:
        return fail("queue_taken" if isinstance(exc, Q.Taken) else "bad_input", f"{a.item_id}: {exc}")
    return ToolResult(ok=True, result={"item": d, "summary": f"Marked {a.item_id} done." + (f" {d['note']}" if d.get("note") else "")})


# ---------- local: the agent team (core/team) ----------

PLATFORMS = Literal["linkedin", "newsletter", "xthread", "captions"]


class IdeaArgs(_Args):
    topic: str = Field(min_length=3, max_length=400)
    notes: str = Field("", max_length=4000)
    project: Optional[str] = None


class IdeaPostsArgs(IdeaArgs):
    platforms: List[PLATFORMS] = []


class TextArgs(_Args):
    source_path: Optional[str] = None     # a text file in the content folder
    source_text: Optional[str] = None     # or the text itself
    link: Optional[str] = None
    project: Optional[str] = None


class PostsArgs(TextArgs):
    platforms: List[PLATFORMS] = []


class CheckArgs(TextArgs):
    platform: str = ""
    against_path: Optional[str] = None    # the article the text came from; without it QA cannot check the facts


class VideoArgs(TextArgs):
    language: str = "en"
    shorts: int = Field(3, ge=1, le=8)


class ReviseArgs(TextArgs):
    writer: Literal["linkedin", "newsletter", "xthread", "captions", "article"] = "linkedin"   # who writes this kind of text
    against_path: Optional[str] = None    # the article the text came from, so QA checks the facts against it


def own_file(c: "Ctx", path: Optional[str]) -> Optional[pathlib.Path]:
    """A text file Farocast made itself (a team job's draft, a chief run's file), named by its full path, e.g. through
    "$step1.texts[0]". The team reads only the content folder, so such a file is handed on as text."""
    if not path or not pathlib.Path(path).is_absolute():
        return None
    import cf_config
    f, home = pathlib.Path(path).resolve(), pathlib.Path(cf_config.cf_home()).resolve()
    if home not in f.parents or not f.is_file() or f.suffix.lower() not in (".md", ".txt"):
        raise ValueError("choose a text file inside the content folder, or one a team job made")
    return f


def _request(recipe: str, a: BaseModel, c: Optional["Ctx"] = None):
    from team.contracts import JobRequest
    d = a.model_dump()
    f = own_file(c, d.get("source_path")) if c else None
    if f is not None:
        d["source_path"], d["source_text"] = None, f.read_text(encoding="utf-8")
    opts: Dict[str, Any] = {"made_from": str(f)} if f is not None else {}  # the job's title names the draft it came from
    if d.get("platforms"):
        opts["platforms"] = d.pop("platforms")
    d.pop("platforms", None)
    against = d.pop("against_path", None)
    if against:  # the article a text came from: QA checks the facts against it
        from team import orchestrator as O
        g = own_file(c, against) if c else None
        opts["against"] = (g or O._source_file(c.root if c else None, against)).read_text(encoding="utf-8")
    for k in ("platform", "language", "shorts", "writer"):
        if k in d:
            v = d.pop(k)
            if v not in ("", None):
                opts[k] = v
    return JobRequest(recipe=recipe, options=opts, **d)


def _team_check(recipe: str) -> Callable[[Ctx, BaseModel], None]:
    def check(c: Ctx, a: BaseModel) -> None:
        from team import orchestrator as O
        if recipe == "revise" and "/video/" in str(getattr(a, "source_path", "") or ""):
            raise ValueError("video scripts are not repaired by team.revise (their writer is the producer); report QA's findings, "
                             "the writer corrects them in Studio > Agents")
        r = _request(recipe, a, c)
        O.plan(r)  # a plain sentence when something is missing
        if r.source_path:
            O._source_file(c.root, r.source_path)
    return check


def _text_name(task: str) -> Optional[str]:
    """The file a team step's text is written to (orchestrator._write): "check linkedin" -> linkedin, "revise text" -> revise-text."""
    if task == "check video":  # QA said stop on the scripts, and the chief, not seeing it, said all checks passed
        return "video/long-script"
    if task.startswith("check "):
        return re.sub(r"[^a-z0-9]+", "-", task[6:])
    return "revise-text" if task == "revise text" else None


def _finding(p: Dict[str, Any]) -> str:
    return _cut(p.get("what"), 160) + (f' ("{_cut(p.get("quote"), 80)}")' if p.get("quote") else "")


def verdicts(steps, folder: Optional[str]) -> List[Dict[str, Any]]:
    """What QA said on each text of a team job: the verdict, the serious findings first, and the files."""
    out = []
    for x in steps:
        rep = (x.output or {}).get("report") or {}
        name = _text_name(x.task)
        if not rep.get("verdict") or not name:
            continue
        probs = sorted(rep.get("problems") or [], key=lambda p: not p.get("serious"))
        blocked = [str(b) for b in (x.output or {}).get("blocked") or []]   # a video's missing consents stop it too
        out.append({"task": x.task, "platform": ((x.output or {}).get("draft") or {}).get("platform"), "verdict": rep["verdict"],
                    "serious": (blocked + [_finding(p) for p in probs if p.get("serious")])[:5], "other": [_finding(p) for p in probs if not p.get("serious")][:5],
                    "file": str(pathlib.Path(folder) / f"{name}.md") if folder else None,
                    "qa_file": str(pathlib.Path(folder) / ("video/qa.md" if x.task == "check video" else f"{name}-qa.md")) if folder else None})
    return out


def _team_run(recipe: str) -> Callable[[Ctx, BaseModel], ToolResult]:
    def run(c: Ctx, a: BaseModel) -> ToolResult:
        from db.agents import TeamJob, TeamStep
        from team import orchestrator as O, registry
        registry.ensure(c.sf)
        job_id = O.create(c.sf, _request(recipe, a, c), c.root)
        c.on_job(job_id)
        status = O.run(c.sf, c.cfg, job_id, c.root or pathlib.Path("."))
        with c.sf() as s:
            j = s.get(TeamJob, uuid.UUID(job_id))
            steps = s.query(TeamStep).filter_by(job_id=j.id).order_by(TeamStep.n).all()
            rows = [{"task": x.task, "status": x.status, "error": _cut(x.error, 200) or None, "verdict": ((x.output or {}).get("report") or {}).get("verdict")} for x in steps]
            folder, error = j.folder, j.error
        files = sorted(str(f) for f in pathlib.Path(folder).rglob("*") if f.is_file() and "sources" not in f.parts) if folder else []
        qa = verdicts(steps, folder)
        said = "; ".join(f"{q['task']}: {q['verdict']}" + (f" ({len(q['serious'])} serious: {_cut(' / '.join(q['serious']), 300)})" if q["serious"] else "") for q in qa)
        summary = (f"Team job {job_id[:8]} ({recipe}) ended '{status}'. Steps: " + ", ".join(f"{r['task']} {r['status']}" for r in rows)
                   + (f". QA: {said}" if said else "") + (f". Error: {_cut(error, 200)}" if error else "")
                   + (". Files: " + ", ".join(pathlib.Path(f).name for f in files[:10]) if files else ""))
        texts = [q["file"] for q in qa if q["file"] in files] or [f for f in files if f.endswith(".md") and not f.endswith("-qa.md")]
        result = {"job_id": job_id, "status": status, "error": error, "folder": folder, "files": files, "texts": texts, "steps": rows, "qa": qa,
                  "qa_stop": [q["task"] for q in qa if q["verdict"] == "stop"], "summary": summary}
        if status == "needs_you":
            return ToolResult(ok=True, result=result)
        return ToolResult(ok=False, result=result, error_code=f"team_{status}", detail=_cut(error or f"the team job ended '{status}'", 500))
    return run


# ---------- draft and public: listed, never run here ----------

class PublishArgs(_Args):
    what: str = Field(min_length=2, max_length=400)
    platform: str = ""


def _tools() -> Dict[str, Tool]:
    team = ("job_id", "texts", "files", "folder")
    t = [
        Tool("library.search", "search the library of clips, quotes, photos and sources by whole words (private items are left out)", "read",
             LibraryArgs, library_search, label="Search the library", gives=("items",)),
        Tool("web.search", "search papers, preprints, Wikipedia and Hacker News; keeps the results on the topic; saves every answer in the run folder", "read",
             WebArgs, web_search, label="Search the web", gives=("items", "files")),
        Tool("insights.read", "read the numbers of published posts, or the latest advice or posting plan", "read", InsightsArgs, insights_read,
             label="Read the numbers", gives=("posts",)),
        Tool("clips.list", "list clips from the clip log, with permission (only yes may be posted; open: nobody decided yet) and where they were posted", "read", ClipsArgs, clips_list,
             label="List the clips", gives=("clips",)),
        Tool("workspace.find", "find a project (topic folder) and its main article, and post and outline files, by words in their path", "read",
             FindArgs, workspace_find, label="Find files", gives=("main_article", "paths", "projects")),
        Tool("accounts.check", "check whose account the saved keys of a platform open (read only, posts nothing)", "read", AccountArgs, accounts_check,
             label="Check an account", gives=("account",)),
        Tool("browser.status", "is the browser worker up, busy, connected to Chrome (read only, opens nothing)", "read", NoArgs, browser_status,
             label="Check the browser", gives=("busy", "connected")),
        Tool("queue.list", "list the work that is left and an agent may take (not done, not posted, half made), best first", "read",
             QueueListArgs, queue_list, label="Read the work queue", gives=("items",)),
        Tool("queue.claim", "take one queue item by its id before working on it, so no other agent does it too", "local",
             QueueItemArgs, queue_claim, label="Take a queue item", gives=("item",)),
        Tool("queue.done", "mark a queue item this run took as done, with a short note of what was made", "local",
             QueueItemArgs, queue_done, label="Mark a queue item done", gives=("item",)),
        Tool("team.outline", "research an idea and plan the piece: sources, findings, outline, no draft", "local", IdeaArgs,
             label="Research and outline", gives=team),
        Tool("team.article", "research, outline and write a first draft of a long article, checked by QA", "local", IdeaArgs,
             label="Write an article", gives=team),
        Tool("team.article_and_posts", "the article, then posts for the chosen platforms", "local", IdeaPostsArgs,
             label="Write an article and posts", gives=team),
        Tool("team.posts", "write one post per platform from an article file (source_path) or a text, each checked by QA", "local", PostsArgs,
             label="Write posts", gives=team),
        Tool("team.video", "write a long video script and shorts from a text; nothing is rendered", "local", VideoArgs,
             label="Write video scripts", gives=team),
        Tool("team.check", "QA a text by the rules and the writer profile; give against_path (the article it came from) or its facts go unchecked", "local", CheckArgs, label="Check a text", gives=team),
        Tool("team.revise", "QA a text and let its kind of writer repair what QA found, then check it again; for a text QA said stop on", "local",
             ReviseArgs, label="Repair a text", gives=team),
        Tool("publish", "publish, schedule or make something public; only the writer can approve it in Studio", "public", PublishArgs,
             label="Publish"),
        Tool("platform.draft", "put a draft on a platform or upload a private video; the writer approves it in Studio", "draft", PublishArgs,
             label="Draft on a platform"),
    ]
    from videokit.chief_tools import tools as video_tools  # the video producer (core/videokit), offered when videokit is on
    t += video_tools()
    out = {x.name: x for x in t}
    for name, recipe in (("team.outline", "outline"), ("team.article", "article"), ("team.article_and_posts", "article_and_posts"),
                         ("team.posts", "posts"), ("team.video", "video"), ("team.check", "check"), ("team.revise", "revise")):
        out[name].run, out[name].check = _team_run(recipe), _team_check(recipe)
    return out


CATALOGUE: Dict[str, Tool] = _tools()

# Tools that need an optional part: the settings section whose `enabled` must be true for the chief to see them.
NEEDS = {"library.": "library", "clips.": "clips", "team.": "agents", "queue.": "work_queue",
         "video.": "videokit", "audio.": "videokit", "brand.": "videokit", "music.": "videokit"}


def catalogue(cfg: Dict[str, Any]) -> Dict[str, Tool]:
    """The tools the chief may name with these settings: a tool of an optional part that is off is left out."""
    def on(name: str) -> bool:
        sec = next((v for k, v in NEEDS.items() if name.startswith(k)), None)
        return sec is None or bool((cfg.get(sec) or {}).get("enabled"))
    return {k: v for k, v in CATALOGUE.items() if on(k)}


def allowed(tool: Tool, cfg: Dict[str, Any]) -> bool:
    """May this tool run without you? Draft and public never may in this phase, whatever the settings say."""
    ok = set((cfg.get("chief") or {}).get("allowed_risks") or ("read", "local")) & {"read", "local"}
    return tool.run is not None and tool.risk in ok


def _type(f) -> str:
    a = f.annotation
    s = str(a)
    if a is str or "str" in s and "List" not in s and "Literal" not in s:
        return "text"
    if a is int:
        return "number"
    if "List" in s or "list" in s:
        inner = re.findall(r"'([^']+)'", s)
        return "list of " + ("|".join(inner) if inner else "text")
    if "Literal" in s:  # from the values, not the text: an empty choice ('') made the quotes pair up wrongly
        import typing
        return "|".join(str(v) for v in typing.get_args(a) if v != "")
    return "text"


def signature(tool: Tool) -> str:
    """The arguments in a short form a small model reads: {query: text, limit?: number}."""
    parts = [f"{k}{'' if f.is_required() else '?'}: {_type(f)}" for k, f in tool.args.model_fields.items()]
    return "{" + ", ".join(parts) + "}"


def describe(cfg: Dict[str, Any], catalogue: Optional[Dict[str, Tool]] = None) -> str:
    cat = catalogue or CATALOGUE
    return "\n".join(f"- {t.name} {signature(t)}: {t.purpose}" + (f"; gives {', '.join(t.gives)}" if t.gives else "")
                     + ("" if allowed(t, cfg) else " [stops for the writer's approval]") for t in cat.values())


def label(name: str, catalogue: Optional[Dict[str, Tool]] = None) -> str:
    t = (catalogue or CATALOGUE).get(name)
    return (t.label if t and t.label else name.split(".")[-1].replace("_", " ").capitalize()) if name else ""


def plain(text: str, catalogue: Optional[Dict[str, Tool]] = None) -> str:
    """Tool names in a text the writer reads (a report, a question) become their plain labels (no
    "team.posts" in the chat)."""
    cat = catalogue or CATALOGUE
    for name in sorted((n for n in cat if "." in n), key=len, reverse=True):  # "publish" is also a word of plain prose
        text = re.sub(rf"(?<![\w.]){re.escape(name)}(?![\w])", lambda m, n=name: f"'{label(n, cat).lower()}'", text or "")
    return text


def listing(cfg: Dict[str, Any], catalogue: Optional[Dict[str, Tool]] = None) -> List[Dict[str, Any]]:
    cat = catalogue or CATALOGUE
    return [{"name": t.name, "label": label(t.name, cat), "purpose": t.purpose, "risk": t.risk, "args": signature(t), "gives": list(t.gives),
             "runs_without_you": allowed(t, cfg)} for t in cat.values()]


def call(tool: Tool, args: BaseModel, ctx: Ctx) -> ToolResult:
    """Run a checked step. Any exception becomes a failed result with its reason, never a crash of the run."""
    if tool.run is None:
        return fail("needs_approval", f"{tool.name} needs your approval in Studio")
    ctx.folder.mkdir(parents=True, exist_ok=True)
    try:
        got = tool.run(ctx, args)
        return got if isinstance(got, ToolResult) else ToolResult(ok=True, result=got)
    except Exception as exc:
        return fail("tool_error", f"{type(exc).__name__}: {exc}")
