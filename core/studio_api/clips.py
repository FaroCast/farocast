"""The clip log: which clips exist, whether each may be posted, where it went up, and what it reached at the same ages.

Only a clear yes lets a clip be posted. That decision belongs to a person: importing the list again never changes it.
Films stay where they are; the log keeps their place and checksum. Nothing here uploads or posts. Off unless
clips.enabled is true.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import pathlib
import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from db.clips import CLAIMS, COUNTS, PERMISSIONS, SHARES, Clip, ClipPosting, ClipReading, ClipVersion



def _on() -> None:
    _app().require("clips", "The clip log")


router = APIRouter(dependencies=[Depends(_on)])
_IMPORT = threading.Lock()
_REMINDED = [0.0]
TEXTS = ["kind", "shape", "title", "second_line", "mood", "hook_type", "speaker", "language", "show", "recorded", "place_in_recording", "full_show",
         "article_substack", "article_medium", "other_links", "music", "music_credit", "first_words", "question", "cover", "post_text", "to_check"]
FACETS = ("kind", "show", "speaker", "mood", "hook_type", "language")


def _app():
    from studio_api import app as A  # app.py imports this module
    return A


def _conf(c=None) -> Dict[str, Any]:
    return (c or _app().cfg()).get("clips") or {}


def _utc(t: dt.datetime) -> dt.datetime:
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def _audit(s, action: str, entity_id: str, after: Dict[str, Any], by: str = "studio") -> None:
    L = _app().ledger
    s.add(L.AuditEvent(actor=by, action=action, entity_type="clip", entity_id=entity_id[:255], after=after))


# ---------- import ----------

def _float(v: Any) -> Optional[float]:
    try:
        return float(str(v).replace(",", ".")) if str(v or "").strip() else None
    except ValueError:
        return None


def permission_of(text: str, held_because: str = "") -> tuple:
    """(permission, condition) from the words in the list. Anything that is not a clear yes or no waits for a person."""
    t = (text or "").strip()
    if held_because.strip():
        return "held", held_because.strip()
    if not t:
        return "open", None
    m = re.match(r"(yes|no)\b[\s,:;.-]*(.*)$", t, re.I | re.S)
    return (m.group(1).lower(), m.group(2).strip() or None) if m else ("held", t)


def load_list(csv_file: pathlib.Path, films: Optional[pathlib.Path]) -> List[Dict[str, Any]]:
    """The rows of the list with the film facts. Raises ValueError when the two files do not fit, before anything is stored."""
    with csv_file.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or "clip_id" not in rows[0]:
        raise ValueError(f"{csv_file.name} has no column clip_id")
    facts = json.loads(films.read_text(encoding="utf-8")) if films else {}
    seen, bad = set(), []
    for r in rows:
        cid = (r["clip_id"] or "").strip()
        if not cid or cid in seen:
            bad.append(f"{cid or 'a row without an id'} stands twice or is empty")
        seen.add(cid)
        film = facts.get(cid)
        if films and film is None:
            bad.append(f"{cid} has no film in {films.name}")
        elif film:
            s = _float(r.get("seconds"))
            if r.get("sha256") and film.get("sha256") and r["sha256"] != film["sha256"]:
                bad.append(f"{cid}: the two files name different films")
            if s is not None and film.get("seconds") is not None and abs(s - float(film["seconds"])) > .2:
                bad.append(f"{cid}: {s} seconds in the list, {film['seconds']} in the film file")
            r["_film"] = film
    if bad:
        raise ValueError(f"{len(bad)} rows do not fit, nothing was imported: " + "; ".join(bad[:5]))
    return rows


def import_rows(s, rows: List[Dict[str, Any]]) -> Dict[str, int]:
    """New clips and new versions are added, texts brought up to date. A permission somebody set in Farocast stays."""
    n = {"rows": len(rows), "new_clips": 0, "new_versions": 0, "changed": 0, "kept_decisions": 0}
    for r in rows:
        film = r.get("_film") or {}
        cid = r["clip_id"].strip()
        c = s.query(Clip).filter_by(clip_id=cid).first()
        fresh = c is None
        if fresh:
            c = Clip(clip_id=cid)
            s.add(c)
            n["new_clips"] += 1
        new = {k: (r.get(k) or "").strip() or None for k in TEXTS}
        new |= {"seconds": _float(film.get("seconds", r.get("seconds"))), "music_starts_at": _float(r.get("music_starts_at")),
                "english_subtitles": {"yes": True, "no": False}.get((r.get("english_subtitles") or "").strip().lower()),
                "version": int(film.get("version") or _float(r.get("version")) or 1), "film": (r.get("film") or "").strip() or None}
        diff = [k for k, v in new.items() if getattr(c, k) != v]
        for k in diff:
            setattr(c, k, new[k])
        perm, cond = permission_of(r.get("permission") or "", r.get("held_because") or "")
        if c.permission_by is None:
            if (c.permission, c.condition) != (perm, cond):
                c.permission, c.condition = perm, cond
                diff.append("permission")
        elif (c.permission, c.condition) != (perm, cond):
            n["kept_decisions"] += 1
        n["changed"] += bool(diff) and not fresh
        s.flush()
        sha = str(film.get("sha256") or r.get("sha256") or "")
        if sha and not s.query(ClipVersion).filter_by(clip_id=c.id, version=c.version, sha256=sha).first():
            s.add(ClipVersion(clip_id=c.id, version=c.version, sha256=sha, seconds=c.seconds, size_mb=_float(film.get("mb", r.get("size_mb"))), film=c.film, music=c.music))
            n["new_versions"] += 1
    s.flush()
    return n


def _inside(rel: str) -> pathlib.Path:
    root = _app().workspace_root().resolve()
    f = (root / rel).resolve()
    if root not in f.parents or not f.is_file():
        raise HTTPException(400, f"{rel} is not a file in the content folder (Settings > clips)")
    return f


def library_links(s) -> None:
    """Keep the material library's copy of the clips up to date, where the library is part of this install."""
    try:
        from studio_api.materials import clips_changed
    except ImportError:
        return
    clips_changed(s)


