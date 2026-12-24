"""Search over the library with SQLite's own full-text index (FTS5).

Two small tables: words (for ranking and beginnings of words) and letter triples (for parts of words). They hold copies and can be rebuilt.
Some languages written in Latin letters (Hindi or Urdu, for example) have no fixed spelling, so a word is also looked up by how it
sounds: shadi, shaadi and shadee are one word here. The list of words
to compare with is the index's own (fts5vocab); nothing has to be maintained. Better matches come first:

  words     every word is there, as typed or as the beginning of a word
  spelling  every word is there, some spelt differently
  part      the letters stand inside words
  some      at least half of the words are there; only when there is little else
"""
from __future__ import annotations

import difflib
import functools
import re
import unicodedata
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy import func, text

from db.clips import Clip
from db.materials import Material, MaterialPlace
from materials import store

COLS = {"title": 10, "people": 7, "source": 5, "topics": 6, "said": 3, "about": 3, "notes": 1}  # column and its weight
WORDS, PARTS, VOCAB = "materials_words1", "materials_parts1", "materials_vocab1"  # a new number when the columns change; the old ones are then unused
STOP = set("""a an and any are as at be but by did do does for from had has have he her his how i if in into is it its me my no not of on or our she so some that the their them then
there these they this those to was we were what when where which who why will with you your find show about like clip film video photo
ka ki ke ko se mein main hai hain ho tha thi the aur ya yeh ye woh wo kya jo bhi ne par""".split())


# ---------- sound of a word ----------

_SOUND = [(r"x", "ks"), (r"khw|khu(?=a)", "k"), (r"sch|sh", "S"), (r"ch", "C"), (r"ph", "f"), (r"zh", "z"), (r"(?<=[bcdgjkprtql])h", ""), (r"c(?=[eiy])", "s"), (r"[cq]", "k"), (r"w", "v"),
          (r"ai|ay|ei|ey", "e"), (r"aa+", "a"), (r"ee+|ea|ie$|y", "i"), (r"oo+|ou|o", "u"), (r"([a-zSC])\1+", r"\1")]


@functools.lru_cache(maxsize=200_000)
def sound(word: str) -> str:
    """A rough key for how a word in Latin letters sounds, tuned for Hindi and Urdu written in Latin letters. Other scripts come back unchanged."""
    w = "".join(c for c in unicodedata.normalize("NFKD", word.lower()) if not unicodedata.combining(c))
    for a, b in _SOUND:
        w = re.sub(a, b, w)
    return w


def _bones(s: str) -> str:
    """The consonants. A closing n after a vowel (nahin, hain) is often only breathed, so it does not count."""
    return re.sub(r"[aeiu]", "", re.sub(r"(?<=[aeiu])n$", "", s))


def alike(a: str, b: str) -> bool:
    """Do two words, given as sounds, count as spellings of one word?"""
    if a == b:
        return True
    x, y = _bones(a), _bones(b)
    return len(x) >= 2 and x == y and difflib.SequenceMatcher(None, a, b).ratio() >= .8


def tokens(q: str) -> List[str]:
    t = "".join(c for c in unicodedata.normalize("NFKD", q.lower()) if not unicodedata.combining(c))
    words = list(dict.fromkeys(re.findall(r"[^\W_]+", t)))
    return [w for w in words if w not in STOP] or words


# ---------- the index ----------

def _sqlite(s) -> bool:
    return s.get_bind().dialect.name == "sqlite"


def create(s) -> None:
    s.execute(text(f"CREATE VIRTUAL TABLE IF NOT EXISTS {WORDS} USING fts5({', '.join(COLS)}, tokenize='unicode61 remove_diacritics 2', prefix='2 3')"))
    s.execute(text(f"CREATE VIRTUAL TABLE IF NOT EXISTS {PARTS} USING fts5(body, tokenize='trigram')"))
    s.execute(text(f"CREATE VIRTUAL TABLE IF NOT EXISTS {VOCAB} USING fts5vocab('{WORDS}', 'row')"))


