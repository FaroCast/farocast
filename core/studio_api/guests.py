"""Guest profiles: the people who appear in the owner's shows and clips.

Read with plain code, no model, from three places:
  the clip log   (when this Farocast has one, `clips.enabled`) every clip with a speaker: the appearance (confirmed, it is the log's own record), its opening words as a
                 quote with the place in the recording, and its question or title as a topic (both proposed);
  transcripts    files in the content folder (`guests.transcripts`, e.g. "**/*transcript*.md", .vtt, .srt): lines a known
                 guest speaks, "Name: words", "[00:12:03] Name: words" or a WebVTT "<v Name>", kept as proposed quotes with
                 file and time;
  posts          a post whose text names a known guest in full is a proposed appearance; a Markdown link whose text is the
                 guest's name, "[Name](https://...)", is a proposed link, the page the post itself gave.
A URL is never made up: links come from a source or from the owner. Reading the sources again never undoes a decision.
Performance comes from the clip log's readings and the ledger's metric snapshots, computed when a profile is opened.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import pathlib
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from db.guests import GUEST_FACT_KINDS, GUEST_STATUSES, GuestFact, GuestProfile

try:  # the clip log is its own module; without it, guests come from transcripts, posts and what you type
    from db.clips import Clip, ClipPosting, ClipReading
except ImportError:  # pragma: no cover - depends on the edition
    Clip = ClipPosting = ClipReading = None

router = APIRouter()
OWNER = "writer"


def _app():
    from studio_api import app as A  # app.py imports this module
    return A


def _gc(c=None) -> Dict[str, Any]:
    return (c or _app().cfg()).get("guests") or {}


def guest_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"\s+", " ", name).strip().lower()).strip("-")[:160]


def _fact_key(kind: str, value: str, ref: Optional[str]) -> str:
    v = re.sub(r"\s+", " ", value).strip().lower()
    return hashlib.sha256("|".join([kind, v, ref or ""]).encode()).hexdigest()


def _now():
    return dt.datetime.now(dt.timezone.utc)


_SPLIT = re.compile(r"\s*(?:,|&|\+|/|\band\b|\bwith\b)\s*", re.I)


def speakers(field: Optional[str], skip: List[str]) -> List[str]:
    """The people in a clip's speaker field ("A and B", "A, B"), the owner's own names left out."""
    no = {s.strip().lower() for s in skip}
    return [n for n in (x.strip() for x in _SPLIT.split(field or "")) if len(n) >= 2 and n.lower() not in no]


# ---------------------------------------------------------------- storing

def guest(s, name: str, source: str, status: str = "proposed") -> Tuple[GuestProfile, bool]:
    k = guest_key(name)
    g = s.query(GuestProfile).filter_by(key=k).first()
    if g:
        return g, False
    g = GuestProfile(key=k, name=re.sub(r"\s+", " ", name).strip()[:300], status=status, source=source[:512], readers=[], aliases=[],
                     decided_by=OWNER if status == "confirmed" else None, decided_at=_now() if status == "confirmed" else None)
    s.add(g)
    s.flush()
    return g, True


def add_fact(s, g: GuestProfile, kind: str, value: str, source: str, *, status: str = "proposed", url: Optional[str] = None,
             ref: Optional[str] = None, at: Optional[str] = None, note: Optional[str] = None, by: str = "studio") -> Tuple[GuestFact, bool]:
    """Add a fact, or return the stored one unchanged, so a decision once made stays."""
    value = re.sub(r"\s+", " ", value or "").strip()
    if kind not in GUEST_FACT_KINDS or status not in GUEST_STATUSES:
        raise ValueError("unknown kind of fact")
    if not value or not (source or "").strip():
        raise ValueError("a fact needs a text and a source")
    if kind == "link" and not re.match(r"^https?://[^\s/]+\.[^\s]+$", url or value):
        raise ValueError("a link must be a full web address (https://...) of the person's own page")
    key = _fact_key(kind, value if kind != "link" else (url or value), ref)
    old = s.query(GuestFact).filter_by(guest_id=g.id, key=key).first()
    if old:
        return old, False
    f = GuestFact(guest_id=g.id, key=key, kind=kind, value=value[:4000], url=(url or (value if kind == "link" else None)),
                  ref=ref, at=(at or None) and str(at)[:64], source=source[:512], note=note, status=status, added_by=by,
                  decided_by=OWNER if status == "confirmed" else None, decided_at=_now() if status == "confirmed" else None)
    s.add(f)
    s.flush()
    return f, True


# ---------------------------------------------------------------- reading the sources

_LINE = re.compile(r"^\s*(?:\[?(\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?)\]?\s*[-:]?\s*)?(?:\*\*)?([A-Z][\w .'’-]{1,40}?)(?:\*\*)?\s*:\s+(.+)$")
_VOICE = re.compile(r"<v\s+([^>]+)>(.+?)(?:</v>|$)")
_CUE = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?)[.,]\d+\s+-->")


def transcript_lines(text: str) -> List[Tuple[str, Optional[str], str]]:
    """(speaker, time, words) for each spoken line a transcript names a speaker for."""
    out, cue = [], None
    for raw in text.splitlines():
        line = raw.strip()
        m = _CUE.match(line)
        if m:
            cue = m.group(1)
            continue
        v = _VOICE.search(line)
        if v:
            out.append((v.group(1).strip(), cue, re.sub(r"<[^>]+>", "", v.group(2)).strip()))
            continue
        m = _LINE.match(line)
        if m and not m.group(3).startswith("//"):
            out.append((m.group(2).strip(), m.group(1) or cue, m.group(3).strip()))
    return out


def _names(g: GuestProfile) -> List[str]:
    return [n for n in [g.name, *(g.aliases or [])] if n]


def _mentions(text: str, g: GuestProfile) -> bool:
    """The full name (two words or more) or an alias the owner gave, as whole words."""
    for n in _names(g):
        if (len(n.split()) >= 2 or n in (g.aliases or [])) and re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", text, re.I):
            return True
    return False


_MDLINK = re.compile(r"\[([^\]]{2,80})\]\((https?://[^\s)]+)\)")


def build(s, root: Optional[pathlib.Path], c: Dict[str, Any], posts: List[Dict[str, Any]]) -> Dict[str, int]:
    """Read the clip log, transcripts and posts again. Returns what was added; decisions already made stay."""
    gc = _gc(c)
    skip = list(gc.get("owner_names") or [])
    n = {"guests": 0, "appearances": 0, "quotes": 0, "topics": 0, "links": 0, "transcripts": 0}

    def count(kind, new):
        if new:
            n[{"appearance": "appearances", "quote": "quotes", "topic": "topics", "link": "links"}[kind]] += 1

    for clip in (s.query(Clip).filter(Clip.speaker.isnot(None)).all() if Clip is not None else []):
        for name in speakers(clip.speaker, skip):
            g, new = guest(s, name, f"clip log: {clip.clip_id}")
            n["guests"] += new
            if g.status == "rejected":
                continue
            ref = f"clip:{clip.clip_id}"
            where = " ".join(x for x in (clip.show, clip.recorded) if x) or None
            count("appearance", add_fact(s, g, "appearance", clip.title or clip.clip_id, f"clip log: {clip.clip_id}", status="confirmed",
                                         url=clip.full_show if (clip.full_show or "").startswith("http") else None, ref=ref,
                                         at=clip.place_in_recording, note=where)[1])
            if clip.first_words and len(clip.first_words.split()) >= 4 and len(speakers(clip.speaker, skip)) == 1:
                count("quote", add_fact(s, g, "quote", clip.first_words, f"clip log: {clip.clip_id}", ref=ref, at=clip.place_in_recording)[1])
            topic = clip.question or clip.title
            if topic:
                count("topic", add_fact(s, g, "topic", topic, f"clip log: {clip.clip_id}", ref=ref)[1])

    known = [g for g in s.query(GuestProfile).all() if g.status != "rejected"]
    if root and known and gc.get("transcripts"):
        lo, hi = int(gc.get("quote_min_words", 12)), int(gc.get("quote_max_words", 60))
        per = int(gc.get("quotes_per_file", 3))
        seen = 0
        for pattern in gc["transcripts"]:
            for f in sorted(root.glob(pattern)):
                if seen >= int(gc.get("max_transcripts", 200)) or not f.is_file() or f.stat().st_size > int(gc.get("max_transcript_mb", 5)) * 2**20:
                    continue
                seen += 1
                rel = str(f.relative_to(root))
                lines = transcript_lines(f.read_text(encoding="utf-8", errors="replace"))
                for g in known:
                    names = {x.lower() for x in _names(g)}
                    took = 0
                    for who, at, words in lines:
                        if who.lower() in names and lo <= len(words.split()) <= hi and took < per:
                            fct, new = add_fact(s, g, "quote", words, f"transcript: {rel}", ref=f"file:{rel}", at=at)
                            count("quote", new)
                            took += 1
        n["transcripts"] = seen

    for p in posts:
        text = p.get("text") or ""
        for g in known:
            if not text or not _mentions(text, g):
                continue
            count("appearance", add_fact(s, g, "appearance", p.get("title") or p.get("url") or "a post", f"post: {p.get('path') or p.get('url')}",
                                         url=p.get("url"), ref=f"publication:{p['pub_id']}" if p.get("pub_id") else None)[1])
            names = {x.lower() for x in _names(g)}
            for label, url in _MDLINK.findall(text):
                if label.strip().lower() in names:
                    count("link", add_fact(s, g, "link", url, f"post: {p.get('path') or p.get('url')}", url=url,
                                           note="the link the post gives for this name")[1])
    return n


def _post_texts(c) -> List[Dict[str, Any]]:
    """Every published post with its text, for name matches."""
    from studio_api.comments import _file_body
    A = _app()
    L = A.ledger
    out = []
    cap = int(_gc(c).get("max_posts", 2000))
    with A.db() as s:
        for p in s.query(L.Publication).limit(cap).all():
            it = s.get(L.ContentItem, p.content_item_id) if p.content_item_id else None
            if not it:
                continue
            text = (it.extra or {}).get("text") or (_file_body(it.source_path, cap=200000) if it.source_path else "")
            out.append({"pub_id": str(p.id), "url": p.url, "title": it.title, "path": it.source_path, "text": text, "platform": p.platform})
    return out


# ---------------------------------------------------------------- what a profile shows

def performance(s, g: GuestProfile, facts: List[GuestFact]) -> Dict[str, Any]:
    """How the guest's clips and the posts naming them did: the latest reading of each posting, per platform."""
    from studio_api import stats
    A = _app()
    L = A.ledger
    clip_ids = {f.ref[5:] for f in facts if f.ref and f.ref.startswith("clip:") and f.status != "rejected"}
    per: Dict[str, Dict[str, Any]] = {}
    clips_out = []
    for clip in s.query(Clip).filter(Clip.clip_id.in_(clip_ids)).all() if clip_ids and Clip is not None else []:
        row = {"clip_id": clip.clip_id, "title": clip.title, "show": clip.show, "postings": []}
        for po in s.query(ClipPosting).filter_by(clip_id=clip.id).all():
            rd = s.query(ClipReading).filter_by(posting_id=po.id).order_by(ClipReading.read_at.desc()).first()
            views = rd.views if rd else None
            row["postings"].append({"platform": po.platform, "link": po.link, "views": views, "likes": rd.likes if rd else None,
                                    "comments": rd.comments if rd else None, "shares": rd.shares if rd else None,
                                    "age_days": rd.age_days if rd else None})
            b = per.setdefault(po.platform, {"platform": po.platform, "postings": 0, "views": []})
            b["postings"] += 1
            if views is not None:
                b["views"].append(views)
        clips_out.append(row)
    platforms = [{"platform": b["platform"], "postings": b["postings"], "read": len(b["views"]), "total_views": sum(b["views"]),
                  "median_views": stats.median(b["views"])} for b in per.values()]
    posts = []
    for f in facts:
        if f.ref and f.ref.startswith("publication:") and f.status != "rejected":
            try:
                pid = uuid.UUID(f.ref.split(":", 1)[1])
            except ValueError:
                continue
            pub = s.get(L.Publication, pid)
            sn = s.query(L.MetricSnapshot).filter_by(publication_id=pid).order_by(L.MetricSnapshot.captured_at.desc()).first()
            if pub:
                posts.append({"platform": pub.platform, "url": pub.url, "title": f.value, "status": f.status,
                              "impressions": sn.impressions if sn else None, "views": sn.views if sn else None,
                              "reactions": sn.reactions if sn else None, "comments": sn.comments if sn else None})
    n = sum(p["read"] for p in platforms)
    words = (f"{len(clips_out)} clips, {sum(p['postings'] for p in platforms)} postings; {n} have numbers"
             + (f", {sum(p['total_views'] for p in platforms):,} views in all." if n else ".")
             + (" Too few readings to compare with other guests." if n < 5 else ""))
    return {"clips": clips_out, "platforms": platforms, "posts": posts, "words": words}


