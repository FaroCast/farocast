"""One item as the rest of the app sees it, its places, and where it was used."""
from __future__ import annotations

import datetime as dt
import pathlib
import re
from typing import Any, Dict, List, Optional, Tuple

from db.clips import Clip
from db.materials import BORROWED, OFF, Material, MaterialPlace, MaterialUse

OF_CLIP = {"yes": "granted", "no": "no", "held": "held", "open": "unknown"}  # the clip log decides about a finished clip
FIELDS = ["title", "people", "show", "channel", "url", "date", "credit", "permission", "permission_note", "licence", "licence_proof", "starts", "ends", "said",
          "english", "shows", "language", "topics", "notes", "private", "checked"]
OWN_OF_CLIP = {"topics", "notes", "english", "private", "checked"}  # what may be added here to a clip from the log


def conf(cfg: Dict[str, Any]) -> Dict[str, Any]:
    return cfg.get("library") or {}


# ---------- folders ----------

def roots(cfg: Dict[str, Any]) -> Dict[str, pathlib.Path]:
    out = {"content": pathlib.Path(str((cfg.get("workspace") or {}).get("root") or ".")).expanduser()}
    for name, v in (conf(cfg).get("roots") or {}).items():
        p = v.get("path") if isinstance(v, dict) else v
        if p:
            out[str(name)] = pathlib.Path(str(p)).expanduser()
    return out


def there(folder: pathlib.Path) -> bool:
    """Is the drive plugged in? An empty folder is a mount point without its drive."""
    try:
        return folder.is_dir() and next(folder.iterdir(), None) is not None
    except OSError:
        return False


def _plain(t: str) -> str:
    return " " + re.sub(r"[\W_]+", " ", t.lower()).strip() + " "


def never(cfg: Dict[str, Any], path: str) -> bool:
    """True when a folder or file name holds a word from library.never. The path starts at the root, so the name of the drive does not count."""
    return any(_plain(str(w)).rstrip() in _plain(path) for w in conf(cfg).get("never") or [] if str(w).strip())


def locate(cfg: Dict[str, Any], value: Any) -> Tuple[str, str, Dict[str, Any]]:
    """(root, path below it, the rest) of a place as a file or a form gives it. Raises ValueError with a plain reason."""
    d = {"path": value} if isinstance(value, str) else dict(value) if isinstance(value, dict) else {}
    raw, rs = str(d.get("path") or "").strip(), roots(cfg)
    if not raw:
        raise ValueError("a place needs a path")
    name, p = d.get("root"), pathlib.Path(raw).expanduser()
    if p.is_absolute():
        fits = sorted(((n, r) for n, r in rs.items() if p.is_relative_to(r)), key=lambda x: -len(str(x[1])))
        if not fits:
            raise ValueError(f"{raw} lies in no folder named under library.roots")
        name, p = fits[0][0], p.relative_to(fits[0][1])
    name = name or "content"
    if name not in rs:
        raise ValueError(f"there is no root called {name}; known are {', '.join(rs)}")
    if ".." in p.parts or str(p) in ("", "."):
        raise ValueError(f"{raw} is not a path below {name}")
    if never(cfg, str(p)):
        raise ValueError("the name of a folder or file is on the list library.never")
    return str(name), str(p), d


def look(cfg: Dict[str, Any], places: List[MaterialPlace]) -> Dict[str, int]:
    """Look whether the files are there. A drive that is not plugged in is 'not reachable', which says nothing about its files."""
    rs, n = roots(cfg), {"seen": 0, "missing": 0, "not_reachable": 0}
    up = {k: there(v) for k, v in rs.items()}
    for p in places:
        state = "not_reachable"
        if up.get(p.root):
            try:
                st = (rs[p.root] / p.path).stat()
                state, p.seen_at = "seen", dt.datetime.now(dt.timezone.utc)
                if p.size != st.st_size and (rs[p.root] / p.path).is_file():
                    p.size, p.sha256 = st.st_size, p.sha256 if p.size is None else None  # another file now lies there, so its old checksum is wrong
            except (FileNotFoundError, NotADirectoryError):
                state = "missing"
            except OSError:
                pass
        if p.state != state:
            p.state = state
        n[state] += 1
    return n


