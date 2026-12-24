"""The writer graph: what is known about the writer, as facts with a source and a date that they can read and correct.

It sits beside the Writer profile that was already there. The measured style and the reviewed stories, themes and people stay in
`studio_api/profile.py`; this adds rules, words, works, people, audiences, private topics and the lessons of past edits.

Several named graphs are kept apart (the writer, a project, a subject). Each has one owner, who alone writes to it, and a list of
readers. Reading across graphs returns only what the reader may see, and a fact marked private never leaves its owner.
"""
from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import pathlib
import re
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml
from db.writer import WriterFact, WriterGraph

OWNER = "writer"
MAIN = "writer"

# predicate -> (label in the app, term used in the export)
PREDICATES = {
    "voice_rule": ("Voice rules", "fc:voiceRule"),
    "avoid": ("Words to avoid", "fc:avoids"),
    "connector": ("Connecting words", "fc:usesConnector"),
    "theme": ("Themes", "foaf:topic_interest"),
    "audience": ("Audiences", "schema:audience"),
    "work": ("Works", "foaf:made"),
    "person": ("People and how to address them", "foaf:knows"),
    "platform": ("Platforms", "foaf:account"),
    "private_topic": ("Private, never use", "fc:neverMentions"),
    "lesson": ("Lessons from your edits", "fc:learnedFromEdit"),
}
STRENGTHS = ("must", "prefer", "info")
STATUSES = ("proposed", "confirmed", "rejected", "replaced")
_CATEGORY = re.compile(r"^[A-Za-z][A-Za-z ,'-]{2,59}$")


class NotYours(PermissionError):
    pass


def _today() -> str:
    return dt.date.today().isoformat()


def fact_key(predicate: str, value: str, platforms: Iterable[str]) -> str:
    v = re.sub(r"\s+", " ", value).strip().lower()
    return hashlib.sha256("|".join([predicate, v, ",".join(sorted(platforms))]).encode()).hexdigest()


# ---------- graphs and scopes ----------

def graph(s, name: str = MAIN, title: str = "The writer", kind: str = "writer", owner: str = OWNER, readers: Optional[List[str]] = None) -> WriterGraph:
    g = s.query(WriterGraph).filter_by(name=name).first()
    if g is None:
        g = WriterGraph(name=name, title=title, kind=kind, owner=owner, readers=["*"] if readers is None else readers)
        s.add(g)
        s.flush()
    return g


def may_read(g: WriterGraph, reader: str) -> bool:
    return reader == g.owner or "*" in (g.readers or []) or reader in (g.readers or [])


def read(s, reader: str, names: Optional[List[str]] = None, status: str = "confirmed") -> List[Tuple[WriterGraph, WriterFact]]:
    """Facts of every graph this reader may see (or only of `names`). Private facts go to the owner alone."""
    q = s.query(WriterGraph)
    graphs = [g for g in (q.filter(WriterGraph.name.in_(names)) if names is not None else q).order_by(WriterGraph.name).all() if may_read(g, reader)]
    out = []
    for g in graphs:
        for f in s.query(WriterFact).filter_by(graph_id=g.id, status=status).order_by(WriterFact.created_at, WriterFact.id).all():
            if not f.private or reader == g.owner:
                out.append((g, f))
    return out


def add(s, g: WriterGraph, by: str, predicate: str, value: str, source: str, *, status: str = "proposed", added_by: Optional[str] = None,
        source_date: Optional[str] = None, platforms: Iterable[str] = (), strength: str = "info", note: Optional[str] = None,
        url: Optional[str] = None, private: bool = False, replaces: Optional[uuid.UUID] = None) -> Tuple[Optional[WriterFact], bool]:
    """Add a fact, or return the stored one unchanged, so a decision once made is not undone by reading the sources again."""
    if by != g.owner:
        raise NotYours(f"only {g.owner} may write to {g.name}")
    value = re.sub(r"\s+", " ", value or "").strip()
    if predicate not in PREDICATES or strength not in STRENGTHS or status not in STATUSES:
        raise ValueError("unknown kind of fact")
    if not value or not (source or "").strip():
        raise ValueError("a fact needs a text and a source")
    if predicate == "private_topic" and (note or not _CATEGORY.match(value)):
        raise ValueError("write only the name of the topic, in a few words without numbers. Details do not belong here.")
    platforms = sorted(set(platforms))
    key = fact_key(predicate, value, platforms)
    old = s.query(WriterFact).filter_by(graph_id=g.id, key=key).first()
    if old:
        return old, False
    f = WriterFact(graph_id=g.id, key=key, predicate=predicate, value=value, note=note, url=url, platforms=platforms, strength=strength,
                   private=private, status=status, source=source, source_date=source_date or _today(), added_by=added_by or by, replaces=replaces,
                   decided_by=by if status == "confirmed" else None, decided_at=dt.datetime.now(dt.timezone.utc) if status == "confirmed" else None)
    s.add(f)
    s.flush()
    return f, True


