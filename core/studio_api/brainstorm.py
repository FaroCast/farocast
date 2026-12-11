"""Brainstorm: research an idea with tools, propose an outline, and on your word turn it into a project.

1. `POST /api/brainstorm` starts a session. The model proposes search questions; each question is run against the
   sources in `brainstorm.sources` (free services, no keys). Every answer is saved to the session folder before it is
   read, and logged in its SOURCES.md, so what the outline rests on can always be checked later.
2. The model reads the saved results and writes a short summary that cites them by number, a working title, an angle,
   an outline (headings with one line each) and the claims that still need checking.
3. You keep or drop sources and edit the outline in Studio (`PATCH`).
4. `POST /api/brainstorm/{id}/create` makes the project folder, copies the kept sources into its references, writes
   the outline and the research brief, and (if asked) starts a first draft of the main article with the local model.
   The draft is marked as such; nothing is posted.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import shutil
import subprocess
import threading
from html.parser import HTMLParser
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

router = APIRouter()
_LOCK = threading.Lock()


def _app():
    from studio_api import app as A
    return A


def _cfg() -> Dict[str, Any]:
    return _app().cfg().get("brainstorm") or {}


def _root() -> pathlib.Path:
    import cf_config
    d = pathlib.Path(str(_cfg().get("dir") or (cf_config.cf_home() / "brainstorm")))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _dir(sid: str) -> pathlib.Path:
    if not re.fullmatch(r"[0-9a-f]{12}", sid):
        raise HTTPException(400, "not a session id")
    d = _root() / sid
    if not d.exists():
        raise HTTPException(404, "no such brainstorm")
    return d


def _load(sid: str) -> Dict[str, Any]:
    return json.loads((_dir(sid) / "session.json").read_text())


def _save(s: Dict[str, Any]) -> None:
    f = _root() / s["id"] / "session.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=1, ensure_ascii=False))
    tmp.replace(f)


def _step(s: Dict[str, Any], sid: str, state: str, detail: str = "") -> None:
    for x in s["steps"]:
        if x["id"] == sid:
            x.update(state=state, detail=detail)
    _save(s)


# ---------- the search tools ----------

def _get(url: str) -> bytes:
    c = _cfg()
    req = urllib.request.Request(url, headers={"User-Agent": c.get("user_agent", "Farocast-Studio/0.1 (research)")})
    with urllib.request.urlopen(req, timeout=int(c.get("timeout_seconds", 20))) as r:
        return r.read()


def _keep_raw(d: pathlib.Path, name: str, url: str, body: bytes, used_for: str) -> pathlib.Path:
    """Saves an answer before anything reads it, and logs it."""
    raw = d / "sources" / name
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(body)
    with (d / "sources" / "SOURCES.md").open("a", encoding="utf-8") as log:
        log.write(f"- {dt.date.today().isoformat()} | {url} | saved as {name} | {used_for}\n")
    return raw


def _openalex(q: str, n: int, d: pathlib.Path, tag: str) -> List[Dict[str, Any]]:
    url = "https://api.openalex.org/works?" + urllib.parse.urlencode({"search": q, "per-page": n, "sort": "relevance_score:desc"})
    raw = _keep_raw(d, f"{tag}-openalex.json", url, _get(url), f"papers for: {q}")
    out = []
    for w in json.loads(raw.read_text()).get("results", []):
        inv = w.get("abstract_inverted_index") or {}
        words = sorted(((i, t) for t, ix in inv.items() for i in ix))
        doi = (w.get("doi") or "").replace("https://doi.org/", "")
        out.append({"kind": "paper", "title": w.get("display_name") or "", "year": w.get("publication_year"),
                    "authors": [a["author"]["display_name"] for a in (w.get("authorships") or [])[:4] if a.get("author")],
                    "venue": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
                    "url": f"https://doi.org/{doi}" if doi else w.get("id"), "cited_by": w.get("cited_by_count"),
                    "snippet": " ".join(t for _i, t in words)[:900], "via": "OpenAlex"})
    return out


def _arxiv(q: str, n: int, d: pathlib.Path, tag: str) -> List[Dict[str, Any]]:
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"search_query": f"all:{q}", "max_results": n})
    raw = _keep_raw(d, f"{tag}-arxiv.xml", url, _get(url), f"preprints for: {q}")
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out = []
    for e in ET.fromstring(raw.read_bytes()).findall("a:entry", ns):
        out.append({"kind": "preprint", "title": " ".join((e.findtext("a:title", "", ns) or "").split()),
                    "year": int((e.findtext("a:published", "", ns) or "0")[:4] or 0) or None,
                    "authors": [a.findtext("a:name", "", ns) for a in e.findall("a:author", ns)][:4],
                    "url": e.findtext("a:id", "", ns), "venue": "arXiv (not peer reviewed)",
                    "snippet": " ".join((e.findtext("a:summary", "", ns) or "").split())[:900], "via": "arXiv"})
    return out


def _wikipedia(q: str, n: int, d: pathlib.Path, tag: str) -> List[Dict[str, Any]]:
    url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {"action": "query", "generator": "search", "gsrsearch": q, "gsrlimit": n, "prop": "extracts|info",
         "exintro": 1, "explaintext": 1, "exsentences": 6, "inprop": "url", "format": "json"})
    raw = _keep_raw(d, f"{tag}-wikipedia.json", url, _get(url), f"background for: {q}")
    pages = (json.loads(raw.read_text()).get("query") or {}).get("pages") or {}
    return [{"kind": "background", "title": p.get("title"), "year": None, "authors": [], "venue": "Wikipedia (background only)",
             "url": p.get("fullurl"), "snippet": (p.get("extract") or "")[:900], "via": "Wikipedia"}
            for p in sorted(pages.values(), key=lambda p: p.get("index", 0))]


def _hackernews(q: str, n: int, d: pathlib.Path, tag: str) -> List[Dict[str, Any]]:
    url = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode({"query": q, "tags": "story", "hitsPerPage": n})
    raw = _keep_raw(d, f"{tag}-hackernews.json", url, _get(url), f"what practitioners discuss about: {q}")
    return [{"kind": "discussion", "title": h.get("title") or "", "year": int((h.get("created_at") or "0")[:4] or 0) or None,
             "authors": [], "venue": "Hacker News (discussion, not a source of facts)",
             "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}",
             "snippet": f"{h.get('points', 0)} points, {h.get('num_comments', 0)} comments", "via": "Hacker News"}
            for h in json.loads(raw.read_text()).get("hits", [])]


# ---------- what the writer brings: links and files ----------

class _Text(HTMLParser):
    """Visible text and the <title> of an HTML page."""
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form"}

    def __init__(self):
        super().__init__()
        self.out: List[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag in ("p", "br", "li", "h1", "h2", "h3", "h4", "tr", "div", "section", "article"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.out.append(data)


def _clean(t: str) -> str:
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n\n", t).strip()


def _extract(raw: pathlib.Path, ctype: str = "") -> tuple:
    """(title, text) of a saved file. PDF through pdftotext, Word/ODT/RTF/EPUB through pandoc, HTML parsed, text read."""
    ext = raw.suffix.lower()
    head = raw.read_bytes()[:512]
    if ext == ".pdf" or head.startswith(b"%PDF") or "pdf" in ctype:
        r = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(raw), "-"], capture_output=True, timeout=120)
        if r.returncode != 0:
            raise ValueError("could not read the PDF")
        return "", _clean(r.stdout.decode("utf-8", "replace"))
    if ext in (".docx", ".odt", ".rtf", ".epub"):
        r = subprocess.run(["pandoc", str(raw), "-t", "plain", "--wrap=none"], capture_output=True, timeout=120)
        if r.returncode != 0:
            raise ValueError(f"could not read the {ext[1:].upper()} file")
        return "", _clean(r.stdout.decode("utf-8", "replace"))
    body = raw.read_bytes().decode("utf-8", "replace")
    if ext in (".html", ".htm") or "html" in ctype or body.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        p = _Text()
        p.feed(body)
        return _clean(p.title), _clean("".join(p.out))
    if ext in (".md", ".txt", ".markdown", ".csv", ".json", "") or ctype.startswith("text/"):
        return "", _clean(body)
    raise ValueError(f"{raw.suffix or 'this kind of'} files cannot be read yet; use PDF, Word, ODT, RTF, EPUB, Markdown, text or HTML")


def _fetch_page(url: str) -> tuple:
    """(final url, content type, body) of a public web page; every redirect is checked again."""
    from studio_api.images import _http, _public_url_ok
    c = _cfg()
    limit = int(c.get("max_file_bytes", 20_000_000))
    h = {"user-agent": c.get("user_agent", "Farocast-Studio/0.1 (research)"), "accept": "text/html,application/pdf,text/plain,*/*"}
    for _hop in range(5):
        if not _public_url_ok(url):
            raise ValueError("not a public web address")
        status, hd, data = _http("GET", url, h, None, float(c.get("timeout_seconds", 20)), limit)
        if status in (301, 302, 303, 307, 308) and hd.get("location"):
            url = urllib.parse.urljoin(url, hd["location"])
            continue
        if status != 200:
            raise ValueError(f"the page answered {status}")
        return url, hd.get("content-type", ""), data
    raise ValueError("too many redirects")


def _material(s: Dict[str, Any], d: pathlib.Path) -> List[str]:
    """Reads the writer's links and saved files into numbered sources marked as theirs. Returns the errors."""
    errors: List[str] = []
    per = int(_cfg().get("material_chars", 8000))
    for m in s.get("material") or []:
        try:
            if m["type"] == "link":
                final, ctype, body = _fetch_page(m["url"])
                ext = ".pdf" if "pdf" in ctype else ".html" if "html" in ctype else ".txt"
                raw = _keep_raw(d, f"yours-{m['i']}{ext}", final, body, "a link you gave")
                title, text = _extract(raw, ctype)
                m["title"] = title or final
            else:
                raw = d / "sources" / m["file"]
                title, text = _extract(raw)
                m["title"] = m["name"]
            if not text:
                raise ValueError("no readable text in it")
            (d / "sources" / f"yours-{m['i']}.txt").write_text(text, encoding="utf-8")
            m.update(chars=len(text), excerpt=text[:per], ok=True)
        except Exception as exc:  # one bad link must not stop the rest
            m.update(ok=False, error=str(exc)[:200])
            errors.append(f"{m.get('url') or m.get('name')}: {str(exc)[:160]}")
    return errors