def add_place(s, cfg, m: Material, value: Any) -> bool:
    """Add one place. Returns False when it is known. Nothing is ever taken away."""
    root, path, d = locate(cfg, value)
    old = s.query(MaterialPlace).filter_by(material_id=m.id, root=root, path=path).first()
    if old:
        if d.get("sha256") and not old.sha256:
            old.sha256 = str(d["sha256"]).lower()
        return False
    s.add(MaterialPlace(material_id=m.id, root=root, path=path, role=str(d.get("role") or "main")[:16], size=int(d["size"]) if d.get("size") else None,
                        sha256=str(d["sha256"]).lower() if d.get("sha256") else None))
    s.flush()
    return True


def add_use(s, m: Material, used_in: str, link: Optional[str] = None, used_on: Optional[str] = None) -> bool:
    used_in = used_in.strip()[:512]
    if not used_in or s.query(MaterialUse).filter_by(material_id=m.id, used_in=used_in).first():
        return False
    s.add(MaterialUse(material_id=m.id, used_in=used_in, link=link, used_on=used_on))
    s.flush()
    return True


# ---------- one item ----------

def _people(t: Optional[str]) -> List[str]:
    return [x.strip() for x in re.split(r",|;| and | & ", t or "") if x.strip()]


def view(m: Material, c: Optional[Clip] = None) -> Dict[str, Any]:
    """An item with every field filled. A linked clip is read from the clip log, so a decision taken there counts at once."""
    v = {"key": m.key, "kind": m.kind, "clip": None, **{f: getattr(m, f) for f in FIELDS}, "added_on": m.added_on, "added_by": m.added_by}
    if c is not None:
        v |= {"clip": c.clip_id, "title": c.title or c.clip_id, "people": _people(c.speaker), "show": c.show, "url": c.full_show, "date": c.recorded, "credit": c.music_credit,
              "permission": OF_CLIP.get(c.permission, "unknown"), "permission_note": c.condition, "said": c.first_words, "shows": c.second_line, "language": c.language,
              "ends": c.seconds, "topics": list(dict.fromkeys([x for x in (c.mood, c.hook_type, c.kind) if x] + (m.topics or []))),
              "notes": "\n".join(x for x in (m.notes, c.question, f"Music: {c.music}" if c.music else None) if x)}
    v["people"], v["topics"] = v["people"] or [], v["topics"] or []
    return v


def usable(v: Dict[str, Any]) -> Optional[str]:
    """None when the item may be shown in a video, else the reason in plain words."""
    if v["permission"] in OFF:
        return "it may not be used" if v["permission"] == "no" else "it waits for a decision"
    if v["permission"] == "unknown":
        return "nobody has checked whether it may be used"
    if v["permission"] in ("credit", "excerpt") and not (v["credit"] or "").strip():
        return "it is borrowed and has no credit line yet"
    return None


def needs_credit(v: Dict[str, Any]) -> Optional[str]:
    return (v["credit"] or "").strip() or None if v["permission"] in BORROWED else None


def by_key(s, key: str) -> Optional[Tuple[Material, Optional[Clip]]]:
    m = s.query(Material).filter_by(key=key).first()
    return (m, s.get(Clip, m.clip_id) if m.clip_id else None) if m else None


def link_clips(s) -> int:
    """One pointing row for every clip of the log that has none yet."""
    from materials import search
    have = {x for (x,) in s.query(Material.clip_id).filter(Material.clip_id.isnot(None))}
    n = 0
    for c in s.query(Clip).all():
        if c.id not in have:
            key = c.clip_id if not s.query(Material).filter_by(key=c.clip_id).first() else f"clip.{c.clip_id}"
            s.add(Material(key=key[:160], kind="finished_clip", clip_id=c.id, added_on=(c.created_at or dt.datetime.now()).strftime("%Y-%m-%d"), added_by="clip log"))
            n += 1
    s.flush()
    for m, c in s.query(Material, Clip).join(Clip, Material.clip_id == Clip.id):  # titles and music may have changed in the log
        search.put(s, m, c)
    return n
