"""Library: every topic folder in the content folder is a project (research, images, videos, one post per platform).

`scan` reads the folder as it is, so everything shows in Studio whether or not it was ever imported. `audit` turns
that reading into statuses on the ledger (topics, items, publications) and records every change, so the ledger
follows the folder. The layout rules (which fields hold links, which folders are topics) live in settings.layout.
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import hashlib
import json
import mimetypes
import pathlib
import re
import threading
from typing import Any, Dict, List, Optional

import yaml
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

router = APIRouter()
_FRONT = re.compile(r"\A---\n(.*?)\n---\n?", re.S)
_BOLD = re.compile(r"^\*\*([^*:]{2,40}):\*\*\s*(.+?)\s*$", re.M)
# Older files carry their details in the first lines in one of three styles: "**Label:** value", "**Label**: value"
# or a plain "Label: value".
_HEADLINE = re.compile(r"^(?:\*\*([^*:\n]{2,40}):\*\*|\*\*([^*:\n]{2,40})\*\*:|([A-Z][\w ]{1,30}):)[ \t]*(\S.*?)\s*$")


def _key(k: str) -> str:
    return re.sub(r"[\s_-]+", "_", str(k).strip().lower())


def header_lines(text: str, top: int = 15) -> List[tuple]:
    """(line index, label, value, style) for the detail lines at the top of a file without front matter."""
    out = []
    for i, ln in enumerate(text.splitlines()[:top]):
        m = _HEADLINE.match(ln.strip())
        if m:
            style = "bold_in" if m.group(1) else ("bold_out" if m.group(2) else "plain")
            out.append((i, (m.group(1) or m.group(2) or m.group(3)).strip(), m.group(4), style))
    return out
_URL = re.compile(r"https?://\S+")
# A link written without its scheme ("linkedin.com/pulse/...") on a known platform host.
_BARE = re.compile(r"(?<![\w/.])((?:www\.)?(?:[\w-]+\.)?(?:linkedin\.com|medium\.com|substack\.com|x\.com|twitter\.com)/\S+)")
IMG = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
VID = {".mp4", ".mov", ".webm", ".mkv"}
TEXT = {".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".bib", ".html", ".tex"}
_AUDIT_LOCK = threading.Lock()


def _app():
    from studio_api import app as A  # noqa: WPS433 (app.py imports this module)
    return A


def _layout(c) -> Dict[str, Any]:
    return c.get("layout") or {}


def _head(text: str):
    """Front matter, else the bold "**Label:** value" lines older files use at the top."""
    m = _FRONT.match(text)
    if m:
        try:
            h = yaml.safe_load(m.group(1))
            if isinstance(h, dict):
                return {str(k): v for k, v in h.items()}, text[m.end():], True
        except yaml.YAMLError:
            # Hand-edited front matter that is not valid YAML (quotes inside quotes): read it line by line.
            h = {k.strip(): v.strip().strip('"\'') for k, v in re.findall(r"^([A-Za-z_][\w -]{0,40}):[ \t]*(.+)$", m.group(1), re.M)}
            return h, text[m.end():], True
    return {lab: val for _i, lab, val, _st in header_lines(text)}, text, False


def _url(v: Any) -> Optional[str]:
    m = _URL.search(str(v or ""))
    if m:
        return m.group(0).rstrip(").,`")
    m = _BARE.search(str(v or ""))
    return ("https://" + m.group(1).rstrip(").,`")) if m else None


def _platform(rel_folder: str, c) -> str:
    maps = _layout(c).get("platform_folders") or {}
    if rel_folder in maps:
        return maps[rel_folder]
    first = rel_folder.split("/")[0]
    return maps.get(first, first)


def _is_topic(d: pathlib.Path, c) -> bool:
    lay = _layout(c)
    if d.name.startswith(".") or d.name in (lay.get("exclude") or []):
        return False
    names = [p.name for p in d.iterdir()]
    return any(fnmatch.fnmatch(n, m) for n in names for m in (lay.get("topic_markers") or []))


def _child_projects(d: pathlib.Path, c) -> List[pathlib.Path]:
    """Folders inside a project that are projects themselves (a hub such as a podcast series with one folder per episode)."""
    lay = _layout(c)
    skip = {k.split("/")[0] for k in (lay.get("platform_folders") or {})} | {m for m in (lay.get("topic_markers") or []) if "*" not in m}
    skip |= set(lay.get("exclude") or [])
    return [x for x in sorted(d.iterdir()) if x.is_dir() and x.name not in skip and _is_topic(x, c)]


def project_dirs(c) -> List[tuple]:
    """(folder, parent slug or None) for every project, hubs first, then their sub-projects."""
    root = _app().workspace_root(c)
    out = []
    for d in sorted(root.iterdir()):
        if d.is_dir() and _is_topic(d, c):
            out.append((d, None))
            out += [(x, d.name) for x in _child_projects(d, c)]
    return out


def _files(d: pathlib.Path, exts) -> List[pathlib.Path]:
    return sorted(p for p in d.rglob("*") if p.is_file() and p.suffix.lower() in exts) if d.exists() else []


_META_LINE = re.compile(r"[\w ]{0,30}?\b(url|links? to|link|canonical|date|proof|screenshot|image|status|platform|published|note|"
                        r"author|by|tags|subtitle|word count|reading time|source)\s*:", re.I)


def _title_of(body: str) -> Optional[str]:
    """The heading the post opens with, or for a post that opens with text (a feed post, a thread) its first words.

    A heading further down (a note such as "# Separate single tweet") is not the title.
    """
    for line in body.splitlines():
        m = re.match(r"#\s+(.+)$", line)
        if m:
            return m.group(1).strip()
        t = re.sub(r"[*_`>#]|!?\[([^\]]*)\]\([^)]*\)", r"\1", line).strip()
        if _META_LINE.match(t):  # "URL: ...", "Publication date: ..." above the heading of an imported post
            continue
        if len(t) >= 12 and not t.startswith(("<!--", "---", "|")) and not re.fullmatch(r"\d+/\d*\s*", t):
            t = re.sub(r"^\d+/\d*\s+", "", t)  # "1/7 " in a thread
            return t if len(t) <= 90 else t[:87].rsplit(" ", 1)[0] + "..."
    return None


def read_post(f: pathlib.Path, topic_dir: pathlib.Path, c) -> Dict[str, Any]:
    lay = _layout(c)
    text = f.read_text(encoding="utf-8", errors="replace")
    head, body, has_front = _head(text)
    plat_dir = f.parent.parent  # <topic>/<platform>[/<sub>]/posts/<file>
    platform = _platform(str(plat_dir.relative_to(topic_dir)), c)
    own = None
    keyed = {_key(k): v for k, v in head.items()}
    hosts = (lay.get("platform_hosts") or {}).get(platform, [])
    for k in (lay.get("url_keys") or {}).get(platform, []) + ["canonical_url"]:
        u = _url(keyed.get(_key(k)))
        # a canonical link counts as this post's own only when it points at this platform
        if u and (_key(k) != "canonical_url" or not hosts or any(h in u for h in hosts)):
            own = u
            break
    if not own:  # a bare "URL:" line counts when it points at this platform
        for k in lay.get("generic_url_keys") or []:
            u = _url(keyed.get(_key(k)))
            if u and any(h in u for h in hosts):
                own = u
                break
    status_raw = str(keyed.get("status") or ("published" if re.search(r"^\s*PUBLISHED\s*$", text[:400], re.M) else "")).strip()
    live = bool(own) or any(status_raw.lower().startswith(s) for s in (lay.get("live_status") or []))
    links = {_key(k): _url(v) for k, v in head.items() if _key(k).endswith("url") and _url(v) and _url(v) != own}
    date = keyed.get("published_date") or keyed.get("publication_date") or keyed.get("date")
    pdfs = _files(plat_dir / "pdf", {".pdf"})
    images = _files(plat_dir / "images", IMG)
    stem = f.stem
    issues, notes = [], []
    if live and not own:
        issues.append("marked live but no link to the live post is recorded")
    if not has_front:
        notes.append("no front matter; status and links read from the bold lines at the top")
    if live and platform in (lay.get("archive_platforms") or []):
        if not pdfs:
            issues.append("live but no PDF of the published page in pdf/")
        if not images:
            issues.append("live but no images extracted to images/")
    if own:
        issues += missing_mirrors(platform, links, c)
    issues += missing_pair(platform, keyed, links, c)
    return {"path": str(f.relative_to(_app().workspace_root(c))), "file": f.name, "platform": platform,
            "title": keyed.get("title") or _title_of(body) or stem, "status": "live" if live else (status_raw.lower() or "draft"),
            "status_note": status_raw, "live": live, "url": own, "links": links, "date": str(date)[:10] if date else stem[:10],
            "words": len(body.split()), "has_front_matter": has_front, "pdfs": [str(p.relative_to(topic_dir)) for p in pdfs],
            "images": len(images), "issues": issues, "notes": notes, "sha": hashlib.sha256(text.encode()).hexdigest()}


def is_paid(keyed: Dict[str, Any], c) -> bool:
    """A post whose front matter marks it as paid (paid_pairs.paid_keys holding one of paid_values)."""
    pp = c.get("paid_pairs") or {}
    vals = {str(v).strip().lower() for v in pp.get("paid_values") or []}
    for k in pp.get("paid_keys") or []:
        v = keyed.get(_key(k))
        if v is not None and str(v).strip().lower() in vals:
            return True
    return False


def missing_pair(platform: str, keyed: Dict[str, Any], links: Dict[str, str], c) -> List[str]:
    """A paid post on a paired platform (a paid Substack post, say) with no copy recorded on its partner (Patreon).
    scan_topic drops the issue when the project holds a post on the partner platform. Nothing is paired by default."""
    pp = c.get("paid_pairs") or {}
    partner = (pp.get("pairs") or {}).get(platform)
    if pp.get("check", "warn") == "off" or not partner or not is_paid(keyed, c):
        return []
    keys = (_layout(c).get("url_keys") or {}).get(partner) or [f"{partner}_url"]
    if any(links.get(_key(k)) for k in keys):
        return []
    return [f"paid on {platform} but no {partner} copy planned ({keys[0]}, or a {partner} post in this project)"]


def missing_mirrors(platform: str, links: Dict[str, str], c) -> List[str]:
    """Issues for a video live on a source platform whose copy on a required mirror has no link in the same file's
    front matter (video_mirrors in the settings; nothing is required by default)."""
    vm = c.get("video_mirrors") or {}
    if vm.get("check", "warn") == "off" or platform not in (vm.get("source") or []):
        return []
    keys = _layout(c).get("url_keys") or {}
    out = []
    for m in vm.get("required") or []:
        if not any(links.get(_key(k)) for k in keys.get(m, [f"{m}_url"])):
            out.append(f"live on {platform} but no {m} copy recorded ({(keys.get(m) or [m + '_url'])[0]})")
    return out


def mirror_links(posts: List[Dict], c) -> List[tuple]:
    """(platform, url) for article copies recorded in another article's file, e.g. substack_url in a Medium post
    when the project has no Substack file of its own."""
    lay = _layout(c)
    arts = lay.get("archive_platforms") or []
    keys = lay.get("url_keys") or {}
    have = {p["platform"] for p in posts}
    out = []
    for p in posts:
        if p["platform"] not in arts:
            continue
        for plat in arts:
            if plat == p["platform"] or plat in have:
                continue
            hosts = (lay.get("platform_hosts") or {}).get(plat, [])
            for k in keys.get(plat, []):
                u = p["links"].get(_key(k))
                # only a link that points at that platform: a Medium canonical_url is not a Substack copy
                if u and (not hosts or any(h in u for h in hosts)):
                    out.append((plat, u))
                    break
    return out


def stage_of(posts: List[Dict], research: int) -> str:
    if not posts:
        return "research" if research else "idea"
    live = [p for p in posts if p["live"]]
    if not live:
        return "drafting"
    if len(live) < len(posts):
        return "partly live"
    return "complete" if not any(p["issues"] for p in live) else "live"


def is_slug(t: Optional[str]) -> bool:
    return bool(t) and bool(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)+", t.strip()))


def post_title(text: Optional[str]) -> Optional[str]:
    """A title for a post typed in Studio: its opening words."""
    return _title_of(text or "")


def _placeholder(title: Optional[str], file: str) -> bool:
    """True when a stored post title is only its file name, a dated slug or a link, not a title a person wrote."""
    if not title:
        return True
    t = title.strip()
    return (t == pathlib.Path(file).stem or t.startswith(("http://", "https://")) or bool(_META_LINE.match(t))
            or bool(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)+", t)))  # a slug, dated or not; a title a person wrote has spaces


def _reldir(d: pathlib.Path, c: Dict[str, Any]) -> str:
    """The project folder relative to the workspace root (sub-projects sit inside their hub)."""
    try:
        return str(d.resolve().relative_to(_app().workspace_root(c).resolve()))
    except (ValueError, Exception):
        return d.name


def scan_topic(d: pathlib.Path, c, full: bool = False, parent: Optional[str] = None) -> Dict[str, Any]:
    kids = _child_projects(d, c)
    own = lambda p: not any(p.is_relative_to(k) for k in kids)  # noqa: E731  (a sub-project's files are its own)
    posts = [read_post(f, d, c) for f in sorted(d.glob("**/posts/*.md")) if own(f)]
    partners = {p["platform"] for p in posts}
    for p in posts:  # a paid post's partner copy may be its own file in this project (a Patreon post)
        p["issues"] = [i for i in p["issues"] if not any(i.startswith(f"paid on {p['platform']} but no {q} copy") for q in partners)]
    ref = d / "references"
    research = [p for p in ref.rglob("*") if p.is_file()] if ref.exists() else []
    images = [p for p in _files(d, IMG) if own(p)]
    videos = [p for p in _files(d, VID) if own(p)]
    outline = next(iter(sorted(d.glob("outline-*.md"))), None)
    title = None
    if outline:
        title = _title_of(outline.read_text(encoding="utf-8", errors="replace"))
    lead = next((p for p in posts if p["platform"] == "substack"), None) or next((p for p in posts if p["platform"] == "medium"), None)
    title = (lead or {}).get("title") or title or d.name.replace("-", " ")
    title = re.sub(r"^(outline|topic)\s*[:\-]\s*", "", str(title), flags=re.I)
    platforms: Dict[str, Dict[str, Any]] = {}
    for p in posts:
        e = platforms.setdefault(p["platform"], {"posts": 0, "live": 0, "urls": []})
        e["posts"] += 1
        e["live"] += int(p["live"])
        if p["url"]:
            e["urls"].append(p["url"])
    for plat, key in mirror_links(posts, c):  # a Substack or newsletter copy recorded in the article's own file
        e = platforms.setdefault(plat, {"posts": 0, "live": 0, "urls": []})
        if key not in e["urls"]:
            e["urls"].append(key)
            e["posts"] += 1
            e["live"] += 1
            e["copies"] = e.get("copies", 0) + 1
    dates = sorted([p["date"] for p in posts if p["date"] and re.match(r"\d{4}-\d{2}-\d{2}", p["date"])])
    issues = [f'{p["platform"]}: {i}' for p in posts for i in p["issues"]]
    out = {"slug": d.name, "title": title, "stage": stage_of(posts, len(research)), "platforms": platforms,
           "counts": {"posts": len(posts), "live": sum(p["live"] for p in posts), "research": len(research),
                      "images": len(images), "videos": len(videos),
                      "pdfs": sum(1 for p in d.rglob("*.pdf") if "references" not in p.parts and own(p))},
           "first_date": dates[0] if dates else None, "last_date": dates[-1] if dates else None,
           "issues": issues, "has_outline": bool(outline), "parent": parent, "children": [k.name for k in kids],
           "dir": _reldir(d, c)}
    if full:
        rel = lambda p: str(p.relative_to(d))  # noqa: E731
        out.update({
            "posts": posts, "outline": rel(outline) if outline else None,
            "research": [{"path": rel(p), "kind": p.parent.name if p.parent != ref else "references", "size": p.stat().st_size,
                          "text": p.suffix.lower() in TEXT} for p in sorted(research)],
            "images": [{"path": rel(p), "where": rel(p.parent)} for p in images],
            "videos": [{"path": rel(p), "size": p.stat().st_size} for p in videos],
        })
    return out


def scan(c) -> List[Dict[str, Any]]:
    return [scan_topic(d, c, parent=par) for d, par in project_dirs(c)]


def _topic_dir(slug: str) -> pathlib.Path:
    for d, _par in project_dirs(_app().cfg()):
        if d.name == slug:
            return d
    raise HTTPException(404, "no project folder with that name")


# ---------- endpoints ----------

@router.get("/api/library")
def library():
    A = _app()
    c = A.cfg()
    items = scan(c)
    with A.db() as s:
        ideas = s.query(A.ledger.Topic).filter(A.ledger.Topic.status.in_(["idea", "outline"])).all()
        have = {i["slug"] for i in items}
        for t in ideas:  # ideas saved in Studio before their folder exists
            if t.slug not in have:
                items.append({"slug": t.slug, "title": t.title or t.slug, "stage": "idea", "platforms": {},
                              "counts": {"posts": 0, "live": 0, "research": 0, "images": 0, "videos": 0, "pdfs": 0},
                              "first_date": None, "last_date": None, "issues": ["no folder yet"], "has_outline": False,
                              "folder": False})
    last = _last_audit(c)
    return {"projects": items, "audit": last}


@router.get("/api/library/{slug}")
def project(slug: str):
    A = _app()
    d = _topic_dir(slug)
    par = d.parent.name if d.parent != A.workspace_root().resolve() and d.parent != A.workspace_root() else None
    out = scan_topic(d, A.cfg(), full=True, parent=par)
    with A.db() as s:
        t = s.query(A.ledger.Topic).filter_by(slug=slug).first()
        out["notes"] = t.notes if t else None
    from studio_api.hub import project_platforms
    out["want"] = project_platforms(A.cfg())
    return out


@router.get("/api/library/{slug}/file")
def project_file(slug: str, path: str, raw: bool = False):
    d = _topic_dir(slug)
    f = (d / path).resolve()
    if d not in f.parents or not f.is_file():
        raise HTTPException(404, "no such file in this project")
    if raw or f.suffix.lower() not in TEXT:
        return FileResponse(f, media_type=mimetypes.guess_type(f.name)[0] or "application/octet-stream")
    if f.stat().st_size > 2_000_000:
        raise HTTPException(413, "file too large to show; open it from the folder")
    return {"path": path, "text": f.read_text(encoding="utf-8", errors="replace")}


class NewProject(BaseModel):
    title: str
    notes: str = ""


def create_project(title: str, notes: str = "") -> str:
    """A new project folder with every platform's posts, images, videos and pdf folders, references and an outline."""
    A = _app()
    c = A.cfg()
    np = _layout(c).get("new_project") or {}
    slug = re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", title.lower())).strip("-")[:80] or "idea"
    root = A.workspace_root()
    d = root / slug
    for p in np.get("platforms") or []:
        for sub in np.get("platform_subfolders") or []:
            (d / p / sub).mkdir(parents=True, exist_ok=True)
    for sub in np.get("shared") or []:
        (d / sub).mkdir(parents=True, exist_ok=True)
    for empty in d.rglob("*"):
        if empty.is_dir() and not any(empty.iterdir()):
            (empty / ".gitkeep").touch()
    outline = d / f"outline-{slug}.md"
    if not outline.exists():
        outline.write_text(f"# {title}\n\nStatus: idea, created {dt.date.today().isoformat()} in Farocast Studio.\n\n"
                           f"## The idea\n\n{notes or '(notes to come)'}\n\n## Angle and argument\n\n## Sources to check\n\n"
                           f"## Platform plan\n", encoding="utf-8")
    with A.db() as s:
        t = s.query(A.ledger.Topic).filter_by(slug=slug).first()
        if t is None:
            t = A.ledger.Topic(slug=slug, title=title, status="idea")
            s.add(t)
        if notes:
            t.notes = notes
        s.add(A.ledger.AuditEvent(actor="studio", action="project_created", entity_type="topic", entity_id=slug,
                                  after={"folder": str(d)}))
        s.commit()
    return slug