def decide(s, f: WriterFact, by: str, *, status: Optional[str] = None, value: Optional[str] = None, note: Optional[str] = None,
           strength: Optional[str] = None, private: Optional[bool] = None) -> WriterFact:
    """Confirm, reject or correct. A corrected text is a new fact that replaces the old one, so the history stays."""
    g = s.get(WriterGraph, f.graph_id)
    if by != g.owner:
        raise NotYours(f"only {g.owner} may change {g.name}")
    if value is not None and fact_key(f.predicate, value, f.platforms or []) != f.key:
        new, _ = add(s, g, by, f.predicate, value, f"corrected by you (was from {f.source})", status="confirmed", platforms=f.platforms or [],
                     strength=strength or f.strength, note=note if note is not None else f.note, url=f.url,
                     private=f.private if private is None else private, replaces=f.id)
        new.status, f.status = "confirmed", "replaced"
        s.flush()
        return new
    if status:
        if status not in ("proposed", "confirmed", "rejected"):
            raise ValueError("unknown status")
        f.status, f.decided_by, f.decided_at = status, by, dt.datetime.now(dt.timezone.utc)
    if strength:
        if strength not in STRENGTHS:
            raise ValueError("unknown strength")
        f.strength = strength
    if note is not None:
        if f.predicate == "private_topic" and note:
            raise ValueError("no details on a private topic")
        f.note = note or None
    if private is not None:
        f.private = private
    s.flush()
    return f


# ---------- reading the sources (no model) ----------

_MD = re.compile(r"\*\*|__|`")


def _bullets(text: str) -> List[str]:
    """List items, with lines that continue them joined."""
    out: List[str] = []
    for line in text.splitlines():
        m = re.match(r"^\s*(?:[-*]|\d+\.)\s+(.*)", line)
        if m:
            out.append(m.group(1).strip())
        elif out and line.strip() and line.startswith((" ", "\t")):
            out[-1] += " " + line.strip()
        elif line.strip() and out and not line.startswith("#"):
            out.append("")  # a paragraph ends the list
    return [_MD.sub("", b) for b in out if b]


def _section(text: str, heading: str) -> str:
    """The text under one Markdown heading, up to the next heading of the same or a higher level."""
    lines, out, level = text.splitlines(), [], 0
    for ln in lines:
        m = re.match(r"^(#+)\s+(.*)", ln)
        if m:
            if level and len(m.group(1)) <= level:
                break
            if not level and m.group(2).strip().lower() == heading.strip().lower():
                level = len(m.group(1))
                continue
        if level:
            out.append(ln)
    return "\n".join(out)


def _date_of(f: pathlib.Path) -> str:
    return dt.date.fromtimestamp(f.stat().st_mtime).isoformat()


def _from_rules(folder: pathlib.Path) -> List[Dict[str, Any]]:
    import rulefiles
    out = []
    for r in rulefiles.list_rules(folder):
        if not ({"derive", "review"} & set(r["used_by"])) or r["name"] == "images.md":
            continue
        ap = [] if "all" in r["applies_to"] else list(r["applies_to"])
        body = re.split(r"^Images\s*$", rulefiles.parse(r["text"])["body"], flags=re.M)[0]
        for b in _bullets(body):
            out.append(dict(predicate="voice_rule", value=b, source=f"rule file {r['name']}", source_date=r["updated"][:10], platforms=ap,
                            strength="must" if r["name"] == "dos-and-donts.md" or ap else "prefer", status="confirmed"))
    return out


def _from_lint(f: pathlib.Path) -> List[Dict[str, Any]]:
    d = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    when = _date_of(f)
    return ([dict(predicate="avoid", value=str(p), source=f"check list {f.name}", source_date=when, strength="must", status="confirmed") for p in d.get("banned_phrases") or []]
            + [dict(predicate="avoid", value=str(p), source=f"check list {f.name}", source_date=when, strength="prefer", status="confirmed") for p in d.get("warn_phrases") or []])


_DATED = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})\b")
_LESSON = re.compile(r"\bLessons?:\s*(.+)$")


