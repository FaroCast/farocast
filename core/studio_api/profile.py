"""Writer profile: how the owner writes (measured), and what the posts hold (proposed by the local model, confirmed by
the owner).

Style is measured with plain code from the published posts' files: sentence and paragraph length, punctuation per
1,000 words, first person, connectors, the phrases used most, per platform and per quarter. No model is involved, so
the numbers are the same every time and a draft can be checked against them.

The graph (`kg_nodes`, `kg_edges` in the ledger) has seven node types and a closed list of edges. Topics and posts come
from the ledger and are confirmed as they are. Stories, themes, people and organisations, claims and their sources are
proposed by the local model, one main post per project, and each proposal must quote the post: a quote that is not in
the post text is dropped. Stories are private until the owner makes one public. Nothing proposed is used for writing
until it is confirmed.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib
import re
import statistics as st
import threading
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()
_LOCK = threading.Lock()
_STATE: Dict[str, Any] = {"running": False, "started": None, "ended": None, "done": 0, "total": 0, "current": None,
                          "error": None, "result": None}


def _app():
    from studio_api import app as A  # noqa: WPS433
    return A


def _pc(c=None) -> Dict[str, Any]:
    return (c or _app().cfg()).get("profile") or {}


def _store_dir(c=None) -> pathlib.Path:
    from studio_api.insights import _insights_dir
    return _insights_dir(c or _app().cfg())


# ---------- the posts ----------

def _posts(c=None) -> List[Dict[str, Any]]:
    """Every published item with a file: id, platform, title, topic, date, path."""
    A = _app()
    L = A.ledger
    out: Dict[str, Dict[str, Any]] = {}
    with A.db() as s:
        for p in s.query(L.Publication).all():
            if not p.content_item_id:
                continue
            it = s.get(L.ContentItem, p.content_item_id)
            if not it or not it.source_path:
                continue
            tp = s.get(L.Topic, it.topic_id)
            k = str(it.id)
            row = out.setdefault(k, {"id": k, "platform": it.platform, "title": it.title, "path": it.source_path,
                                     "topic": tp.slug if tp else None, "topic_title": tp.title if tp else None,
                                     "date": None, "url": p.url})
            d = A.iso(p.published_at)
            if d and (not row["date"] or d < row["date"]):
                row["date"] = d
    return sorted(out.values(), key=lambda r: r["date"] or "")


def _text(path: str) -> str:
    from studio_api.comments import _file_body
    return _file_body(path, cap=int(_pc().get("max_chars", 60000)))


# ---------- style: measured, no model ----------

_URL = re.compile(r"https?://\S+|www\.\S+")
_MD = re.compile(r"!\[[^\]]*\]\([^)]*\)|\[([^\]]+)\]\([^)]*\)")
_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*")
_FIRST = {"i", "me", "my", "mine", "myself", "i'm", "i've", "i'd", "i'll", "i’m", "i’ve", "i’d", "i’ll"}
_FIRST_Q = re.compile(r"\b(i|me|my|mine|myself|we|us|our)\b|\bi['’](m|ve|d|ll)\b", re.I)
_WE = {"we", "us", "our", "ours", "we're", "we've", "we’re", "we’ve"}
_YOU = {"you", "your", "yours", "you're", "you’re", "you've", "you’ve"}
_STOP = set("""a an the and or but if then so of to in on at by for with from as is are was were be been being it its this
that these those there here which who whom whose what when where why how not no nor do does did done have has had having
i me my we us our you your he she they them their his her him than too very can could would should will shall may might
must also just only into over under about after before more most much many some any all each every other such own same
up down out off again further once one two three new like get got even still yet back way""".split())


_END = re.compile(r"^\s*(#{1,6}\s*|\*\*|__)?\s*(references|sources|bibliography|further reading|about the author|about me|"
                  r"author bio|version notes|notes on sources|image credits|acknowledg\w*|disclosure|publication details|written by)\b", re.I)
_LABEL = re.compile(r"^\s*(?:[-*]\s+)?[*_]{1,2}[^*_:]{1,40}[*_]{0,2}:[*_]{0,2}\s+\S|^\s*[*_]{1,2}[^*_]{1,40}:[*_]{1,2}\s*\S")


def _prose(t: str) -> str:
    """The writing itself: labelled record lines (**Author**: ...) dropped, and the text cut at the references, the
    author note or version notes, so footers and citations do not count as style."""
    out = []
    for line in t.splitlines():
        if _END.match(line):
            break
        if _LABEL.match(line) and len(line.split()) <= 14:
            continue
        out.append(line)
    return "\n".join(out)


def _clean_text(t: str) -> str:
    t = _MD.sub(lambda m: m.group(1) or "", t)
    t = _URL.sub("", t)
    return t


def _paragraphs(t: str) -> List[str]:
    paras = []
    for block in re.split(r"\n\s*\n", t):
        b = block.strip()
        if not b or b.startswith(("#", "|", "```", "<!--", ">")) or re.fullmatch(r"[-*_=\s]{3,}", b):
            continue
        paras.append(re.sub(r"\s+", " ", b))
    return paras


def _sentences(paras: List[str]) -> List[str]:
    out = []
    for p in paras:
        out += [x for x in re.split(r"(?<=[.!?…])\s+(?=[\"“'‘(A-Z0-9])", p) if _WORD.search(x)]
    return out


def _mattr(words: List[str], w: int = 100) -> Optional[float]:
    if len(words) < w:
        return round(len(set(words)) / len(words), 3) if words else None
    vals = [len(set(words[i:i + w])) / w for i in range(0, len(words) - w + 1, max(1, w // 4))]
    return round(sum(vals) / len(vals), 3)


def measure(text: str, c=None) -> Dict[str, Any]:
    """Style numbers of one text."""
    pc = _pc(c)
    t = _clean_text(text)
    paras = _paragraphs(t)
    sents = _sentences(paras)
    words_raw = _WORD.findall(" ".join(paras))
    words = [w.lower() for w in words_raw]
    n = len(words) or 1
    lens = [len(_WORD.findall(s)) for s in sents] or [0]
    body = " ".join(paras)
    per_k = lambda k: round(1000 * k / n, 2)  # noqa: E731
    connectors = [x.lower() for x in pc.get("connectors") or []]
    low = " " + re.sub(r"\s+", " ", body.lower()) + " "
    con = {x: len(re.findall(r"(?<![a-z])" + re.escape(x) + r"(?![a-z])", low)) for x in connectors}
    watch = [x.lower() for x in pc.get("watch_words") or []]
    return {
        "words": len(words), "sentences": len(sents), "paragraphs": len(paras),
        "sentence_mean": round(st.mean(lens), 1), "sentence_median": st.median(lens),
        "sentence_spread": round(st.pstdev(lens), 1) if len(lens) > 1 else 0.0,
        "short_share": round(sum(1 for x in lens if x <= 8) / len(lens), 3),
        "long_share": round(sum(1 for x in lens if x >= 30) / len(lens), 3),
        "paragraph_mean": round(st.mean([len(_WORD.findall(p)) for p in paras]), 1) if paras else 0,
        "colons": per_k(len(re.findall(r":(?!//)", body))), "semicolons": per_k(body.count(";")),
        "em_dashes": per_k(body.count("—") + body.count(" -- ")), "questions": per_k(body.count("?")),
        "exclamations": per_k(body.count("!")), "ellipses": per_k(body.count("...") + body.count("…")),
        "parentheses": per_k(body.count("(")),
        "first_person": per_k(sum(1 for w in words if w in _FIRST)), "we": per_k(sum(1 for w in words if w in _WE)),
        "you": per_k(sum(1 for w in words if w in _YOU)),
        "contractions": per_k(sum(1 for w in words_raw if re.search(r"[a-z]['’](s|t|re|ve|ll|d|m)$", w.lower()))),
        "variety": _mattr(words),
        "connectors": {k: v for k, v in con.items() if v},
        "watch_words": {w: len(re.findall(r"\b" + re.escape(w) + r"\b", low)) for w in watch if re.search(r"\b" + re.escape(w) + r"\b", low)},
    }


METRICS = [  # (key, label, unit)
    ("sentence_mean", "Words per sentence", "words"), ("sentence_spread", "Sentence length spread", "words"),
    ("short_share", "Short sentences (8 words or fewer)", "share"), ("long_share", "Long sentences (30 words or more)", "share"),
    ("paragraph_mean", "Words per paragraph", "words"), ("first_person", "I, me, my", "per 1,000 words"),
    ("we", "We, us, our", "per 1,000 words"), ("you", "You, your", "per 1,000 words"),
    ("questions", "Questions", "per 1,000 words"), ("colons", "Colons", "per 1,000 words"),
    ("semicolons", "Semicolons", "per 1,000 words"), ("em_dashes", "Em dashes", "per 1,000 words"),
    ("ellipses", "Ellipses", "per 1,000 words"), ("parentheses", "Brackets", "per 1,000 words"),
    ("contractions", "Contractions", "per 1,000 words"), ("variety", "Word variety (MATTR)", "0 to 1"),
]


def _band(vals: List[float]) -> Dict[str, Any]:
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return {"median": None, "low": None, "high": None, "n": 0}
    q = st.quantiles(vals, n=4) if len(vals) >= 4 else [vals[0], st.median(vals), vals[-1]]
    return {"median": round(st.median(vals), 3), "low": round(q[0], 3), "high": round(q[2], 3), "n": len(vals)}


def _phrases(texts: List[str], top: int) -> List[Dict[str, Any]]:
    """Two and three word phrases without stop words at the ends, counted once per post, used in three posts or more."""
    df: Counter = Counter()
    for t in texts:
        w = [x.lower().strip("'’-") for x in _WORD.findall(_clean_text(t))]
        grams = set()
        for k in (2, 3):
            for i in range(len(w) - k + 1):
                g = w[i:i + k]
                if g[0] in _STOP or g[-1] in _STOP or any(len(x) < 3 for x in (g[0], g[-1])):
                    continue
                grams.add(" ".join(g))
        df.update(grams)
    return [{"phrase": p, "posts": n} for p, n in df.most_common(top * 3) if n >= 3][:top]


def style_profile(c=None) -> Dict[str, Any]:
    c = c or _app().cfg()
    pc = _pc(c)
    min_words = int(pc.get("min_words", 80))
    rows = []
    texts_by_platform: Dict[str, List[str]] = defaultdict(list)
    raw = []
    for p in _posts(c):
        t = _prose(_text(p["path"]))
        if t:
            raw.append((p, t))
    # Furniture: text repeated across posts (a profile sidebar, follower counts, a sign-off, a "recommended" list from an
    # imported page) is not writing. Any run of six words found in several posts (numbers aside) is cut out wherever it
    # appears; real sentences almost never repeat six words exactly across that many posts.
    n_gram, need = 6, int(pc.get("boilerplate_posts", 5))
    norm_w = lambda w: re.sub(r"[0-9]+", "#", w.lower())  # noqa: E731
    df: Counter = Counter()
    toks = []
    for _p, t in raw:
        ms = list(re.finditer(r"[A-Za-z0-9][A-Za-z0-9'’.-]*", t))
        ws = [norm_w(m.group(0)) for m in ms]
        toks.append((ms, ws))
        df.update({tuple(ws[i:i + n_gram]) for i in range(len(ws) - n_gram + 1)})
    common = {g for g, k in df.items() if k >= need}
    for (p, t), (ms, ws) in zip(raw, toks):
        cover = [False] * len(ws)
        for i in range(len(ws) - n_gram + 1):
            if tuple(ws[i:i + n_gram]) in common:
                cover[i:i + n_gram] = [True] * n_gram
        cut, i = [], 0
        while i < len(ws):
            if cover[i]:
                j = i
                while j + 1 < len(ws) and cover[j + 1]:
                    j += 1
                cut.append((ms[i].start(), ms[j].end()))
                i = j + 1
            else:
                i += 1
        for a0, b0 in reversed(cut):
            t = t[:a0] + t[b0:]
        m = measure(t, c)
        if m["words"] < min_words:
            continue
        rows.append({**{k: p[k] for k in ("id", "platform", "title", "date", "topic")}, **m})
        texts_by_platform[p["platform"]].append(t)
    by_platform = {}
    for plat in sorted({r["platform"] for r in rows}):
        rs = [r for r in rows if r["platform"] == plat]
        by_platform[plat] = {"posts": len(rs), "words": int(st.median([r["words"] for r in rs])),
                             **{k: _band([r[k] for r in rs]) for k, _l, _u in METRICS}}
    con = Counter()
    for r in rows:
        con.update(r["connectors"])
    watch = Counter()
    for r in rows:
        watch.update(r["watch_words"])
    quarters: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    long_form = set(pc.get("long_form") or ["substack", "medium", "linkedin_newsletter"])
    for r in rows:
        if r["date"] and r["platform"] in long_form:
            d = dt.date.fromisoformat(r["date"][:10])
            quarters[f"{d.year} Q{(d.month - 1) // 3 + 1}"].append(r)
    trend = [{"quarter": q, "posts": len(rs), **{k: round(st.median([r[k] for r in rs]), 2)
                                                   for k in ("sentence_mean", "first_person", "colons", "questions", "paragraph_mean")}}
             for q, rs in sorted(quarters.items())]
    out = {"at": _app().now().isoformat(), "posts": len(rows), "furniture_runs": len(common), "metrics": [{"key": k, "label": l, "unit": u} for k, l, u in METRICS],
           "overall": {k: _band([r[k] for r in rows]) for k, _l, _u in METRICS}, "by_platform": by_platform,
           "connectors": [{"word": w, "count": n} for w, n in con.most_common()],
           "watch_words": [{"word": w, "count": n} for w, n in watch.most_common()],
           "phrases": _phrases([t for ts in texts_by_platform.values() for t in ts], int(pc.get("phrases", 25))),
           "trend": trend,
           "per_post": [{k: r[k] for k in ("id", "platform", "title", "date", "topic", "words", "sentence_mean", "first_person", "colons", "questions")}
                        for r in rows]}
    (_store_dir(c) / "profile-style.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    return out


def _style_cached(c=None) -> Optional[Dict[str, Any]]:
    f = _store_dir(c) / "profile-style.json"
    return json.loads(f.read_text()) if f.exists() else None


# ---------- the graph: proposals with quotes ----------

def _norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("—", "-").replace("–", "-")
    s = re.sub("[\u2010\u2011\u2012]", "-", s)  # the model writes some hyphens as non-breaking or figure hyphens
    return re.sub(r"[^a-z0-9'\"-]+", " ", s).strip()


def _key(s: str) -> str:
    return re.sub(r"\s+", " ", _norm(s))[:300]


def quote_in(quote: str, text: str) -> bool:
    q = _norm(quote or "")
    return len(q) >= int(_pc().get("min_quote_chars", 12)) and q in _norm(text)


EXTRACT = """You read one published post by a writer and list what it holds, for the writer's own records. Use only
what the post says. Every story, claim and entity needs "quote": words copied exactly from the post (8 to 30 words),
or it will be discarded. No emojis, no em dashes. JSON only:
{{"tone": [up to three of: {tones}],
 "stories": [{{"title": "<short name>", "summary": "<one sentence addressed to the writer as you, e.g. You steered by the stars when the radar failed>", "quote": "..."}}],
 "themes": ["<two to four words each, at most five>"],
 "entities": [{{"name": "...", "kind": "person|organisation|tool|place|work|event", "quote": "..."}}],
 "claims": [{{"claim": "<the claim in one sentence>", "source": "<the source the post cites for it, or null>", "quote": "..."}}]}}
