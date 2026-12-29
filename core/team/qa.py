"""The QA agent's checks and repairs.

Order: rules in code, safe repairs, the rules again, then a model that reads the text against its source. Two things are fixed:
QA never passes its own wording (a repair in this file changes characters, never meaning, and is listed; anything that needs new
words goes back to the writer of the text), and a text a model could not check is never called clean.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any, Callable, Dict, List, Optional, Tuple

from content_lint import lint_text

from team.contracts import Draft, Fix, Problem, QaReport
from team.writer import private_words_in

LONG = ("substack", "medium", "linkedin_newsletter")
_URL = re.compile(r"https?://[^\s)\]>\"']+")
_NUM = re.compile(r"(?<![\w.,/-])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\w/-]|[.,]\d)")
_WORDNUM = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
_CITE = re.compile(r"\[(\d{1,3})\]")
_PLACE = re.compile(r"\[CHECK[:\]]|(?-i:\[[A-Z][A-Z ]*LINK\])|\{article link\}|\bTODO\b|\bTBD\b|\bXX+\b|lorem ipsum", re.I)


def sha(parts: List[str]) -> str:
    return hashlib.sha256("\n\n".join(parts).encode("utf-8")).hexdigest()


def numbers(text: str) -> List[str]:
    """Numbers as they count: without thousands commas or trailing zeros. Links, list numbers and citation marks do not count."""
    t = _CITE.sub(" ", _URL.sub(" ", text))
    t = re.sub(r"^\s*\d+[.)/]\s", " ", t, flags=re.M)
    out = []
    for m in _NUM.finditer(t):
        v = m.group(1).replace(",", "")
        out.append(v.rstrip("0").rstrip(".") if "." in v else v)
    return out


def invented_numbers(text: str, source: str) -> List[str]:
    """Numbers in the text that the source does not hold, as a figure or as a word up to twelve."""
    have = set(numbers(source)) | {str(_WORDNUM[w]) for w in re.findall(r"[a-z]+", source.lower()) if w in _WORDNUM}
    return [n for n in dict.fromkeys(numbers(text)) if n not in have]


def _line_with(text: str, needle: str) -> str:
    for ln in text.splitlines():
        if re.search(rf"(?<![\d.,]){re.escape(needle)}(?![\d])", ln.replace(",", "")):
            return ln.strip()[:160]
    return needle


def check(d: Draft, source: str, lint_cfg, *, source_count: int = 0, private_words: Optional[Dict[str, List[str]]] = None,
          platforms: Optional[Dict[str, Any]] = None) -> List[Problem]:
    """Everything rules can tell. `source` is the article, or the findings an article was written from."""
    out: List[Problem] = []
    general = d.platform in LONG
    thread = d.platform == "x" and len(d.parts) > 1
    for i, p in enumerate(d.parts):
        # a thread carries its link once, in the last post; a link we know is looked for below, so it is not asked for twice
        for f in lint_text(p, d.platform, lint_cfg, general=general or bool(d.link) or (thread and i < len(d.parts) - 1)):
            kind = {"length": "length", "missing-link": "link", "dead-link": "link"}.get(f.rule, "rule")
            if f.rule == "missing-link" and not d.link:   # the article is not out yet and the writer was told to write no link
                out.append(Problem(kind="link", what="no article link yet: add it once the article is published", serious=False, part=i))
                continue
            out.append(Problem(kind=kind, what=f.message, quote=f.excerpt or "", serious=f.severity == "error", part=i))
        for m in _PLACE.finditer(p):
            out.append(Problem(kind="citation", what="something is still missing here", quote=p[m.start():m.start() + 120].split("\n")[0], serious=True, part=i))
        for n in invented_numbers(p, source):
            small = n.isdigit() and int(n) <= 12  # "3 reasons" counts the writer's own points: worth a look, not a stop
            out.append(Problem(kind="number", what=f"the number {n} is not in the source", quote=_line_with(p, n), serious=not small, part=i))
        for cat, w in private_words_in(p, private_words or {}):
            out.append(Problem(kind="private", what=f"this may touch a private topic ({cat})", quote=w, serious=True, part=i))
        for u in _URL.findall(p):
            u = u.rstrip(".,;:")
            if u != d.link and u not in source:
                out.append(Problem(kind="link", what="this link is not in the source", quote=u, serious=True, part=i))
    if d.link and d.platform != "instagram" and d.link not in d.text:
        out.append(Problem(kind="link", what="the link to the article is missing", serious=True, part=len(d.parts) - 1))
    cited = {int(n) for n in _CITE.findall(re.split(r"^#+\s*(?:References|Sources)\s*$", d.text, flags=re.M)[0])}
    if source_count:
        for n in sorted(x for x in cited if x < 1 or x > source_count):
            out.append(Problem(kind="citation", what=f"source [{n}] does not exist", quote=f"[{n}]", serious=True))
        if not cited:
            out.append(Problem(kind="citation", what="the article names no source", serious=True))
        elif not re.search(r"^#+\s*(?:References|Sources)\s*$", d.text, re.M):
            out.append(Problem(kind="citation", what="the list of references is missing", serious=True))
    seen, uniq = set(), []
    for p in out:
        k = (p.kind, p.what, p.quote, p.part)
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq


# ---------- safe repairs: characters, never wording ----------

_EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\uFE0F\u200D]+")
_NO_EMOJI = ("removed emojis", lambda t: re.sub(r"[ \t]{2,}", " ", _EMOJI.sub("", t)))  # only with agents.strip_emojis
_REPAIRS: List[Tuple[str, Callable[[str], str]]] = [
    ("removed spaces at line ends and extra empty lines", lambda t: re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+$", "", t, flags=re.M)).strip()),
    ("took out invisible characters", lambda t: re.sub("[\u200b\u2060\ufeff]", "", t).replace("\u00a0", " ").replace("\u202f", " ").replace("\u2011", "-")),
    ("wrote number ranges with a hyphen", lambda t: re.sub(r"(?<=\d)\s?[\u2013\u2014]\s?(?=\d)", "-", t)),
    ("took a set of quotation marks off the whole text", lambda t: t[1:-1].strip() if len(t) > 2 and t[0] == '"' == t[-1] and '"' not in t[1:-1] else t),
]


def repair(d: Draft, strip_emojis: bool = False) -> Tuple[Draft, List[Fix]]:
    """Repairs that cannot change what is said. An em dash inside a sentence is not one of them: what replaces it is a choice of words.
    Emojis are taken out only when you ask for it (agents.strip_emojis)."""
    parts, fixes = [], []
    for i, p in enumerate(d.parts):
        for what, fn in ([_NO_EMOJI] if strip_emojis else []) + _REPAIRS:
            new = fn(p)
            if new != p:
                a, b = _first_change(p, new)
                fixes.append(Fix(what=what, before=a, after=b, part=i))
                p = new
        parts.append(p)
    return d.model_copy(update={"parts": [p for p in parts if p.strip()]}), fixes


def _first_change(a: str, b: str) -> Tuple[str, str]:
    i = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    s = max(0, i - 30)
    return a[s:i + 50], b[s:i + 50]


# ---------- the model's reading ----------

def _fold(t: str) -> str:
    """Characters that look alike read alike: a non-breaking hyphen or a minus is a hyphen, a narrow or fixed space a space,
    so "GPT\u2011OSS" with a non-breaking hyphen is not read as a name changed from "GPT-OSS"."""
    t = unicodedata.normalize("NFKC", t or "")
    return re.sub("[\u00a0\u2009\u202f]", " ", re.sub("[\u2010-\u2015\u2212]", "-", t))


def keep_real(raw: Any, d: Draft, source: str = "") -> Tuple[List[Problem], int]:
    """The model's problems whose quote really stands in the text. Returns them and how many were thrown away. A claim
    called unsupported whose very words stand in the source is kept for a look, not as a stop: a figure the
    article states in the same words is no reason to stop a post."""
    def norm(t: str) -> str:
        return re.sub(r"\W+", " ", _fold(t)).strip().lower()
    texts, out, dropped = [norm(p) for p in d.parts], [], 0
    src = f" {norm(source)} " if source else ""
    for x in raw if isinstance(raw, list) else []:
        q = norm(str((x or {}).get("quote") or "")) if isinstance(x, dict) else ""
        at = next((i for i, t in enumerate(texts) if len(q) >= 8 and q in t), None)
        if at is None or not str(x.get("what") or "").strip():
            dropped += 1
            continue
        kind = x.get("kind") if x.get("kind") in ("unsupported", "voice", "private", "address", "unclear") else "unclear"
        what, serious = str(x["what"])[:300], bool(x.get("serious")) and kind in ("unsupported", "private", "address")
        if kind == "unsupported" and src and f" {q} " in src:
            what, serious = what[:240] + " (the source has these same words; worth a look, not a stop)", False
        out.append(Problem(kind=kind, what=what, quote=str(x["quote"])[:200], part=at, found_by="model", serious=serious))
    return out, dropped


def report(d: Draft, problems: List[Problem], fixes: List[Fix], *, model_read: bool, note: str = "") -> QaReport:
    serious = any(p.serious for p in problems)
    own_words = d.written_by == "qa"  # cannot happen through the orchestrator; refused here as well
    verdict = "stop" if serious else "look" if problems or not model_read or own_words else "clean"
    if own_words:
        note = (note + " QA worded this text itself, so it cannot pass it.").strip()
    return QaReport(platform=d.platform, verdict=verdict, problems=problems, fixes=fixes, checked_by_model=model_read, note=note, sha256=sha(d.parts))