def _fview(f: GuestFact) -> Dict[str, Any]:
    return {"id": str(f.id), "kind": f.kind, "value": f.value, "url": f.url, "ref": f.ref, "at": f.at, "source": f.source,
            "note": f.note, "status": f.status, "added_by": f.added_by, "decided_by": f.decided_by}


def _gview(g: GuestProfile, facts: List[GuestFact]) -> Dict[str, Any]:
    by: Dict[str, Dict[str, int]] = {}
    for f in facts:
        by.setdefault(f.kind, {}).setdefault(f.status, 0)
        by[f.kind][f.status] += 1
    return {"key": g.key, "name": g.name, "aliases": g.aliases or [], "note": g.note, "status": g.status, "readers": g.readers or [],
            "source": g.source, "counts": by, "proposed": sum(1 for f in facts if f.status == "proposed")}


def _get(s, key: str) -> GuestProfile:
    g = s.query(GuestProfile).filter_by(key=key).first()
    if not g:
        raise HTTPException(404, "there is no such guest")
    return g


# ---------------------------------------------------------------- the API

@router.get("/api/guests")
def guests_list(status: str = ""):
    with _app().db() as s:
        out = []
        for g in s.query(GuestProfile).order_by(GuestProfile.name).all():
            if status and g.status not in status.split(","):
                continue
            out.append(_gview(g, s.query(GuestFact).filter_by(guest_id=g.id).all()))
        return {"guests": out, "sources_set": bool(_gc().get("transcripts")), "owner_names_set": bool(_gc().get("owner_names")),
                "clip_log": Clip is not None}