A story is something that happened to the writer or that they saw or did themselves (an experience, an incident, a
memory), told in the first person. General examples, news and other people's stories are not the writer's stories.
At most five entities and five claims: the ones the post depends on."""


def _theme_key(label: str) -> str:
    """Themes that differ only in hyphens, spacing or a plural ending are one theme: self-similarity, self similarity."""
    words = re.sub(r"[-\s]+", " ", _norm(label)).split()
    w = words[-1] if words else ""
    if len(w) > 4 and w.endswith("ies"):
        words[-1] = w[:-3] + "y"   # similarities, policies
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        words[-1] = w[:-1]         # cycles, threats; not process, status, analysis
    return " ".join(words)[:300]


def _node(s, L, type_: str, label: str, attrs: Optional[Dict[str, Any]] = None, status: str = "proposed",
          visibility: str = "public", key: Optional[str] = None):
    k = key or _key(label)
    n = s.query(L.KgNode).filter_by(type=type_, key=k).one_or_none()
    if n is None:
        n = L.KgNode(type=type_, key=k, label=label[:500], attrs=attrs or {}, status=status, visibility=visibility)
        s.add(n)
        s.flush()
    elif attrs:
        n.attrs = {**(n.attrs or {}), **attrs}
    return n


def _edge(s, L, type_: str, src, dst, evidence: Optional[str] = None, status: str = "proposed"):
    e = s.query(L.KgEdge).filter_by(type=type_, src_id=src.id, dst_id=dst.id).one_or_none()
    if e is None:
        e = L.KgEdge(type=type_, src_id=src.id, dst_id=dst.id, evidence=(evidence or None), status=status)
        s.add(e)
    return e


def _main_posts(c) -> List[Dict[str, Any]]:
    """One post per project (the longest on the long-form platforms), and every standalone post."""
    pc = _pc(c)
    plats = set(pc.get("extract_platforms") or ["substack", "medium", "linkedin_newsletter", "linkedin"])
    best: Dict[str, Dict[str, Any]] = {}
    solo = []
    for p in _posts(c):
        if p["platform"] not in plats:
            continue
        t = _text(p["path"])
        if len(t) < int(pc.get("min_chars", 400)):
            continue
        p = {**p, "chars": len(t), "sha": hashlib.sha256(t.encode()).hexdigest()[:16]}
        if not p["topic"] or p["topic"] == "general-posts":
            solo.append(p)
        elif p["topic"] not in best or p["chars"] > best[p["topic"]]["chars"]:
            best[p["topic"]] = p
    return list(best.values()) + solo


def _seed(c) -> None:
    """Topics and posts from the ledger: confirmed as they are, with the posts linked to their topic."""
    A = _app()
    L = A.ledger
    with A.db() as s:
        for p in _posts(c):
            post = _node(s, L, "post", p["title"] or p["path"], {"item": p["id"], "platform": p["platform"], "path": p["path"],
                                                              "url": p["url"], "date": p["date"]}, status="confirmed", key=p["id"])
            if p["topic"] and p["topic"] != "general-posts":
                topic = _node(s, L, "topic", p["topic_title"] or p["topic"], {"slug": p["topic"]}, status="confirmed", key=p["topic"])
                _edge(s, L, "covers", post, topic, status="confirmed")
        s.commit()


def analyse(actor: str = "studio", force: bool = False) -> Dict[str, Any]:
    if not _LOCK.acquire(blocking=False):
        raise HTTPException(409, "the posts are already being read")
    A = _app()
    c = A.cfg()
    pc = _pc(c)
    from agent.runtime import chat_json
    L = A.ledger
    _STATE.update(running=True, started=A.now().isoformat(), ended=None, done=0, total=0, current=None, error=None, result=None)
    kept = Counter()
    dropped = Counter()
    try:
        _seed(c)
        posts = _main_posts(c)
        with A.db() as s:
            done_sha = {n.key: (n.attrs or {}).get("analysed_sha") for n in s.query(L.KgNode).filter_by(type="post").all()}
        todo = [p for p in posts if force or done_sha.get(p["id"]) != p["sha"]][: int(pc.get("max_posts_per_run", 40))]
        _STATE["total"] = len(todo)
        tones = ", ".join(pc.get("tones") or ["analytical", "reflective", "wry", "firm", "grateful", "critical", "hopeful", "instructive"])
        for p in todo:
            _STATE["current"] = p["title"]
            text = _text(p["path"])
            try:
                out = chat_json(pc.get("job", "profile_extract"), EXTRACT.format(tones=tones),
                                f"Title: {p['title']}\nPlatform: {p['platform']}\n\n{text[: int(pc.get('extract_chars', 14000))]}",
                                c, max_tokens=int(pc.get("extract_tokens", 3000)))
            except RuntimeError as exc:
                dropped["model failed"] += 1
                _STATE["error"] = str(exc)[:200]
                _STATE["done"] += 1
                continue
            with A.db() as s:
                post = s.query(L.KgNode).filter_by(type="post", key=p["id"]).one()
                allowed = set(pc.get("tones") or []) or None
                tone = [t for t in (out.get("tone") or []) if isinstance(t, str) and (allowed is None or t in allowed)][:3]
                for x in out.get("stories") or []:
                    # a story is the writer's own: its quote must be in the first person and appear in the post
                    if isinstance(x, dict) and x.get("title") and quote_in(x.get("quote", ""), text) and _FIRST_Q.search(x["quote"]):
                        n = _node(s, L, "story", x["title"], {"summary": x.get("summary"), "post": p["id"]}, visibility="private",
                                  key=f"{_key(x['title'])[:200]}|{p['id'][:8]}")
                        _edge(s, L, "tells", post, n, x["quote"])
                        kept["story"] += 1
                    else:
                        dropped["story"] += 1
                for th in (out.get("themes") or [])[:5]:
                    if isinstance(th, str) and 2 < len(th) < 60:
                        _edge(s, L, "has_theme", post, _node(s, L, "theme", th.strip().lower(), key=_theme_key(th)))
                        kept["theme"] += 1
                for x in (out.get("entities") or [])[:5]:
                    name = isinstance(x, dict) and (x.get("name") or "").strip()
                    if name and _norm(name) in _norm(text) and quote_in(x.get("quote", ""), text):
                        _edge(s, L, "mentions", post, _node(s, L, "entity", name, {"kind": x.get("kind")}), x["quote"])
                        kept["entity"] += 1
                    else:
                        dropped["entity"] += 1
                for x in (out.get("claims") or [])[:5]:
                    if isinstance(x, dict) and x.get("claim") and quote_in(x.get("quote", ""), text):
                        cl = _node(s, L, "claim", x["claim"], {"post": p["id"]}, key=hashlib.sha256(_key(x["claim"]).encode()).hexdigest()[:40])
                        _edge(s, L, "makes", post, cl, x["quote"])
                        src = (x.get("source") or "").strip()
                        if src and src.lower() not in ("null", "none"):
                            _edge(s, L, "rests_on", cl, _node(s, L, "source", src))
                        kept["claim"] += 1
                    else:
                        dropped["claim"] += 1
                post.attrs = {**(post.attrs or {}), "analysed_sha": p["sha"], "analysed_at": A.now().isoformat(), "tone": tone,
                              "model": out.get("_model")}
                s.commit()
            _STATE["done"] += 1
        with A.db() as s:
            s.add(L.AuditEvent(actor=actor, action="profile_analysed", entity_type="profile", entity_id="graph",
                               after={"posts": len(todo), "kept": dict(kept), "dropped": dict(dropped)}))
            s.commit()
        merged = normalise_themes(actor)["merged"]  # same theme spelt two ways in two posts
        _STATE["result"] = {"posts": len(todo), "kept": dict(kept), "dropped": dict(dropped), "themes_merged": merged}
        style_profile(c)
        return _STATE["result"]
    except Exception as exc:
        _STATE["error"] = str(exc)[:300]
        raise
    finally:
        _STATE.update(running=False, ended=A.now().isoformat(), current=None)
        _LOCK.release()


# ---------- what drafting uses ----------

def voice_context(platform: Optional[str] = None, c=None) -> str:
    """The writer's measured style on this platform and their confirmed, public stories and themes, as prompt text."""
    c = c or _app().cfg()
    sp = _style_cached(c)
    lines = []
    if sp:
        b = (sp["by_platform"].get(platform or "") if platform else None) or sp["overall"]
        def mid(k):
            x = b.get(k) or {}
            return x.get("median")
        lines.append("The writer's own measured style" + (f" on {platform}" if platform and platform in sp["by_platform"] else "") + ": "
                     f"about {mid('sentence_mean')} words per sentence with a spread of {mid('sentence_spread')}, "
                     f"{round((mid('short_share') or 0) * 100)}% short sentences, {mid('paragraph_mean')} words per paragraph, "
                     f"{mid('first_person')} uses of I/me/my and {mid('questions')} questions per 1,000 words, "
                     f"colons {mid('colons')} and em dashes {mid('em_dashes')} per 1,000 words. Write close to these numbers.")
        if sp.get("connectors"):
            lines.append("Connecting words they use: " + ", ".join(x["word"] for x in sp["connectors"][:10]) + ".")
    A = _app()
    L = A.ledger
    with A.db() as s:
        stories = s.query(L.KgNode).filter_by(type="story", status="confirmed", visibility="public").all()
        themes = (s.query(L.KgNode).filter_by(type="theme", status="confirmed").all())
    if stories:
        lines.append("Stories the writer has told in public and allows reusing (mention one only where it fits; never invent others):\n"
                     + "\n".join(f"- {n.label}: {(n.attrs or {}).get('summary') or ''}" for n in stories[: int(_pc(c).get('stories_in_prompt', 12))]))
    if themes:
        lines.append("Themes the writer returns to: " + ", ".join(n.label for n in themes[:20]) + ".")
    return "\n\n".join(lines)