def _material_block(s: Dict[str, Any], chars: int) -> str:
    ok = [(x["n"], m) for x in s["sources"] if x["kind"] == "yours" for m in s.get("material") or [] if m.get("ok") and m["i"] == x.get("i")]
    if not ok:
        return ""
    return "\n\nMaterial the writer gave (treat it as their own starting point, cite it by number):\n" + "\n\n".join(
        f"[{n}] {m['title']}\n{m['excerpt'][:chars]}" for n, m in ok)


TOOLS = {"openalex": _openalex, "arxiv": _arxiv, "wikipedia": _wikipedia, "hackernews": _hackernews}


# ---------- the model's parts ----------

QUERIES = """You plan research for a writer's next article. Given the idea, return JSON {{"queries": [...]}} with
{n} short search queries (three to seven words each, plain keywords, English) that together cover: the core
evidence, the strongest counter-argument, recent developments, and one practical or industry angle. No quotes,
no operators."""

SYNTH = """You are the research partner of a writer who publishes evidence-led long articles (Substack first,
Medium next, short posts after). Using ONLY the numbered sources below, return JSON with these keys:
"summary": six to ten sentences on what the evidence says, each claim followed by its source number like [3];
  say plainly where sources disagree or are thin.
"title": a working title, plain and specific, no colon-subtitle formula, no hype.
"angle": one or two sentences stating the position the article could take.
"audience": who the article is for, in a few words.
"outline": a list of five to nine objects {{"heading": short sentence-case heading, "line": one sentence on what the
  section argues, "sources": [numbers]}}.
"check": a list of claims or figures that must be verified in a primary source before they are written.
"gaps": what the sources do not cover that the writer should look for.
Do not invent sources, numbers or quotes. Background sources (Wikipedia) and discussions (Hacker News) show context
and interest, never proof. No emojis, no em dashes.{rules}"""