@router.post("/api/library")
def new_project(body: NewProject):
    if not body.title.strip():
        raise HTTPException(400, "give the project a title")
    return {"slug": create_project(body.title.strip(), body.notes)}


# ---------- audit: the folder decides, the ledger follows ----------

def _audit_dir(c) -> pathlib.Path:
    p = pathlib.Path(c["storage"]["backups_dir"]).expanduser().parent / "audit"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _last_audit(c) -> Optional[Dict[str, Any]]:
    f = _audit_dir(c) / "library-latest.json"
    if not f.exists():
        return None
    d = json.loads(f.read_text())
    return {k: d[k] for k in ("at", "projects", "changes", "issues", "by_stage") if k in d}


def _record(s, L, item, platform, url, date, pdf, changes, slug):
    """One Publication per live link; a date found later fills one that had none."""
    when = None
    if re.match(r"\d{4}-\d{2}-\d{2}$", date or ""):
        when = dt.datetime.fromisoformat(date).replace(tzinfo=dt.timezone.utc)
    # the same post can be written with or without a trailing slash or a tracking query: match on the bare link
    from .sync import _canon
    pub = next((q for q in s.query(L.Publication).filter_by(platform=platform).all() if _canon(q.url) == _canon(url)), None)
    if pub is None:
        s.add(L.Publication(content_item_id=item.id, platform=platform, url=url, published_at=when, pdf_path=pdf))
        s.flush()
        changes.append({"project": slug, "what": "link recorded", "to": url})
    elif pub.published_at is None and when is not None:
        pub.published_at = when