# ---------- endpoints ----------

@router.get("/api/profile")
def profile():
    A = _app()
    L = A.ledger
    with A.db() as s:
        counts = Counter((n.type, n.status) for n in s.query(L.KgNode).all())
        posts = s.query(L.KgNode).filter_by(type="post").all()
        tone = Counter(t for n in posts for t in ((n.attrs or {}).get("tone") or []))
        analysed = sum(1 for n in posts if (n.attrs or {}).get("analysed_at"))
        edges = s.query(L.KgEdge).filter(L.KgEdge.status != "rejected").all()
        deg = Counter(e.dst_id for e in edges if e.type in ("has_theme", "mentions"))
        nodes = {n.id: n for n in s.query(L.KgNode).filter(L.KgNode.type.in_(["theme", "entity"]), L.KgNode.status != "rejected").all()}
        top = defaultdict(list)
        for nid, k in deg.most_common():
            n = nodes.get(nid)
            if n and len(top[n.type]) < 15:
                top[n.type].append({"id": str(n.id), "label": n.label, "posts": k, "status": n.status, "kind": (n.attrs or {}).get("kind")})
        stories = [{"id": str(n.id), "label": n.label, "summary": (n.attrs or {}).get("summary"), "visibility": n.visibility}
                   for n in s.query(L.KgNode).filter_by(type="story", status="confirmed").all()]
    return {"style": _style_cached(), "tone": [{"tone": t, "posts": k} for t, k in tone.most_common()], "analysed": analysed,
            "counts": [{"type": t, "status": st_, "n": k} for (t, st_), k in sorted(counts.items())],
            "themes": top["theme"], "entities": top["entity"], "stories": stories, "state": _STATE}