def _from_edit_log(f: pathlib.Path) -> List[Dict[str, Any]]:
    """'Lesson:' lines of a log of the writer's edits. Proposed, not confirmed: somebody else worded them."""
    out, when = [], None
    for ln in f.read_text(encoding="utf-8").splitlines():
        m = _DATED.match(ln)
        if m:
            when = m.group(1)
        m = _LESSON.search(ln)
        if m and when and len(m.group(1)) > 15:
            out.append(dict(predicate="lesson", value=_MD.sub("", m.group(1)).strip()[:600], source=f"edit log {f.name}", source_date=when,
                            strength="prefer", status="proposed"))
    return out


def _from_list(f: pathlib.Path, heading: str, predicate: str, status: str) -> List[Dict[str, Any]]:
    return [dict(predicate=predicate, value=b[:600], source=f"{f.name}, {heading}", source_date=_date_of(f), status=status)
            for b in _bullets(_section(f.read_text(encoding="utf-8"), heading))]


def collect(root: pathlib.Path, rules_dir: pathlib.Path, lint_file: Optional[pathlib.Path], extra: List[Dict[str, Any]],
            posts: List[Dict[str, Any]], connectors: List[str]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Facts from the writer's own files and published posts, and what could not be read."""
    out, missing = _from_rules(rules_dir), []
    if lint_file and lint_file.exists():
        out += _from_lint(lint_file)
    for x in extra:
        f = (root / str(x.get("file"))).resolve()
        if root.resolve() not in f.parents or not f.is_file():
            missing.append(f"{x.get('file')}: not found in the content folder")
            continue
        kind = x.get("as")
        got = _from_edit_log(f) if kind == "lesson" else _from_list(f, str(x.get("heading") or ""), kind, x.get("status") or "confirmed")
        if not got:
            missing.append(f"{x.get('file')}: nothing found" + (f" under {x['heading']}" if x.get("heading") else ""))
        out += got
    for p in posts:
        if p.get("title") and p.get("url"):
            out.append(dict(predicate="work", value=p["title"], url=str(p["url"]).split()[0], source=f"published on {p['platform']}", source_date=p.get("date"),
                            status="confirmed", platforms=[p["platform"]]))
    out += [dict(predicate="connector", value=c, source="measured in your posts", status="confirmed", strength="info") for c in connectors]
    return out, missing


def private_words_in(text: str, words: Dict[str, List[str]]) -> List[Tuple[str, str]]:
    """(category, word) for every word of a private category that stands in the text."""
    return [(cat, w) for cat, ws in (words or {}).items() for w in ws if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.I)]


def build(s, facts: List[Dict[str, Any]], private_words: Dict[str, List[str]], by: str = OWNER) -> Dict[str, int]:
    """Put collected facts into the writer's graph. Decisions already made stay. A fact whose file no longer says it is set aside."""
    g = graph(s)
    n = {"new": 0, "known": 0, "held_back": 0, "gone": 0}
    seen, sources = set(), {f["source"] for f in facts}
    for f in facts:
        f = dict(f)
        if f["predicate"] == "lesson" and private_words_in(f["value"], private_words):
            n["held_back"] += 1
            continue
        row, new = add(s, g, by, added_by="reader", **f)
        if not new and row.status == "replaced" and row.decided_by == "reader":  # back in its file
            row.status = f["status"]
        seen.add(row.key)
        n["new" if new else "known"] += 1
    for row in s.query(WriterFact).filter_by(graph_id=g.id, added_by="reader").all():
        if row.key not in seen and row.source in sources and row.status in ("proposed", "confirmed"):
            row.status, row.decided_by, row.decided_at = "replaced", "reader", dt.datetime.now(dt.timezone.utc)
            n["gone"] += 1
    return n


# ---------- what an agent gets ----------

_WORD = re.compile(r"[A-Za-z][A-Za-z'-]{3,}")


def _words(t: str) -> set:
    return {w.lower() for w in _WORD.findall(t)}