@router.post("/api/guests/build")
def guests_build():
    """Read the clip log, transcripts and posts again. Your decisions stay."""
    A = _app()
    c = A.cfg()
    try:
        root = A.workspace_root(c)
    except HTTPException:
        root = None
    posts = _post_texts(c)
    with A.db() as s:
        n = build(s, root, c, posts)
        s.add(A.ledger.AuditEvent(actor="studio", action="guests_read", entity_type="guests", entity_id="all", after=n))
        s.commit()
    return n


class NewGuest(BaseModel):
    name: str = Field(min_length=2, max_length=300)
    note: Optional[str] = None
    aliases: List[str] = []


@router.post("/api/guests")
def guest_new(b: NewGuest):
    with _app().db() as s:
        g, new = guest(s, b.name, "you", status="confirmed")
        if not new and g.status != "confirmed":  # writing it down is a decision
            g.status, g.decided_by, g.decided_at = "confirmed", OWNER, _now()
        if b.note is not None:
            g.note = b.note
        if b.aliases:
            g.aliases = sorted({*g.aliases, *[a.strip() for a in b.aliases if a.strip()]})
        s.commit()
        return _gview(g, s.query(GuestFact).filter_by(guest_id=g.id).all()) | {"new": new}


@router.get("/api/guests/{key}")
def guest_detail(key: str):
    with _app().db() as s:
        g = _get(s, key)
        facts = s.query(GuestFact).filter_by(guest_id=g.id).order_by(GuestFact.kind, GuestFact.created_at).all()
        return _gview(g, facts) | {"facts": [_fview(f) for f in facts], "performance": performance(s, g, facts)}


class GuestPatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=300)
    note: Optional[str] = None
    aliases: Optional[List[str]] = None
    readers: Optional[List[str]] = None
    status: Optional[str] = None


@router.patch("/api/guests/{key}")
def guest_patch(key: str, b: GuestPatch):
    """Name, note, other names, who may read the profile (empty: you only; "*": anyone you send an export to), status."""
    A = _app()
    with A.db() as s:
        g = _get(s, key)
        before = {"status": g.status, "readers": g.readers}
        if b.status is not None:
            if b.status not in GUEST_STATUSES:
                raise HTTPException(400, f"status must be one of {', '.join(GUEST_STATUSES)}")
            g.status, g.decided_by, g.decided_at = b.status, OWNER, _now()
        if b.name is not None:
            g.name = re.sub(r"\s+", " ", b.name).strip()
        if b.note is not None:
            g.note = b.note
        if b.aliases is not None:
            g.aliases = sorted({a.strip() for a in b.aliases if a.strip()})
        if b.readers is not None:
            g.readers = sorted({r.strip() for r in b.readers if r.strip()})
        s.add(A.ledger.AuditEvent(actor="studio", action="guest_changed", entity_type="guest", entity_id=key, before=before,
                                  after={"status": g.status, "readers": g.readers}))
        s.commit()
        return _gview(g, s.query(GuestFact).filter_by(guest_id=g.id).all())