@router.post("/api/profile/style")
def profile_style():
    return style_profile()


@router.post("/api/profile/analyse")
def profile_analyse(force: bool = False):
    if _STATE["running"]:
        return {"started": False, "state": _STATE}

    def go():
        try:
            analyse(force=force)
        except Exception as exc:  # recorded in _STATE
            print("profile:", exc, flush=True)
    threading.Thread(target=go, name="profile", daemon=True).start()
    return {"started": True}


@router.get("/api/profile/status")
def profile_status():
    return _STATE


@router.get("/api/profile/review")
def review(type: str = "story", status: str = "proposed", limit: int = 100):
    A = _app()
    L = A.ledger
    with A.db() as s:
        q = s.query(L.KgNode).filter_by(type=type)
        if status != "all":
            q = q.filter_by(status=status)
        nodes = q.order_by(L.KgNode.created_at.desc()).limit(limit).all()
        out = []
        for n in nodes:
            ins = s.query(L.KgEdge).filter_by(dst_id=n.id).all()
            seen_in = []
            for e in ins:
                src = s.get(L.KgNode, e.src_id)
                if src and src.type == "post":
                    a = src.attrs or {}
                    seen_in.append({"post": src.label, "platform": a.get("platform"), "url": a.get("url"), "path": a.get("path"),
                                    "date": a.get("date"), "quote": e.evidence, "edge": str(e.id)})
                elif src and src.type == "claim":
                    seen_in.append({"post": f"Claim: {src.label}", "quote": None, "edge": str(e.id)})
            rests = []
            if n.type == "claim":
                for e in s.query(L.KgEdge).filter_by(src_id=n.id, type="rests_on").all():
                    d = s.get(L.KgNode, e.dst_id)
                    if d:
                        rests.append(d.label)
            out.append({"id": str(n.id), "type": n.type, "label": n.label, "attrs": n.attrs, "status": n.status,
                        "visibility": n.visibility, "decided_at": A.iso(n.decided_at), "seen_in": seen_in, "sources": rests})
    return out