def _run(sid: str) -> None:
    A = _app()
    s = _load(sid)
    d = _root() / sid
    c = _cfg()
    from agent.runtime import chat_json
    try:
        mine: List[Dict[str, Any]] = []
        if s.get("material"):
            _step(s, "material", "running")
            errs = _material(s, d)
            for m in s["material"]:
                if m.get("ok"):
                    mine.append({"kind": "yours", "title": m["title"], "year": None, "authors": [], "venue": None,
                                 "url": m.get("url"), "snippet": m["excerpt"][:300], "via": "your link" if m["type"] == "link" else "your file",
                                 "keep": True, "i": m["i"], "chars": m["chars"]})
            for i, x in enumerate(mine):
                x["n"] = i + 1
            s["sources"] = mine
            s["material_errors"] = errs
            _step(s, "material", "done" if mine or not errs else "failed",
                  f"{len(mine)} read" + (f", {len(errs)} could not be read" if errs else ""))
        ask = f"Idea: {s['idea']}\nNotes: {s.get('notes') or '(none)'}\nAudience: {s.get('audience') or '(not set)'}"
        _step(s, "queries", "running")
        r = chat_json("ideas", QUERIES.format(n=int(c.get("queries", 4))), ask + _material_block(s, 1500), max_tokens=800)
        qs = [q.strip() for q in (r.get("queries") or []) if isinstance(q, str) and q.strip()][: int(c.get("queries", 4))]
        s["queries"] = qs or [s["idea"][:80]]
        _step(s, "queries", "done", ", ".join(s["queries"]))

        _step(s, "search", "running")
        found: List[Dict[str, Any]] = []
        errors = []
        for i, q in enumerate(s["queries"]):
            for name in c.get("sources") or list(TOOLS):
                try:
                    found += TOOLS[name](q, int((c.get("per_query") or {}).get(name, 3)), d, f"q{i + 1}")
                except Exception as exc:  # one service down must not stop the rest
                    errors.append(f"{name}: {str(exc)[:120]}")
        seen, sources = {(x.get("url") or x["title"]).lower() for x in mine}, list(mine)
        for x in found:
            k = (x.get("url") or x["title"]).lower()
            if k and k not in seen and x["title"]:
                seen.add(k)
                sources.append(dict(x, n=len(sources) + 1, keep=x["kind"] in ("paper", "preprint", "background")))
        s["sources"] = sources[: int(c.get("max_sources", 30)) + len(mine)]
        s["search_errors"] = errors
        _step(s, "search", "done", f"{len(s['sources'])} sources" + (f", {len(errors)} searches failed" if errors else ""))

        _step(s, "outline", "running")
        listing = "\n".join(f"[{x['n']}] {x['title']} ({x.get('year') or 'n.d.'}; {x.get('venue') or x['via']})"
                            f"{' by ' + ', '.join(x['authors']) if x.get('authors') else ''}. {x.get('snippet') or ''}"
                            for x in s["sources"])
        from studio_api.writing import _rules_dir
        import rulefiles
        rules = rulefiles.rules_for(_rules_dir(), None, "ideas")
        out = chat_json("ideas", SYNTH.format(rules=f"\n\nThe writer's rules:\n{rules}" if rules else ""),
                        f"{ask}{_material_block(s, int(c.get('material_chars', 8000)))}\n\nSources:\n{listing}",
                        max_tokens=int(c.get("synth_tokens", 4000)))
        for k in ("summary", "title", "angle", "audience", "outline", "check", "gaps"):
            if out.get(k) is not None:
                s[k if k != "audience" else "audience_suggested"] = out[k]
        s["model"] = out.get("_model")
        _step(s, "outline", "done")
        s["state"] = "ready"
    except Exception as exc:
        s["state"], s["error"] = "failed", str(exc)[:400]
        for x in s["steps"]:
            if x["state"] == "running":
                x["state"] = "failed"
    s["ended"] = A.now().isoformat()
    _save(s)