class NewFact(BaseModel):
    kind: str
    value: str = Field(min_length=2, max_length=4000)
    url: Optional[str] = None
    at: Optional[str] = None
    source: str = "you"
    note: Optional[str] = None


@router.post("/api/guests/{key}/facts")
def guest_fact_new(key: str, b: NewFact):
    with _app().db() as s:
        g = _get(s, key)
        try:
            f, new = add_fact(s, g, b.kind, b.value, b.source, status="confirmed", url=b.url, at=b.at, note=b.note, by=OWNER)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        if not new and f.status != "confirmed":
            f.status, f.decided_by, f.decided_at = "confirmed", OWNER, _now()
        s.commit()
        return _fview(f) | {"new": new}


class FactDecision(BaseModel):
    status: Optional[str] = None
    value: Optional[str] = None
    note: Optional[str] = None
    at: Optional[str] = None


@router.post("/api/guests/facts/{fid}")
def guest_fact_decide(fid: str, b: FactDecision):
    with _app().db() as s:
        try:
            f = s.get(GuestFact, uuid.UUID(fid))
        except ValueError:
            f = None
        if f is None:
            raise HTTPException(404, "there is no such fact")
        if b.status is not None:
            if b.status not in GUEST_STATUSES:
                raise HTTPException(400, f"status must be one of {', '.join(GUEST_STATUSES)}")
            f.status = b.status
        if b.value is not None and b.value.strip():
            if f.kind == "link" and not re.match(r"^https?://\S+$", b.value.strip()):
                raise HTTPException(400, "a link must be a full web address")
            f.value = b.value.strip()
            if f.kind == "link":
                f.url = f.value
        if b.note is not None:
            f.note = b.note
        if b.at is not None:
            f.at = b.at or None
        f.decided_by, f.decided_at = OWNER, _now()
        s.commit()
        return _fview(f)