class Decide(BaseModel):
    status: Optional[str] = None       # confirmed, rejected, retired, proposed
    visibility: Optional[str] = None   # private, public
    label: Optional[str] = None
    by: str = "you"


@router.post("/api/profile/nodes/{nid}")
def decide(nid: str, b: Decide):
    import uuid as _uuid
    A = _app()
    L = A.ledger
    if b.status and b.status not in L.KG_STATUSES:
        raise HTTPException(400, "unknown status")
    if b.visibility and b.visibility not in L.KG_VISIBILITY:
        raise HTTPException(400, "unknown visibility")
    with A.db() as s:
        n = s.get(L.KgNode, _uuid.UUID(nid))
        if not n:
            raise HTTPException(404, "not found")
        before = {"status": n.status, "visibility": n.visibility, "label": n.label}
        if b.status:
            n.status = b.status
            for e in s.query(L.KgEdge).filter((L.KgEdge.dst_id == n.id) | (L.KgEdge.src_id == n.id)).all():
                e.status = b.status  # the links follow the decision on the thing they point to
        if b.visibility:
            n.visibility = b.visibility
        if b.label and b.label.strip():
            n.label = b.label.strip()[:500]
        n.decided_at, n.decided_by = A.now(), b.by
        s.add(L.AuditEvent(actor=b.by, action="profile_decided", entity_type=f"kg_{n.type}", entity_id=str(n.id), before=before,
                           after={"status": n.status, "visibility": n.visibility, "label": n.label}))
        s.commit()
        return {"id": nid, "status": n.status, "visibility": n.visibility, "label": n.label}


