"""What agents get from the library. Private, held and refused items never reach them, and code decides what may be shown."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from db.materials import BORROWED, Material, MaterialPlace
from materials import search, store

SOURCES = ("web_source", "quote", "document", "idea")             # what a text can rest on or start from
PICTURES = ("film_clip", "drama", "photo", "recording", "finished_clip")
CLIPS = ("film_clip", "drama", "recording", "finished_clip")


def offer(s, cfg, query: str, kinds=(), limit: int = 6) -> List[Dict[str, Any]]:
    """The best items for a question, short enough for a prompt. `cannot_show` says why one may not stand in a video yet."""
    got = search.find(s, cfg, query, keep=lambda v: v["permission"] not in store.OFF and (not kinds or v["kind"] in kinds))
    return [{k: v[k] for k in ("key", "kind", "title", "people", "show", "channel", "url", "date", "permission", "permission_note", "topics", "files", "checked", "match")}
            | {"credit": store.needs_credit(v), "cannot_show": store.usable(v), "text": " ".join(x for x in (v["said"], v["english"], v["shows"]) if x)[:600]} for v in got[:limit]]


def picture(s, cfg, key: str) -> Dict[str, Any]:
    """The item as something to show: its file, source and the line on the screen. Raises ValueError when it may not be used."""
    got = store.by_key(s, key)
    if got is None or got[0].private:
        raise ValueError(f"the library has no item {key}")
    v = store.view(*got)
    why = store.usable(v)
    if why:
        raise ValueError(f"'{v['title']}' from the library cannot be used: {why}")
    spots = sorted(s.query(MaterialPlace).filter_by(material_id=got[0].id).filter(MaterialPlace.role.notin_(["cover", "text"])), key=lambda p: (p.state != "seen", p.role != "main"))
    rs = store.roots(cfg)
    f = next((str(rs[p.root] / p.path) for p in spots if p.root in rs), None)
    credit = store.needs_credit(v)
    return {"material": key, "kind": "clip" if v["kind"] in CLIPS else "picture", "file": f, "source": (v["show"] or v["channel"] or credit) if v["permission"] in BORROWED else None,
            "on_screen": credit, "shows": v["shows"] or v["title"], "people": v["people"], "of": v["kind"]}


def _same(t: Optional[str]) -> str:
    return re.sub(r"\W+", " ", t or "").strip().lower()


def credit_faults(s, visuals: List[Dict[str, Any]]) -> List[str]:
    """What is wrong with library items in a plan: not allowed any more, or the credit line is missing or changed. Looked up as things are now."""
    out = []
    for x in visuals:
        got = store.by_key(s, str(x.get("material") or ""))
        if got is None or got[0].private:
            out.append(f"the library has no item {x.get('material')}")
            continue
        v = store.view(*got)
        why, credit = store.usable(v), store.needs_credit(v)
        if why:
            out.append(f"'{v['title']}' from the library cannot be used: {why}")
        elif credit and _same(credit) not in _same(x.get("on_screen")):
            out.append(f"'{v['title']}' is borrowed and its credit line is not on the screen: {credit}")
    return list(dict.fromkeys(out))


def by_file(s, cfg, path: Optional[str]) -> Optional[str]:
    """The library item a file belongs to, so that a borrowed clip is known even when somebody only typed its path."""
    if not path:
        return None
    try:
        root, rel, _ = store.locate(cfg, path)
    except ValueError:
        return None
    return s.query(Material.key).join(MaterialPlace, MaterialPlace.material_id == Material.id).filter(MaterialPlace.root == root, MaterialPlace.path == rel).limit(1).scalar()


def credits(s, keys: List[str]) -> List[str]:
    """The credit lines the description must hold for these items."""
    got = [store.by_key(s, k) for k in keys]
    return list(dict.fromkeys(c for g in got if g for c in [store.needs_credit(store.view(*g))] if c))


def songs(s, cfg, moods) -> Dict[str, List[Dict[str, Any]]]:
    """Up to three songs for each mood that are cleared for use, with their credit. A song has its mood among its topics."""
    out = {}
    for mood in sorted(moods):
        got = search.find(s, cfg, kind="song", topic=mood, keep=lambda v: not store.usable(v))[:3]
        if got:
            out[mood] = [{"material": v["key"], "title": v["title"], "credit": store.needs_credit(v)} for v in got]
    return out


def note_use(s, keys: List[str], used_in: str, day: str) -> None:
    for k in dict.fromkeys(keys):
        got = store.by_key(s, k)
        if got:
            store.add_use(s, got[0], used_in, None, day)