@router.post("/api/clips/import")
def clips_import():
    c = _conf()
    if not c.get("import_csv"):
        raise HTTPException(400, "Name the list of clips first: Settings > clips > import_csv.")
    f = _inside(c["import_csv"])
    films = _inside(c["films_json"]) if c.get("films_json") else None
    with _IMPORT, _app().db() as s:
        try:
            n = import_rows(s, load_list(f, films))
        except (ValueError, KeyError) as exc:
            raise HTTPException(400, str(exc))
        library_links(s)
        _audit(s, "clips_imported", f.name, n)
        s.commit()
    return n


# ---------- list ----------

def _clip_view(c: Clip, posted: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": c.clip_id, "title": c.title, "second_line": c.second_line, "kind": c.kind, "seconds": c.seconds, "shape": c.shape, "show": c.show,
            "speaker": c.speaker, "mood": c.mood, "hook_type": c.hook_type, "language": c.language, "version": c.version,
            "permission": c.permission, "condition": c.condition, "permission_by": c.permission_by, "to_check": c.to_check,
            "posted": posted.get(str(c.id), [])}


@router.get("/api/clips")
def clips(q: str = "", permission: str = "", not_on: str = "", on: str = "", kind: str = "", show: str = "", speaker: str = "", mood: str = "",
          hook_type: str = "", language: str = "", limit: int = 60, offset: int = 0):
    A = _app()
    with A.db() as s:
        posts = s.query(ClipPosting).filter_by(status="posted").all()
        posted: Dict[str, List[str]] = {}
        for p in posts:
            posted.setdefault(str(p.clip_id), [])
            if p.platform not in posted[str(p.clip_id)]:
                posted[str(p.clip_id)].append(p.platform)
        query = s.query(Clip)
        for k, v in (("kind", kind), ("show", show), ("speaker", speaker), ("mood", mood), ("hook_type", hook_type), ("language", language), ("permission", permission)):
            if v:
                query = query.filter(getattr(Clip, k) == v)
        if q.strip():
            like = "%" + re.sub(r"([%_\\])", r"\\\1", q.strip()) + "%"
            query = query.filter(or_(*[getattr(Clip, k).ilike(like, escape="\\") for k in ("clip_id", "title", "second_line", "first_words", "question", "music")]))
        for plat, want in ((not_on, False), (on, True)):
            if plat:
                ids = [p.clip_id for p in posts if p.platform == plat]
                query = query.filter(Clip.id.in_(ids) if want else Clip.id.notin_(ids))
        total = query.count()
        rows = query.order_by(Clip.clip_id).offset(max(0, offset)).limit(max(1, min(limit, 500))).all()
        counts = {p: s.query(Clip).filter_by(permission=p).count() for p in PERMISSIONS}
        facets = {f: sorted(x[0] for x in s.query(getattr(Clip, f)).distinct() if x[0]) for f in FACETS}
        conf = _conf()
        return {"total": total, "clips": [_clip_view(c, posted) for c in rows], "counts": counts, "all": sum(counts.values()), "facets": facets,
                "postings": len(posts), "due": len(due(s)), "platforms": platforms(), "has_list": bool(conf.get("import_csv"))}