def context(s, reader: str, platform: Optional[str], text: str, *, limit: int = 6000, lessons: int = 6, projects: Iterable[str] = ()) -> Dict[str, Any]:
    """The few facts one agent needs for one text: rules for the platform, people named in the text, lessons that fit it, private topics.

    Returns {text, facts}: the prompt text and the ids of the facts in it, so that a step can say what it was told."""
    graphs = [g.name for g in s.query(WriterGraph).all() if g.kind != "project" or g.name in set(projects)]
    rows = [f for _, f in read(s, reader, graphs) if not f.platforms or platform in f.platforms or f.predicate == "work"]
    words, used, parts = _words(text), [], []

    def block(title: str, chosen: List[WriterFact], share: float, show=lambda f: f"- {f.value}" + (f" ({f.note})" if f.note else "")):
        size, lines = 0, []
        for f in chosen:
            ln = show(f)
            if size + len(ln) > limit * share:
                break
            lines.append(ln)
            used.append(str(f.id))
            size += len(ln) + 1
        if lines:
            parts.append(title + "\n" + "\n".join(lines))

    def of(p):
        return [f for f in rows if f.predicate == p]
    block("Never write about these, not even as a hint:", of("private_topic"), .1)
    rules = sorted(of("voice_rule"), key=lambda f: (STRENGTHS.index(f.strength), not f.platforms))
    block("The writer's rules:", rules, .5)
    avoid = [f for f in of("avoid") if f.strength == "must"]
    if avoid:
        parts.append("Words and phrases never to use: " + ", ".join(f.value for f in avoid)[: int(limit * .2)])
        used += [str(f.id) for f in avoid]
    named = [f for f in of("person") if any(len(w) > 2 and re.search(rf"\b{re.escape(w)}\b", text) for w in f.value.split()[-1:])]
    block("People in this text, and how the writer addresses them:", named, .1)
    ranked = sorted(((len(_words(f.value) & words), f) for f in of("lesson")), key=lambda x: -x[0])
    block("Lessons from the writer's own edits of earlier drafts:", [f for n, f in ranked if n > 0][:lessons], .2)
    block("Themes the writer returns to:", of("theme"), .05)
    block("Who reads this:", of("audience"), .05)
    return {"text": "\n\n".join(parts), "facts": used}


def private_topics(s, reader: str) -> List[str]:
    return [f.value for _, f in read(s, reader) if f.predicate == "private_topic"]


# ---------- learning from an edit ----------

def _sentences(t: str) -> List[str]:
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", t) if x.strip()]


def changes(before: str, after: str, most: int = 12) -> List[Dict[str, str]]:
    """The sentences that differ between a draft and the writer's version of it."""
    a, b = _sentences(before), _sentences(after)
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != "equal":
            out.append({"before": " ".join(a[i1:i2]), "after": " ".join(b[j1:j2])})
    return out[:most]


# ---------- export ----------

def export(s, reader: str) -> Dict[str, Any]:
    """Every graph the reader may see as JSON-LD, one named graph each, with the source of each fact in PROV-O."""
    ctx = {"foaf": "http://xmlns.com/foaf/0.1/", "schema": "https://schema.org/", "skos": "http://www.w3.org/2004/02/skos/core#",
           "prov": "http://www.w3.org/ns/prov#", "dcterms": "http://purl.org/dc/terms/", "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
           "fc": "https://farocast.local/ns#"}
    types = {"theme": "skos:Concept", "avoid": "skos:Concept", "connector": "skos:Concept", "work": "schema:CreativeWork", "person": "foaf:Person",
             "audience": "schema:Audience", "platform": "foaf:OnlineAccount", "voice_rule": "fc:VoiceRule", "lesson": "fc:EditLesson",
             "private_topic": "fc:PrivateTopic"}
    names = {"work": "schema:name", "person": "foaf:name", "audience": "schema:audienceType", "platform": "foaf:accountName"}
    by_graph: Dict[str, Tuple[WriterGraph, List[WriterFact]]] = {}
    for g in s.query(WriterGraph).all():
        if may_read(g, reader):
            by_graph[g.name] = (g, [])
    for g, f in read(s, reader):
        by_graph[g.name][1].append(f)
    out = []
    for g, facts in by_graph.values():
        me = f"urn:farocast:{g.name}#{g.kind}"
        nodes: List[Dict[str, Any]] = [{"@id": me, "@type": "foaf:Person" if g.kind == "writer" else "skos:ConceptScheme", "dcterms:title": g.title}]
        for f in facts:
            fid = f"urn:uuid:{f.id}"
            nodes[0].setdefault(PREDICATES[f.predicate][1], []).append({"@id": fid})
            node = {"@id": fid, "@type": [types[f.predicate], "prov:Entity"], names.get(f.predicate, "skos:prefLabel" if types[f.predicate].startswith("skos") else "rdf:value"): f.value,
                    "prov:wasDerivedFrom": f.source, "prov:wasAttributedTo": f.added_by, "dcterms:date": f.source_date, "fc:strength": f.strength}
            if f.note:
                node["skos:note"] = f.note
            if f.url:
                node["schema:url"] = {"@id": f.url}
            if f.platforms:
                node["fc:appliesTo"] = f.platforms
            nodes.append(node)
        out.append({"@id": f"urn:farocast:graph:{g.name}", "@graph": nodes})
    return {"@context": ctx, "@graph": out}