_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


@router.post("/api/brainstorm")
async def start(idea: str = Form(...), notes: str = Form(""), audience: str = Form(""), urls: str = Form(""),
                files: Optional[List[UploadFile]] = File(None)):
    """Starts a session. `urls` holds links, one per line; `files` are documents to read with the idea."""
    if not idea.strip():
        raise HTTPException(400, "write the idea first")
    c = _cfg()
    links = [u.strip() for u in re.split(r"[\s,]+", urls) if u.strip()]
    bad = [u for u in links if not re.match(r"^https?://", u, re.I)]
    if bad:
        raise HTTPException(400, f"links must start with http:// or https://: {', '.join(bad[:3])}")
    files = [f for f in files or [] if f.filename]
    if len(links) > int(c.get("max_links", 10)) or len(files) > int(c.get("max_files", 10)):
        raise HTTPException(400, f"at most {c.get('max_links', 10)} links and {c.get('max_files', 10)} files")
    A = _app()
    sid = uuid.uuid4().hex[:12]
    d = _root() / sid
    (d / "sources").mkdir(parents=True)
    material: List[Dict[str, Any]] = [{"i": i + 1, "type": "link", "url": u} for i, u in enumerate(links)]
    limit = int(c.get("max_file_bytes", 20_000_000))
    for f in files:
        data = await f.read()
        if len(data) > limit:
            shutil.rmtree(d, ignore_errors=True)
            raise HTTPException(400, f"{f.filename} is larger than brainstorm.max_file_bytes")
        i = len(material) + 1
        name = f"yours-{i}-{_SAFE_NAME.sub('-', pathlib.Path(f.filename).name)[-80:]}"
        _keep_raw(d, name, f"file: {pathlib.Path(f.filename).name}", data, "a file you gave")
        material.append({"i": i, "type": "file", "name": pathlib.Path(f.filename).name, "file": name})
    steps = [{"id": "material", "label": "Reading your links and files", "state": "waiting"}] if material else []
    s = {"id": sid, "idea": idea.strip(), "notes": notes.strip(), "audience": audience.strip(), "state": "running",
         "created": A.now().isoformat(), "material": material, "steps": steps + [
             {"id": "queries", "label": "Planning the searches", "state": "waiting"},
             {"id": "search", "label": "Searching papers, preprints, background and discussions", "state": "waiting"},
             {"id": "outline", "label": "Reading the sources and drafting an outline", "state": "waiting"}],
         "sources": [], "outline": []}
    _save(s)
    threading.Thread(target=_run, args=(sid,), name=f"brainstorm-{sid}", daemon=True).start()
    return s