def ensure(s) -> bool:
    """Make the index when it is not there, and build it again when it does not fit the items. False on another database."""
    if not _sqlite(s):
        return False
    create(s)
    if s.execute(text(f"SELECT count(*) FROM {WORDS}_docsize")).scalar() != s.query(func.count(Material.id)).scalar():
        rebuild(s)
    s.commit()  # a search changes nothing but the index; without this it would be built again by every request
    return True


def rebuild(s) -> int:
    s.execute(text(f"DELETE FROM {WORDS}"))
    s.execute(text(f"DELETE FROM {PARTS}"))
    rows = s.query(Material, Clip).outerjoin(Clip, Material.clip_id == Clip.id).all()
    for m, c in rows:
        put(s, m, c, ready=True)
    return len(rows)


def _row(mid) -> int:
    return mid.int & (2 ** 62 - 1)


def put(s, m: Material, c: Optional[Clip] = None, ready: bool = False) -> None:
    """Index one item, in the same transaction as the change to it."""
    if not _sqlite(s):
        return
    if not ready:
        create(s)
    v, r = store.view(m, c), _row(m.id)
    doc = {"title": v["title"], "people": " ; ".join(v["people"]), "source": " ; ".join(str(v[k]) for k in ("show", "channel", "credit", "licence", "date", "url") if v[k]),
           "topics": " ; ".join([*v["topics"], v["kind"].replace("_", " "), v["language"] or ""]), "said": " \n ".join(x for x in (v["said"], v["english"]) if x), "about": v["shows"],
           "notes": " \n ".join([x for x in (v["notes"], v["permission_note"], v["key"].replace("_", " ")) if x] + [str(x) for x in (m.extra or {}).values()]
                                + [p for (p,) in s.query(MaterialPlace.path).filter_by(material_id=m.id)])}
    doc = {k: x or "" for k, x in doc.items()}
    joined = {w.replace("-", "") for w in re.findall(r"[^\W_]+(?:-[^\W_]+)+", " ".join(doc[k] for k in ("title", "topics", "said", "about"))) if len(w) <= 30}
    doc["notes"] += " \n " + " ".join(sorted(joined))  # dot-com is found as dotcom too
    s.execute(text(f"DELETE FROM {WORDS} WHERE rowid=:r"), {"r": r})
    s.execute(text(f"DELETE FROM {PARTS} WHERE rowid=:r"), {"r": r})
    s.execute(text(f"INSERT INTO {WORDS}(rowid, {', '.join(COLS)}) VALUES (:r, {', '.join(':' + k for k in COLS)})"), {"r": r, **doc})
    s.execute(text(f"INSERT INTO {PARTS}(rowid, body) VALUES (:r, :b)"), {"r": r, "b": "\n".join(doc.values())})


# ---------- asking ----------

def spellings(s, term: str, most: int = 12) -> List[str]:
    """Words of the index that are this word spelt differently; a typing error is only looked for when nothing else fits."""
    vocab = [(t, n) for t, n in s.execute(text(f"SELECT term, doc FROM {VOCAB}"))]
    key = sound(term)
    got = sorted(((n, t) for t, n in vocab if t != term and (alike(key, sound(t)) or (len(key) >= 4 and sound(t).startswith(key)))), reverse=True)
    out = [t for _, t in got[:most]]
    if len(term) > 3 and term.endswith("s"):
        out.append(term[:-1])
    if not out and len(term) >= 5 and not any(t.startswith(term) for t, _ in vocab):
        out = difflib.get_close_matches(term, [t for t, _ in vocab], n=4, cutoff=.8)
    return out


def _quoted(t: str) -> str:
    return f'"{t}"' + ("*" if len(t) > 2 else "")