def platforms() -> Dict[str, Dict[str, Any]]:
    c = _app().cfg()
    acc = (c.get("workspace_settings") or {}).get("accounts") or {}
    out = {}
    for p, v in (_conf(c).get("platforms") or {}).items():
        a = acc.get(p) if isinstance(acc.get(p), dict) else {}
        names = list((v or {}).get("accounts") or []) or [x for x in (a.get("handle") or a.get("profile"),) if x]
        if p == "linkedin" and isinstance(acc.get("linkedin_page"), dict) and acc["linkedin_page"].get("name"):
            names.append(f"{acc['linkedin_page']['name']} page")
        note = ((c.get("platforms") or {}).get(p) or {}).get("manual_note")
        out[p] = {"label": (v or {}).get("label") or p, "upload_url": (v or {}).get("upload_url"), "accounts": list(dict.fromkeys(names)), "note": note}
    return out


def _get(s, clip_id: str) -> Clip:
    c = s.query(Clip).filter_by(clip_id=clip_id).first()
    if c is None:
        raise HTTPException(404, "there is no such clip")
    return c


def _file_of(c: Clip, what: str) -> Optional[pathlib.Path]:
    """The film, cover or post text of a clip, only inside the content folder or a folder named in the settings."""
    rel = {"film": c.film, "cover": c.cover, "text": c.post_text}[what]
    if not rel:
        return None
    for base in [_app().workspace_root(), *[pathlib.Path(x).expanduser() for x in _conf().get("film_roots") or []]]:
        base, at = base.resolve(), base.resolve() / rel
        for f in [at] if what != "film" else [at, at / "clip.mp4", at / "section.mp4", at.with_name(at.name + ".mp4")]:
            f = f.resolve()
            if base in f.parents and f.is_file():
                return f
    return None


@router.get("/api/clips/detail/{clip_id}")
def clip_detail(clip_id: str):
    from studio_api.writing import front_matter
    A = _app()
    with A.db() as s:
        c = _get(s, clip_id)
        posts = s.query(ClipPosting).filter_by(clip_id=c.id).order_by(ClipPosting.posted_at).all()
        text = _file_of(c, "text")
        waiting = {d["posting"]: d["slot"] for d in due(s)}
        return _clip_view(c, {str(c.id): sorted({p.platform for p in posts if p.status == "posted"})}) | {
            k: getattr(c, k) for k in ("recorded", "place_in_recording", "full_show", "article_substack", "article_medium", "other_links", "music", "music_credit",
                                       "first_words", "question", "english_subtitles", "film")} | {
            "has_film": _file_of(c, "film") is not None, "has_cover": _file_of(c, "cover") is not None,
            "text": front_matter(text.read_text(encoding="utf-8"))[1].strip()[:20000] if text else None,  # the header is for you, not for the post
            "versions": [{"version": v.version, "sha256": v.sha256, "seconds": v.seconds, "size_mb": v.size_mb, "music": v.music, "since": A.iso(v.created_at)}
                         for v in s.query(ClipVersion).filter_by(clip_id=c.id).order_by(ClipVersion.created_at).all()],
            "postings": [_posting_view(s, p) | {"due": waiting.get(str(p.id))} for p in posts]}


@router.get("/api/clips/file/{clip_id}/{what}")
def clip_file(clip_id: str, what: str):
    if what not in ("film", "cover"):
        raise HTTPException(404, "nothing there")
    with _app().db() as s:
        f = _file_of(_get(s, clip_id), what)
    if f is None:
        raise HTTPException(404, "The file is not on this computer. If it lies on a drive, plug it in and name the drive under Settings > clips > film_roots.")
    return FileResponse(f)


# ---------- permission ----------

class Permission(BaseModel):
    clip_ids: List[str] = Field(min_length=1)
    permission: str
    condition: Optional[str] = None
    by: str = "you"