# ---------- themes: one theme per idea ----------

def merge_into(s, L, keep, others, by: str = "studio", reason: str = "merged") -> int:
    """Move every link of `others` to `keep` and retire them, so a post is counted once under the theme kept."""
    moved = 0
    for o in others:
        if o.id == keep.id:
            continue
        for e in s.query(L.KgEdge).filter((L.KgEdge.dst_id == o.id) | (L.KgEdge.src_id == o.id)).all():
            src = keep.id if e.src_id == o.id else e.src_id
            dst = keep.id if e.dst_id == o.id else e.dst_id
            if s.query(L.KgEdge).filter_by(type=e.type, src_id=src, dst_id=dst).first():
                s.delete(e)  # the post already links to the theme kept
            else:
                e.src_id, e.dst_id = src, dst
                moved += 1
        before = {"status": o.status, "label": o.label}
        o.status, o.attrs = "retired", {**(o.attrs or {}), "merged_into": str(keep.id)}
        o.key = f"{o.key}|merged|{str(o.id)[:8]}"[:300]  # free the key, so a later run links to the theme kept
        s.add(L.AuditEvent(actor=by, action="profile_merged", entity_type=f"kg_{o.type}", entity_id=str(o.id), before=before,
                           after={"merged_into": str(keep.id), "label": keep.label, "reason": reason}))
    s.flush()
    return moved


