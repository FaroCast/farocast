"""Reads a file of items (docs/library.md). Everything is checked before anything is stored, and nothing is ever deleted."""
from __future__ import annotations

import csv
import datetime as dt
import json
import pathlib
import re
from typing import Any, Dict, List, Optional, Tuple

from db.clips import Clip
from db.materials import KINDS, PERMISSIONS, Material, MaterialPlace
from materials import search, store

LISTS = ("people", "topics", "places", "used_in", "uses")
TEXTS = {"title": 512, "show": 255, "channel": 255, "url": 1024, "date": 64, "licence": 255, "licence_proof": 1024, "language": 64,
         "credit": 0, "permission_note": 0, "said": 0, "english": 0, "shows": 0, "notes": 0}  # 0: as long as it likes
KNOWN = {"id", "kind", "clip", "permission", "starts", "ends", "private", "checked", "added_on", "added_by", *LISTS, *TEXTS}
_DATE = re.compile(r"\d{4}(-\d{2}(-\d{2})?)?$")


def seconds(v: Any) -> Optional[float]:
    """12.5, "12.5" or "1:02:03.5" as seconds."""
    if v is None or v == "":
        return None
    parts = [float(x) for x in str(v).strip().split(":")]
    if len(parts) > 3 or min(parts) < 0:
        raise ValueError
    return round(sum(x * 60 ** i for i, x in enumerate(reversed(parts))), 3)


def _flag(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    t = str(v).strip().lower()
    if t not in ("true", "yes", "1", "false", "no", "0"):
        raise ValueError
    return t in ("true", "yes", "1")


def read(f: pathlib.Path) -> List[Tuple[int, Dict[str, Any]]]:
    """(line number, row). A CSV cell of a list field is split at |."""
    text = f.read_text(encoding="utf-8-sig")
    if f.suffix.lower() == ".csv":
        rows = [(i + 2, dict(r)) for i, r in enumerate(csv.DictReader(text.splitlines(keepends=True)))]
        return [(n, {k: ([x.strip() for x in v.split("|") if x.strip()] if k in LISTS else v) for k, v in r.items() if k and v}) for n, r in rows]
    out, bad = [], []
    for n, line in enumerate(text.splitlines(), 1):
        if line.strip() and not line.lstrip().startswith("#"):
            try:
                r = json.loads(line)
                out.append((n, r)) if isinstance(r, dict) else bad.append(f"line {n}: not an object")
            except json.JSONDecodeError as exc:
                bad.append(f"line {n}: not valid JSON ({exc.msg} at character {exc.pos + 1})")
    if bad:
        raise ValueError(_faults(bad))
    return out


def _faults(bad: List[str]) -> str:
    return f"{len(bad)} faults, nothing was imported: " + "; ".join(bad[:12]) + (f"; and {len(bad) - 12} more" if len(bad) > 12 else "")


def tidy(cfg, r: Dict[str, Any], bad: List[str]) -> Dict[str, Any]:
    """The given fields of one row in their stored form. Empty ones are left out, so they never erase anything."""
    out: Dict[str, Any] = {}
    r = {k: v for k, v in r.items() if v not in (None, "", [], {})}
    for k, most in TEXTS.items():
        if k in r:
            t = str(r[k]).strip()
            if most and len(t) > most:
                bad.append(f"{k} has more than {most} characters")
            elif t:
                out[k] = t
    for k, pick in (("kind", KINDS), ("permission", PERMISSIONS)):
        if k in r:
            if r[k] not in pick:
                bad.append(f"{k} is '{r[k]}'; it can be {', '.join(pick)}")
            else:
                out[k] = r[k]
    for k in ("people", "topics"):
        if k in r:
            v = r[k] if isinstance(r[k], list) else [r[k]]
            out[k] = list(dict.fromkeys(str(x).strip() for x in v if str(x).strip()))
    for k, fn, what in (("starts", seconds, "a time"), ("ends", seconds, "a time"), ("private", _flag, "true or false"), ("checked", _flag, "true or false")):
        if k in r:
            try:
                out[k] = fn(r[k])
            except ValueError:
                bad.append(f"{k} is '{r[k]}', which is not {what}")
    if out.get("ends") is not None and out["ends"] <= (out.get("starts") or 0):
        bad.append("ends lies before starts")
    if "date" in out and not _DATE.match(out["date"]):
        bad.append(f"date is '{out['date']}'; write 2026-12-19, 2026-12 or 2026")
    if "added_on" in r and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(r["added_on"])):
        bad.append("added_on needs a full date, 2026-12-19")
    out["_places"] = []
    for p in r.get("places", []) if isinstance(r.get("places", []), list) else [r["places"]]:
        try:
            root, path, d = store.locate(cfg, p)
            if d.get("sha256") and not re.fullmatch(r"[0-9a-fA-F]{64}", str(d["sha256"])):
                raise ValueError(f"the sha256 of {path} is not a checksum")
            out["_places"].append({**d, "root": root, "path": path, "size": int(d["size"]) if d.get("size") else None})
        except (ValueError, TypeError) as exc:
            bad.append(str(exc))
    out["_used_in"] = [u if isinstance(u, dict) else {"where": str(u)} for u in (r.get("used_in", []) if isinstance(r.get("used_in", []), list) else [r["used_in"]])]
    if any(not str(u.get("where") or "").strip() for u in out["_used_in"]):
        bad.append("used_in needs to say where")
    out["_uses"] = [str(x) for x in (r.get("uses", []) if isinstance(r.get("uses", []), list) else [r["uses"]])]
    out["_extra"] = {k: v for k, v in r.items() if k not in KNOWN}
    return out