@router.post("/api/clips/permission")
def set_permission(b: Permission):
    if b.permission not in PERMISSIONS:
        raise HTTPException(400, "permission is open, yes, no or held")
    if b.permission == "held" and not (b.condition or "").strip():
        raise HTTPException(400, "say what it waits for")
    with _app().db() as s:
        for cid in dict.fromkeys(b.clip_ids):
            c = _get(s, cid)
            before = {"permission": c.permission, "condition": c.condition}
            c.permission, c.condition = b.permission, (b.condition or "").strip() or None
            c.permission_by, c.permission_at = b.by, dt.datetime.now(dt.timezone.utc)
            _audit(s, "clip_permission", cid, {"before": before, "permission": c.permission, "condition": c.condition}, b.by)
        s.commit()
    return {"changed": len(set(b.clip_ids))}


# ---------- postings ----------

class Posting(BaseModel):
    platform: str
    account: str
    link: str
    posted_at: str                        # the real time; without a zone it is the studio's own
    title_as_posted: Optional[str] = None
    article_link: Optional[str] = None
    note: Optional[str] = None
    condition_met: bool = False           # ticked by you when the permission depends on something
    by: str = "you"


def link_key(link: str) -> str:
    from studio_api.sync import _canon
    return _canon(link)[:512]


def platform_number(link: str) -> Optional[str]:
    k = link_key(link)
    if re.match(r"(yt|x|li):", k):
        return k.split(":", 1)[1][:128]
    m = re.search(r"(?:/(?:reel|reels|p|video|videos|watch)/|vimeo\.com/)([\w-]+)", link)
    return m.group(1)[:128] if m else None


def _posting_view(s, p: ClipPosting) -> Dict[str, Any]:
    A = _app()
    return {"id": str(p.id), "platform": p.platform, "account": p.account, "version": p.version, "posted_at": A.iso(p.posted_at), "link": p.link,
            "platform_id": p.platform_id, "title_as_posted": p.title_as_posted, "article_link": p.article_link, "status": p.status, "claim": p.claim,
            "claim_by": p.claim_by, "note": p.note, "readings": [_reading_view(r) for r in s.query(ClipReading).filter_by(posting_id=p.id).order_by(ClipReading.read_at)]}


def _reading_view(r: ClipReading) -> Dict[str, Any]:
    return {"read_at": _app().iso(r.read_at), "age_days": r.age_days, "slot": r.slot, "source": r.source,
            **{k: getattr(r, k) for k in (*COUNTS, *SHARES) if getattr(r, k) is not None}}


@router.post("/api/clips/detail/{clip_id}/postings")
def add_posting(clip_id: str, b: Posting):
    A = _app()
    if b.platform not in platforms():
        raise HTTPException(400, "choose a platform from the list")
    if not re.match(r"https?://\S+\.\S+", b.link.strip()):
        raise HTTPException(400, "paste the full link of the live clip")
    if not b.account.strip() or not b.posted_at.strip():
        raise HTTPException(400, "say on which account it went up, and when")
    when = A.real_time(b.posted_at)
    with A.db() as s:
        c = _get(s, clip_id)
        if c.permission != "yes":
            why = {"open": "nobody has decided yet", "no": "the answer was no", "held": c.condition or "it waits"}[c.permission]
            raise HTTPException(409, f"This clip may not be posted: {why}. Set the permission first.")
        if c.condition and not b.condition_met:
            raise HTTPException(409, f"The yes depends on this: {c.condition}. Tick that it is done.")
        p = ClipPosting(clip_id=c.id, version=c.version, platform=b.platform, account=b.account.strip()[:128], posted_at=when, link=b.link.strip(),
                        link_key=link_key(b.link), platform_id=platform_number(b.link), title_as_posted=b.title_as_posted or c.title,
                        article_link=b.article_link or c.article_substack, note=b.note)
        s.add(p)
        try:
            s.flush()
        except IntegrityError:
            raise HTTPException(409, "this link is in the log already")
        _audit(s, "clip_posted", clip_id, {"platform": p.platform, "account": p.account, "posted_at": A.iso(when), "link": p.link, "version": p.version}, b.by)
        s.commit()
        return _posting_view(s, p)


class PostingChange(BaseModel):
    status: Optional[str] = None
    claim: Optional[str] = None
    claim_by: Optional[str] = None
    note: Optional[str] = None
    by: str = "you"