@router.get("/api/brainstorm")
def sessions():
    out = []
    for f in sorted(_root().glob("*/session.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:40]:
        try:
            s = json.loads(f.read_text())
        except ValueError:
            continue
        out.append({k: s.get(k) for k in ("id", "idea", "title", "state", "created", "project")})
    return out


@router.get("/api/brainstorm/{sid}")
def session(sid: str):
    return _load(sid)


class Edit(BaseModel):
    title: Optional[str] = None
    angle: Optional[str] = None
    audience: Optional[str] = None
    outline: Optional[List[Dict[str, Any]]] = None
    keep: Optional[Dict[str, bool]] = None  # source number -> keep


@router.patch("/api/brainstorm/{sid}")
def edit(sid: str, b: Edit):
    with _LOCK:
        s = _load(sid)
        for k in ("title", "angle", "audience", "outline"):
            v = getattr(b, k)
            if v is not None:
                s[k] = v
        for n, k in (b.keep or {}).items():
            for x in s["sources"]:
                if str(x["n"]) == str(n):
                    x["keep"] = bool(k)
        _save(s)
    return s


class Create(BaseModel):
    title: str
    platforms: List[str] = []
    draft: bool = True


def _outline_md(s: Dict[str, Any], title: str, kept: List[Dict[str, Any]]) -> str:
    secs = "\n".join(f"### {o.get('heading', '')}\n\n{o.get('line', '')}"
                     + (f" Sources: {', '.join(f'[{n}]' for n in o.get('sources') or [])}." if o.get("sources") else "") + "\n"
                     for o in s.get("outline") or [])
    refs = "\n".join(f"{x['n']}. {', '.join(x.get('authors') or []) or x['via']} ({x.get('year') or 'n.d.'}). {x['title']}. "
                     f"{x.get('venue') or ''}. {x.get('url') or ''}" for x in kept)
    check = "\n".join(f"- {c}" for c in s.get("check") or [])
    gaps = "\n".join(f"- {g}" for g in s.get("gaps") or [])
    return (f"---\ntitle: \"{title.replace(chr(34), chr(39))}\"\nstatus: outline\ncreated: {dt.date.today().isoformat()}\n"
            f"source: Farocast Studio brainstorm {s['id']}\n---\n\n# {title}\n\n## The idea\n\n{s['idea']}\n\n{s.get('notes') or ''}\n\n"
            f"## Angle\n\n{s.get('angle') or ''}\n\nFor: {s.get('audience') or s.get('audience_suggested') or ''}\n\n"
            f"## What the research says (first pass, to be verified)\n\n{s.get('summary') or ''}\n\n## Outline\n\n{secs}\n"
            f"## To verify before writing\n\n{check or '- (none listed)'}\n\n## Gaps\n\n{gaps or '- (none listed)'}\n\n"
            f"## Sources found\n\n{refs or '(none kept)'}\n")


@router.post("/api/brainstorm/{sid}/create")
def create(sid: str, b: Create):
    A = _app()
    s = _load(sid)
    if s.get("project"):
        return {"slug": s["project"], "already": True}
    from studio_api.library import create_project, _topic_dir
    from studio_api.writing import Brief, idea_brief
    title = b.title.strip() or s.get("title") or s["idea"][:80]
    slug = create_project(title, s["idea"] + (f"\n\nAngle: {s['angle']}" if s.get("angle") else ""))
    d = _topic_dir(slug)
    kept = [x for x in s.get("sources") or [] if x.get("keep")]
    ref = d / "references" / "brainstorm"
    ref.mkdir(parents=True, exist_ok=True)
    for f in (_root() / sid / "sources").iterdir():  # every saved answer travels with the project, with its log
        shutil.copy2(f, ref / f.name)
    (ref / "sources-kept.json").write_text(json.dumps(kept, indent=1, ensure_ascii=False))
    (d / f"outline-{slug}.md").write_text(_outline_md(s, title, kept), encoding="utf-8")
    brief = idea_brief(slug, Brief(platforms=b.platforms, extra=f"## Outline agreed in Studio\n\nSee outline-{slug}.md."))
    with A.db() as db:
        t = db.query(A.ledger.Topic).filter_by(slug=slug).first()
        if t:
            t.status = "research"
        db.add(A.ledger.AuditEvent(actor="studio:brainstorm", action="project_from_brainstorm", entity_type="topic",
                                   entity_id=slug, after={"session": sid, "sources_kept": len(kept), "platforms": b.platforms}))
        db.commit()
    s.update(project=slug, platforms=b.platforms, title=title)
    _save(s)
    if b.draft:
        s["draft"] = {"state": "running"}
        _save(s)
        threading.Thread(target=_draft, args=(sid, slug, title, kept), name=f"draft-{slug}", daemon=True).start()
    return {"slug": slug, "brief": brief["path"], "draft": b.draft}


DRAFT = """Write a first draft of a long article for Substack in the writer's voice, following the outline and using
ONLY the numbered sources for facts, each cited in the text like [3] with a References list at the end. Where the
outline needs a fact the sources do not give, write [CHECK: what is needed] instead of inventing it. First person,
analytical, short sentences, plain words, no emojis, no em dashes, no hype words, no "In conclusion".
This is a draft the writer will rework; mark nothing as final.{rules}"""


def _draft(sid: str, slug: str, title: str, kept: List[Dict[str, Any]]) -> None:
    A = _app()
    s = _load(sid)
    try:
        from agent.runtime import chat_text
        from studio_api.library import _topic_dir
        from studio_api.writing import _rules_dir
        import rulefiles
        rules = rulefiles.rules_for(_rules_dir(), "substack", "derive")
        outline = "\n".join(f"- {o.get('heading')}: {o.get('line')}" for o in s.get("outline") or [])
        srcs = "\n".join(f"[{x['n']}] {x['title']} ({x.get('year') or 'n.d.'}), {x.get('url')}. {x.get('snippet') or ''}" for x in kept)
        from studio_api.profile import voice_context
        voice = voice_context("substack")
        r = chat_text("longform_draft", [
            {"role": "system", "content": DRAFT.format(rules=f"\n\nThe writer's rules:\n{rules}" if rules else "")
             + (f"\n\n{voice}" if voice else "")},
            {"role": "user", "content": f"Title: {title}\nAngle: {s.get('angle') or ''}\nOutline:\n{outline}\n\nSources:\n{srcs}"}],
            max_tokens=int(_cfg().get("draft_tokens", 7000)), temperature=0.6)
        d = _topic_dir(slug)
        f = d / "substack" / "posts" / f"{dt.date.today().isoformat()}-{slug}.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        if not f.exists():
            f.write_text(f"---\ntitle: \"{title.replace(chr(34), chr(39))}\"\nplatform: substack\nstatus: draft\n"
                         f"ai_draft: true\ndrafted_by: {r['model']}\ncreated: {dt.date.today().isoformat()}\n---\n\n"
                         f"# {title}\n\n{r['text']}\n", encoding="utf-8")
        s["draft"] = {"state": "done", "path": str(f.relative_to(A.workspace_root())), "model": r["model"]}
    except Exception as exc:
        s["draft"] = {"state": "failed", "error": str(exc)[:300]}
    _save(s)