def ranked(s, q: str) -> Tuple[List[Tuple[int, str]], List[str]]:
    """((row, kind of match) best first, the words that were looked for)"""
    words = tokens(q)
    if not words:
        return [], []
    w = ", ".join(str(x) for x in COLS.values())
    ask = lambda m: [r for (r,) in s.execute(text(f"SELECT rowid FROM {WORDS} WHERE {WORDS} MATCH :m ORDER BY bm25({WORDS}, {w})"), {"m": m})]
    out: Dict[int, str] = {}
    add = lambda rows, how: [out.setdefault(r, how) for r in rows]
    add(ask(" AND ".join(map(_quoted, words))), "words")
    more = {t: spellings(s, t) for t in words}
    groups = ["(" + " OR ".join([_quoted(t), *[f'"{x}"' for x in more[t]]]) + ")" for t in words]
    if any(more.values()):
        add(ask(" AND ".join(groups)), "spelling")
    long = [t for t in words if len(t) >= 3]
    if long and len(long) == len(words):
        add([r for (r,) in s.execute(text(f"SELECT rowid FROM {PARTS} WHERE {PARTS} MATCH :m ORDER BY rank"), {"m": " AND ".join(f'"{t}"' for t in long)})], "part")
    if len(out) < 3 and len(words) > 1:
        hits: Dict[int, int] = {}
        for g in groups:
            for r in ask(g):
                hits[r] = hits.get(r, 0) + 1
        order = {r: i for i, r in enumerate(ask(" OR ".join(groups)))}
        add(sorted((r for r, n in hits.items() if n * 2 >= len(words)), key=lambda r: (-hits[r], order.get(r, 0))), "some")
    return list(out.items()), words + [x for v in more.values() for x in v]


def _elsewhere(s, q: str) -> Tuple[List[Tuple[int, str]], List[str]]:
    """Another database than SQLite: every word must stand somewhere in the item. Slow, and enough for a small library."""
    words, out = tokens(q), []
    for m, c in s.query(Material, Clip).outerjoin(Clip, Material.clip_id == Clip.id):
        body = " ".join(str(x) for x in store.view(m, c).values()).lower()
        if words and all(w in body for w in words):
            out.append((_row(m.id), "words"))
    return out, words


def excerpt(v: Dict[str, Any], words: List[str], room: int = 170) -> Optional[str]:
    """The place in the text that fits, so that you see why an item was found."""
    if not words:
        return None
    rx = re.compile(r"\b(?:" + "|".join(map(re.escape, words)) + ")", re.I)
    for f in ("said", "english", "shows", "notes", "permission_note"):
        t = re.sub(r"\s+", " ", v.get(f) or "")
        m = rx.search(t)
        if m:
            a = max(0, m.start() - room // 3)
            return ("... " if a else "") + t[a:a + room].strip() + (" ..." if len(t) > a + room else "")
    return None


def find(s, cfg, q: str = "", *, kind: str = "", person: str = "", topic: str = "", permission: str = "", available: bool = False, private: bool = False,
         keep: Optional[Callable[[Dict[str, Any]], bool]] = None) -> List[Dict[str, Any]]:
    """Every item that fits, best first. Private ones only when asked for by the owner's own page."""
    rank, words = (ranked(s, q) if ensure(s) else _elsewhere(s, q)) if q.strip() else ([], [])
    if q.strip() and not rank:
        return []
    how, place = dict(rank), {r: i for i, (r, _) in enumerate(rank)}
    up = {k for k, v in store.roots(cfg).items() if store.there(v)}
    spots: Dict[Any, List[str]] = {}
    for mid, root, state in s.query(MaterialPlace.material_id, MaterialPlace.root, MaterialPlace.state):
        spots.setdefault(mid, []).append("here" if state == "seen" and root in up else "away" if root not in up or state == "not_reachable" else "gone")
    same = lambda want, have: any(want.lower() in h.lower() or alike(sound(want), sound(h)) for h in have)
    out = []
    rows = s.query(Material, Clip).outerjoin(Clip, Material.clip_id == Clip.id)
    for m, c in rows if private else rows.filter(Material.private.is_(False)):
        r = _row(m.id)
        if q.strip() and r not in how:
            continue
        v = store.view(m, c)
        v["files"] = next((x for x in ("here", "away", "gone") if x in spots.get(m.id, [])), "none")
        if (kind and v["kind"] != kind) or (permission and v["permission"] != permission) or (person and not same(person, v["people"])) or (topic and not same(topic, v["topics"])) \
                or (available and v["files"] != "here") or (keep and not keep(v)):
            continue
        out.append((place.get(r, 0), v | {"match": how.get(r), "excerpt": excerpt(v, words)}))
    if q.strip():
        return [v for _, v in sorted(out, key=lambda x: x[0])]
    return sorted((v for _, v in out), key=lambda v: (v["added_on"], v["title"] or ""), reverse=True)