def _posting(s, pid: str) -> ClipPosting:
    try:
        p = s.get(ClipPosting, uuid.UUID(pid))
    except ValueError:
        p = None
    if p is None:
        raise HTTPException(404, "there is no such posting")
    return p


@router.patch("/api/clips/postings/{pid}")
def change_posting(pid: str, b: PostingChange):
    if b.status not in (None, "posted", "taken_down") or b.claim not in (None, *CLAIMS):
        raise HTTPException(400, "unknown status or claim")
    with _app().db() as s:
        p = _posting(s, pid)
        new = b.model_dump(exclude_none=True, exclude={"by"})
        for k, v in new.items():
            setattr(p, k, v)
        _audit(s, "clip_posting_changed", s.get(Clip, p.clip_id).clip_id, {"posting": pid, **new}, b.by)
        s.commit()
        return _posting_view(s, p)


# ---------- readings at the same ages ----------

def slot_for(age_days: float, ages: List[int]) -> Optional[int]:
    """The due reading an age belongs to: the largest one reached. A reading on day 9 is the one of day 7, never a late day 1."""
    reached = [a for a in sorted(ages) if age_days >= a]
    return reached[-1] if reached else None


def due(s, at: Optional[dt.datetime] = None) -> List[Dict[str, Any]]:
    """Postings whose numbers should be read now. At most one reading per posting, so a week with the laptop off is caught up once."""
    at, ages, out = at or dt.datetime.now(dt.timezone.utc), [int(a) for a in _conf().get("ages") or [1, 3, 7, 28, 90]], []
    have: Dict[Any, set] = {}
    for pid, slot in s.query(ClipReading.posting_id, ClipReading.slot).filter(ClipReading.slot.isnot(None)):
        have.setdefault(pid, set()).add(slot)
    for p in s.query(ClipPosting).filter_by(status="posted").order_by(ClipPosting.posted_at).all():
        age = (at - _utc(p.posted_at)).total_seconds() / 86400
        slot = slot_for(age, ages)
        if slot and slot not in have.get(p.id, set()):
            c = s.get(Clip, p.clip_id)
            out.append({"posting": str(p.id), "clip": c.clip_id, "title": c.title, "platform": p.platform, "account": p.account, "link": p.link,
                        "slot": slot, "age_days": round(age, 1), "missed": [a for a in ages if a < slot and a not in have.get(p.id, set())]})
    return out


def add_reading(s, p: ClipPosting, values: Dict[str, Any], source: str, at: dt.datetime, raw: Optional[Dict[str, Any]] = None) -> bool:
    """Store one reading. False when this source has one for that day already. Raises ValueError for numbers that cannot be."""
    at = _utc(at)
    age = (at - _utc(p.posted_at)).total_seconds() / 86400
    if age < 0:
        raise ValueError("the reading is older than the posting")
    clean: Dict[str, Any] = {}
    for k in (*COUNTS, *SHARES):
        v = values.get(k)
        if v is None or v == "":
            continue
        v = float(v)
        if v < 0 or (k in ("cover_click_rate", "watched_share", "skipped_3s") and v > (100 if k != "watched_share" else 1000)):
            raise ValueError(f"{k.replace('_', ' ')} cannot be {v:g}")
        if k in COUNTS and v != int(v):
            raise ValueError(f"{k.replace('_', ' ')} is a whole number")
        clean[k] = int(v) if k in COUNTS else v
    if not clean:
        raise ValueError("there is no number in it")
    day = at.date().isoformat()
    if s.query(ClipReading).filter_by(posting_id=p.id, source=source, read_on=day).first():
        return False
    slot = slot_for(age, [int(a) for a in _conf().get("ages") or [1, 3, 7, 28, 90]])
    if slot and s.query(ClipReading).filter_by(posting_id=p.id, slot=slot).first():
        slot = None  # kept as an extra reading between two due ones
    s.add(ClipReading(posting_id=p.id, read_at=at, read_on=day, age_days=round(age, 2), slot=slot, source=source, raw=raw, **clean))
    s.flush()
    return True


@router.get("/api/clips/due")
def clips_due():
    c = _conf()
    with _app().db() as s:
        return {"due": due(s), "ages": c.get("ages"), "connections_on_but_not_built": [k for k, v in (c.get("connections") or {}).items() if v]}


class Numbers(BaseModel):
    values: Dict[str, Optional[float]]
    read_at: Optional[str] = None
    by: str = "you"