def run_audit(actor: str = "studio:audit") -> Dict[str, Any]:
    """Scan every project, bring topics, items and publications in the ledger in line, and record what changed."""
    if not _AUDIT_LOCK.acquire(blocking=False):
        raise HTTPException(409, "an audit is already running")
    try:
        A = _app()
        c = A.cfg()
        L = A.ledger
        root = A.workspace_root(c)
        changes: List[Dict[str, Any]] = []
        projects = []
        with A.db() as s:
            for d, par in project_dirs(c):
                p = scan_topic(d, c, full=True, parent=par)
                projects.append(p)
                t = s.query(L.Topic).filter_by(slug=p["slug"]).first()
                if t is None:
                    t = L.Topic(slug=p["slug"], title=p["title"], status=p["stage"])
                    s.add(t)
                    s.flush()
                    changes.append({"project": p["slug"], "what": "added to the library", "to": p["stage"]})
                if p["title"] and (not t.title or t.title == t.slug):  # topics imported without a title get the project's
                    t.title = p["title"][:500]
                if t.status != p["stage"]:
                    changes.append({"project": p["slug"], "what": "stage", "from": t.status, "to": p["stage"]})
                    s.add(L.AuditEvent(actor=actor, action="stage_changed", entity_type="topic", entity_id=p["slug"],
                                       before={"stage": t.status}, after={"stage": p["stage"]}))
                    t.status = p["stage"]
                items_by_url: Dict[str, Any] = {}
                for post in p["posts"]:
                    item = s.query(L.ContentItem).filter_by(source_path=post["path"]).first()
                    want = "published" if post["live"] else ("approved" if post["status"] == "ready" else "draft")
                    if item is None:
                        item = L.ContentItem(topic_id=t.id, platform=post["platform"], title=str(post["title"])[:500],
                                             kind="article" if post["platform"] in ("medium", "substack") else "post",
                                             status=want, source_path=post["path"], body_sha256=post["sha"])
                        s.add(item)
                        s.flush()
                    elif item.status != want and not (item.status in ("scheduled", "shared") and want == "draft"):
                        changes.append({"project": p["slug"], "what": f'{post["platform"]} post', "file": post["file"],
                                        "from": item.status, "to": want})
                        item.status = want
                    item.body_sha256 = post["sha"]
                    if post["title"] and item.title != post["title"] and _placeholder(item.title, post["file"]):
                        item.title = str(post["title"])[:500]  # replace a file name or link stored as the title by the real one
                    for u in post["links"].values():
                        items_by_url.setdefault(u, item)
                    if post["url"]:
                        _record(s, L, item, post["platform"], post["url"], post["date"], (post["pdfs"] or [None])[0],
                                changes, p["slug"])
                for plat, url in mirror_links(p["posts"], c):
                    item = items_by_url.get(url)
                    if item is not None:
                        _record(s, L, item, plat, url, None, None, changes, p["slug"])
            s.add(L.AuditEvent(actor=actor, action="library_audit", entity_type="workspace", entity_id=str(root),
                               after={"projects": len(projects), "changes": len(changes)}))
            s.commit()
        by_stage: Dict[str, int] = {}
        for p in projects:
            by_stage[p["stage"]] = by_stage.get(p["stage"], 0) + 1
        report = {"at": A.now().isoformat(), "projects": len(projects), "changes": changes, "by_stage": by_stage,
                  "issues": sum(len(p["issues"]) for p in projects),
                  "detail": [{"slug": p["slug"], "stage": p["stage"], "issues": p["issues"]} for p in projects]}
        out = _audit_dir(c)
        (out / f"library-{dt.datetime.now():%Y%m%d-%H%M%S}.json").write_text(json.dumps(report, indent=1))
        (out / "library-latest.json").write_text(json.dumps(report, indent=1))
        return {k: report[k] for k in ("at", "projects", "changes", "issues", "by_stage")}
    finally:
        _AUDIT_LOCK.release()


@router.post("/api/library/audit")
def audit():
    return run_audit()


@router.get("/api/library/audit/latest")
def audit_latest():
    c = _app().cfg()
    f = _audit_dir(c) / "library-latest.json"
    if not f.exists():
        return None
    return json.loads(f.read_text())