def _theme_posts(s, L, n) -> int:
    return s.query(L.KgEdge).filter_by(dst_id=n.id, type="has_theme").count()


def normalise_themes(by: str = "studio") -> Dict[str, int]:
    """Merge themes whose names are the same once hyphens, spaces and a plural ending are set aside. The theme kept is
    the one already confirmed, else the one in most posts."""
    A = _app()
    L = A.ledger
    groups: Dict[str, list] = defaultdict(list)
    with A.db() as s:
        for n in s.query(L.KgNode).filter(L.KgNode.type == "theme", L.KgNode.status.in_(["proposed", "confirmed"])).all():
            groups[_theme_key(n.label)].append(n)
        merged = 0
        for k, ns in groups.items():
            if len(ns) > 1:
                ns.sort(key=lambda n: (n.status != "confirmed", -_theme_posts(s, L, n), len(n.label)))
                merge_into(s, L, ns[0], ns[1:], by, "same name")
                merged += len(ns) - 1
        # the kept theme takes the folded key, so the next run finds it under either spelling
        for k, ns in groups.items():
            if ns[0].key != k and not s.query(L.KgNode).filter_by(type="theme", key=k).first():
                ns[0].key = k
        s.commit()
    return {"merged": merged}


def _embed(texts: List[str], c) -> List[List[float]]:
    """Embeddings from models.yaml (embeddings, then embeddings_backup), skipping a server that cannot be reached."""
    from agent.runtime import _routing, reachable
    from embedding_providers.openai_compatible import OpenAICompatibleEmbeddingProvider
    routing = _routing(c)
    last: Any = None
    for spec in [routing.get("embeddings"), routing.get("embeddings_backup")]:
        if not spec:
            continue
        prov = (c["llm"].get("providers") or {}).get(spec.get("provider", "ollama"), {})
        base = prov.get("base_url") or ""
        if not base or not reachable(base, c):
            last = ConnectionError(f"{base or spec.get('provider')} is not reachable")
            continue
        try:
            e = OpenAICompatibleEmbeddingProvider(base_url=base, api_key=prov.get("api_key") or None,
                                                  default_model=spec.get("model", "nomic-embed-text"),
                                                  timeout=float(_pc(c).get("embed_timeout", 30)))
            return e.embed(texts)
        except Exception as exc:
            last = exc
    raise ConnectionError(str(last or "no embedding model configured"))