@router.post("/api/clips/postings/{pid}/readings")
def enter_numbers(pid: str, b: Numbers):
    A = _app()
    unknown = set(b.values) - {*COUNTS, *SHARES}
    if unknown:
        raise HTTPException(400, f"unknown number: {', '.join(sorted(unknown))}")
    at = A.real_time(b.read_at)
    with A.db() as s:
        p = _posting(s, pid)
        try:
            new = add_reading(s, p, b.values, "by hand", at)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        if not new:
            raise HTTPException(409, "there are numbers by hand for that day already")
        s.commit()
        return _posting_view(s, p)


# The names platforms give their columns. Compared without case, spaces or signs. Only whole names count: no guessing.
COLUMNS = {
    "link": ["link", "url", "post link", "post url", "video url", "video link", "permalink", "content link"],
    "read_at": ["read_at", "read at", "reading date"],
    "views": ["views", "video views", "plays", "total views"], "engaged_views": ["engaged_views", "engaged views"],
    "reach": ["reach", "impressions", "accounts reached", "thumbnail impressions"],
    "cover_click_rate": ["cover_click_rate", "impressions click through rate", "impressions click-through rate (%)", "click through rate (ctr)"],
    "avg_seconds": ["avg_seconds", "average watch time (seconds)", "average view duration (seconds)"],
    "watched_share": ["watched_share", "average percentage viewed (%)", "average percentage viewed"], "skipped_3s": ["skipped_3s", "skip rate"],
    "likes": ["likes", "reactions", "total likes"], "comments": ["comments", "total comments", "comments added"],
    "shares": ["shares", "reposts", "total shares"], "saves": ["saves", "bookmarks"], "follows": ["follows", "new followers", "subscribers", "followers gained"],
    "article_clicks": ["article_clicks", "link clicks"],
}
_plain = lambda t: re.sub(r"[^a-z0-9%]+", "", str(t or "").lower())


def number(v: Any) -> Optional[float]:
    """1,234 or 1 234 or 12.5% or 1.2K. None for a text that is no number."""
    t = str(v if v is not None else "").strip().replace("\u00a0", "").replace(" ", "").rstrip("%")
    m = re.fullmatch(r"(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?([KkMm]?)", t)
    if not m:
        return None
    return float(m.group(1).replace(",", "") + (m.group(2) or "")) * {"": 1, "k": 1e3, "m": 1e6}[m.group(3).lower()]


def read_table(text: str) -> tuple:
    """(rows, columns used, columns left out) of an export. Lines above the header, as LinkedIn and YouTube write them, are skipped."""
    known = {_plain(n): k for k, ns in COLUMNS.items() for n in ns}
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    lines = list(csv.reader(io.StringIO(text), dialect))
    for i, head in enumerate(lines[:30]):
        names = [known.get(_plain(h)) for h in head]
        if "link" in names and any(n and n not in ("link", "read_at") for n in names):
            cols = {n: j for j, n in reversed(list(enumerate(names))) if n}
            rows = [{n: ln[j] for n, j in cols.items() if j < len(ln)} for ln in lines[i + 1:] if any(x.strip() for x in ln)]
            return rows, sorted(cols), [h for h, n in zip(head, names) if h.strip() and not n]
    raise ValueError("no line in this file names both a link and a number such as Views")