def apply(s, cfg, m: Material, v: Dict[str, Any], *, by_hand: bool = False) -> Tuple[bool, int]:
    """Write the fields onto the item. Returns (changed, how many fields of a person were kept)."""
    changed, kept, mine = False, 0, list(m.yours or [])
    for k in store.FIELDS + ["kind"]:
        if k not in v or (m.clip_id and k not in store.OWN_OF_CLIP) or getattr(m, k) == v[k]:
            continue
        if not by_hand and k in mine:
            kept += 1
            continue
        setattr(m, k, v[k])
        changed = True
        if by_hand and k not in mine:
            mine.append(k)
    if mine != (m.yours or []):
        m.yours = mine
    extra = {**(m.extra or {}), **v.get("_extra", {})}
    if extra != (m.extra or {}):
        m.extra, changed = extra, True
    for p in v.get("_places", []):
        changed |= store.add_place(s, cfg, m, p)
    for u in v.get("_used_in", []):
        changed |= store.add_use(s, m, str(u["where"]), u.get("link"), str(u["date"])[:10] if u.get("date") else None)
    return changed, kept


def import_rows(s, cfg, rows: List[Tuple[int, Dict[str, Any]]], by: str = "import", dry: bool = False) -> Dict[str, Any]:
    """Raises ValueError with every fault and its line; then nothing was stored. The caller commits."""
    store.link_clips(s)
    bad, ready, seen = [], [], set()
    clips = {c.clip_id: c for c in s.query(Clip)}
    of_clip = {m.clip_id: m for m in s.query(Material).filter(Material.clip_id.isnot(None))}
    have = {m.key: m for m in s.query(Material)}
    for n, r in rows:
        mine: List[str] = []
        key, clip = str(r.get("id") or "").strip(), str(r.get("clip") or "").strip()
        v = tidy(cfg, r, mine)
        if clip and clip not in clips:
            mine.append(f"the clip log has no clip {clip}")
        elif clip:
            key = of_clip[clips[clip].id].key
        elif not re.fullmatch(r"[\w.-]{1,160}", key):
            mine.append("id is missing or holds other characters than letters, digits, - _ and .")
        elif key not in have and not (v.get("title") and v.get("kind")):
            mine += [f"{k} is missing" for k in ("kind", "title") if not v.get(k) and not any(x.startswith(k) for x in mine)]
        if key and key in seen:
            mine.append(f"{key} stands twice in the file")
        seen.add(key)
        bad += [f"line {n}{f' ({key})' if key else ''}: {x}" for x in mine]
        ready.append((n, key, v, r))
    for n, key, v, _ in ready:
        bad += [f"line {n} ({key}): uses names {x}, which is nowhere" for x in v["_uses"] if x not in have and x not in seen]
    if bad:
        raise ValueError(_faults(bad))
    out: Dict[str, Any] = {"rows": len(rows), "new": 0, "changed": 0, "same": 0, "kept_yours": 0, "places": {}, "unknown_fields": sorted({k for _, _, v, _ in ready for k in v["_extra"]}), "look_alike": []}
    if dry:
        out["new"] = sum(k not in have for _, k, _, _ in ready)
        return out
    search.create(s) if search._sqlite(s) else None
    today, touched = dt.date.today().isoformat(), []
    for n, key, v, r in ready:
        m, fresh = have.get(key), key not in have
        if fresh:
            m = have[key] = Material(key=key, kind=v["kind"], title=v["title"], added_on=str(r.get("added_on") or today), added_by=str(r.get("added_by") or by)[:64])
            s.add(m)
            s.flush()
        changed, kept = apply(s, cfg, m, v)
        out["kept_yours"] += kept
        out["new" if fresh else "changed" if changed else "same"] += 1
        touched.append((m, v, fresh))
    for m, v, _ in touched:
        for other in v["_uses"]:
            store.add_use(s, have[other], f"item:{m.key}")
    ids = [m.id for m, _, _ in touched]
    places = [p for i in range(0, len(ids), 500) for p in s.query(MaterialPlace).filter(MaterialPlace.material_id.in_(ids[i:i + 500]))]
    out["places"] = store.look(cfg, places)
    s.flush()
    for m, _, _ in touched:
        search.put(s, m, s.get(Clip, m.clip_id) if m.clip_id else None, ready=True)
    out["look_alike"] = _doubles(s, [m for m, _, fresh in touched if fresh])
    return out


def _doubles(s, new: List[Material]) -> List[str]:
    """New items that look like one that is there already. Only said, never merged."""
    sign = lambda m: [x for x in ((m.kind, "t", (m.title or "").lower(), m.show, m.starts), (m.kind, "u", m.url, m.starts, m.title and m.title.lower()) if m.url else None) if x]
    seen: Dict[Any, str] = {}
    fresh, out = {m.key for m in new}, []
    for m in sorted(s.query(Material).filter(Material.clip_id.is_(None)), key=lambda m: m.key in fresh):
        hit = next((seen[x] for x in sign(m) if x in seen), None)
        if hit and m.key in fresh:
            out.append(f"{m.key} looks like {hit}")
        for x in sign(m):
            seen.setdefault(x, m.key)
    return out[:50]


def import_file(s, cfg, f: pathlib.Path, by: str = "import", dry: bool = False) -> Dict[str, Any]:
    rows = read(f)
    if not rows:
        raise ValueError(f"{f.name} holds no items")
    return import_rows(s, cfg, rows, by, dry)