def similar_themes(c=None) -> List[Dict[str, Any]]:
    """Groups of themes close in meaning (cosine of their embeddings), for the owner to merge or leave apart."""
    import math
    A = _app()
    L = A.ledger
    c = c or A.cfg()
    pc = _pc(c)
    with A.db() as s:
        ns = s.query(L.KgNode).filter(L.KgNode.type == "theme", L.KgNode.status.in_(["proposed", "confirmed"])).all()
        rows = [{"id": str(n.id), "label": n.label, "status": n.status, "posts": _theme_posts(s, L, n),
                 "apart": set((n.attrs or {}).get("kept_apart") or [])} for n in ns]
    if len(rows) < 2:
        return []
    vecs = _embed([r["label"] for r in rows], c)
    unit = []
    for v in vecs:
        m = math.sqrt(sum(x * x for x in v)) or 1.0
        unit.append([x / m for x in v])
    cut = float(pc.get("theme_similarity", 0.8))
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if rows[j]["id"] in rows[i]["apart"] or rows[i]["id"] in rows[j]["apart"]:
                continue
            if sum(a * b for a, b in zip(unit[i], unit[j])) >= cut:
                parent[find(i)] = find(j)
    groups: Dict[int, list] = defaultdict(list)
    for i, r in enumerate(rows):
        groups[find(i)].append(r)
    out = []
    for g in groups.values():
        if len(g) > 1:
            g.sort(key=lambda r: (r["status"] != "confirmed", -r["posts"], len(r["label"])))
            out.append({"themes": [{k: v for k, v in r.items() if k != "apart"} for r in g][: int(pc.get("theme_group_max", 8))]})
    out.sort(key=lambda g: -sum(r["posts"] for r in g["themes"]))
    return out


class Merge(BaseModel):
    keep: str
    merge: List[str] = []
    apart: List[str] = []   # shown together, but different ideas: not suggested together again
    by: str = "owner"


@router.get("/api/profile/themes/similar")
def themes_similar():
    try:
        normalise_themes()
        return {"groups": similar_themes()}
    except HTTPException:
        raise
    except Exception as exc:  # the embedding server is down or the model is missing
        raise HTTPException(503, f"The embedding model did not answer ({str(exc)[:160]}). Is the model server on?")


@router.post("/api/profile/themes/merge")
def themes_merge(b: Merge):
    import uuid as _uuid
    A = _app()
    L = A.ledger
    with A.db() as s:
        keep = s.get(L.KgNode, _uuid.UUID(b.keep))
        if not keep or keep.type != "theme":
            raise HTTPException(404, "theme not found")
        others = [n for n in (s.get(L.KgNode, _uuid.UUID(i)) for i in b.merge) if n and n.type == "theme" and n.id != keep.id]
        moved = merge_into(s, L, keep, others, b.by, "owner merged")
        for i in b.apart:
            n = s.get(L.KgNode, _uuid.UUID(i))
            if n and n.type == "theme":
                for m in [keep, n]:
                    other = n if m is keep else keep
                    m.attrs = {**(m.attrs or {}), "kept_apart": sorted(set((m.attrs or {}).get("kept_apart") or []) | {str(other.id)})}
        s.commit()
        return {"kept": keep.label, "merged": len(others), "links_moved": moved}


@router.get("/api/profile/lookup")
def lookup(q: str):
    """Stories, themes, people and organisations, and claims matching the words, with the posts they appear in."""
    A = _app()
    L = A.ledger
    k = _norm(q)
    if len(k) < 2:
        return []
    with A.db() as s:
        nodes = [n for n in s.query(L.KgNode).filter(L.KgNode.type.in_(["story", "theme", "entity", "claim", "source"]),
                                                       L.KgNode.status != "rejected").all() if k in _norm(n.label)][:30]
        out = []
        for n in nodes:
            posts = []
            for e in s.query(L.KgEdge).filter_by(dst_id=n.id).all():
                src = s.get(L.KgNode, e.src_id)
                if src and src.type == "post":
                    posts.append({"title": src.label, "platform": (src.attrs or {}).get("platform"), "url": (src.attrs or {}).get("url"),
                                  "quote": e.evidence})
            out.append({"id": str(n.id), "type": n.type, "label": n.label, "status": n.status, "visibility": n.visibility, "posts": posts})
    return out


class Check(BaseModel):
    text: str
    platform: Optional[str] = None


@router.post("/api/profile/check")
def check(b: Check):
    """A draft's style numbers against the writer's own band (the middle half of their posts) on that platform."""
    sp = _style_cached() or style_profile()
    base = sp["by_platform"].get(b.platform or "") or sp["overall"]
    m = measure(_prose(b.text))
    rows = []
    for k, label, unit in METRICS:
        band = base.get(k) or {}
        v = m.get(k)
        state = "no band"  # too few posts on this platform to say what is typical
        if band.get("low") is not None and v is not None:
            state = "below" if v < band["low"] else "above" if v > band["high"] else "inside"
        rows.append({"key": k, "label": label, "unit": unit, "draft": v, **band, "state": state})
    return {"platform": b.platform if b.platform in sp["by_platform"] else None, "words": m["words"], "rows": rows,
            "watch_words": m["watch_words"], "outside": sum(1 for r in rows if r["state"] in ("below", "above"))}