@router.post("/api/clips/readings/import")
async def import_numbers(file: UploadFile = File(...), read_on: str = Form(""), source: str = Form("file")):
    """Numbers from a CSV file. Rows are matched by their link; a row whose link is not in the log is named, not guessed."""
    body = await file.read(5_000_001)
    if len(body) > 5_000_000:
        raise HTTPException(400, "the file is larger than 5 MB")
    if body[:4] in (b"\xd0\xcf\x11\xe0", b"PK\x03\x04"):
        raise HTTPException(400, "This is an Excel file. Open it and save it as CSV, then choose that file.")
    try:
        rows, used, left_out = read_table(body.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise HTTPException(400, "the file is not UTF-8 text")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    A, n = _app(), {"rows": len(rows), "added": 0, "known": 0, "no_such_link": [], "refused": []}
    if "read_at" not in used and not read_on:
        raise HTTPException(400, "The file does not say when the numbers were read. Give the day.")
    with A.db() as s:
        for r in rows:
            p = s.query(ClipPosting).filter_by(link_key=link_key(r.get("link") or "")).first()
            if p is None:
                n["no_such_link"].append(r.get("link"))
                continue
            day = (r.get("read_at") or read_on).strip()
            try:
                # a day without a time counts as its end, or now when it is today
                at = min(A.real_time(day + "T23:59" if len(day) == 10 and day < A.now().date().isoformat() else None if len(day) == 10 else day), A.now())
                vals = {k: number(v) for k, v in r.items() if k in (*COUNTS, *SHARES)}
                n["added" if add_reading(s, p, vals, (source.strip() or "file")[:64], at, raw=r) else "known"] += 1
            except (ValueError, HTTPException) as exc:
                n["refused"].append(f"{r.get('link')}: {getattr(exc, 'detail', None) or exc}")
        _audit(s, "clip_numbers_imported", file.filename or "file", {k: v if isinstance(v, int) else len(v) for k, v in n.items()})
        s.commit()
    return n | {"columns": used, "left_out": left_out}


# ---------- CSV for Git, and the reminder ----------

POST = ["clip_id", "version", "platform", "account", "planned", "posted_at", "link", "platform_id", "title_as_posted", "article_link", "status", "claim", "note", "logged_at"]
READ = ["clip_id", "platform", "link", "read_at", "age_days", "views", "engaged_views", "reach", "cover_click_rate", "avg_seconds", "watched_share", "skipped_3s",
        "likes", "comments", "shares", "saves", "follows", "article_clicks", "source"]


def _write_csv(f: pathlib.Path, cols: List[str], rows: List[Dict[str, Any]]) -> None:
    out = io.StringIO()
    w = csv.DictWriter(out, cols, lineterminator="\n")
    w.writeheader()
    for r in rows:  # a cell that starts like a formula would run when the file is opened in a spreadsheet
        w.writerow({k: "'" + v if isinstance(v, str) and v[:1] in "=+@" else v for k, v in r.items()})
    if f.exists() and f.read_text(encoding="utf-8") != out.getvalue():
        old = pathlib.Path(_app().cfg()["storage"]["backups_dir"]).expanduser() / "clips" / f"{f.name}.{dt.datetime.now():%Y%m%d-%H%M%S}"
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_bytes(f.read_bytes())
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(out.getvalue(), encoding="utf-8")
    os.replace(tmp, f)


@router.post("/api/clips/export")
def export():
    import cf_config
    A, d = _app(), _conf().get("export_dir")
    folder = (A.workspace_root() / d).resolve() if d else pathlib.Path(cf_config.cf_home()) / "clips"
    if d and A.workspace_root().resolve() not in folder.parents:
        raise HTTPException(400, "clips.export_dir must lie inside the content folder")
    folder.mkdir(parents=True, exist_ok=True)
    with A.db() as s:
        names = {c.id: c.clip_id for c in s.query(Clip).all()}
        posts = s.query(ClipPosting).order_by(ClipPosting.posted_at).all()
        by = {p.id: p for p in posts}
        _write_csv(folder / "postings.csv", POST, [{**{k: getattr(p, k, None) for k in POST if k not in ("clip_id", "planned", "posted_at", "logged_at")},
                                                    "clip_id": names[p.clip_id], "posted_at": A.iso(p.posted_at), "logged_at": A.iso(p.created_at)} for p in posts])
        reads = s.query(ClipReading).order_by(ClipReading.read_at).all()
        _write_csv(folder / "readings.csv", READ, [{**{k: getattr(r, k) for k in READ if k not in ("clip_id", "platform", "link", "read_at")},
                                                    "clip_id": names[by[r.posting_id].clip_id], "platform": by[r.posting_id].platform, "link": by[r.posting_id].link,
                                                    "read_at": A.iso(r.read_at)} for r in reads])
    return {"folder": str(folder), "postings": len(posts), "readings": len(reads)}


def remind() -> int:
    """Called by the scheduler: says once a day that numbers are due. Reading them is yours until a platform is connected."""
    hours = float(_conf().get("remind_hours") or 0)
    if not _conf().get("enabled") or not hours or time.time() - _REMINDED[0] < hours * 3600:
        return 0
    _REMINDED[0] = time.time()
    with _app().db() as s:
        rows = due(s)
    if rows:
        from agent import activity
        activity.emit("clips.due", f"Numbers of {len(rows)} posted clip{'s' if len(rows) != 1 else ''} are due", ", ".join(f"{r['clip']} on {r['platform']} (day {r['slot']})" for r in rows[:6]),
                      source="clips")
    return len(rows)
