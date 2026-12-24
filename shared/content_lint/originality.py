"""Two checks before publishing, both experimental and off by default. Both run on this computer; nothing here
touches the network.

ai_text_signals: a heuristic that counts what makes text read as machine-made, from the word lists already in
the lint profile (banned and watch phrases, banned patterns) and the writer profile's watch words, plus simple
stylometry: how even the sentence lengths are, how often sentences open the same way, em dashes. It gives a score with
its reasons. It is a prompt to reread, never proof of who or what wrote the text: people write evenly too, and models
can be told to vary.

ArchiveIndex: the writer's own archive as word shingles (runs of n words), so a draft can be compared with everything
in the content folder: a passage copied from an older post, or a quotation left unmarked, shows up with its file.
"""
from __future__ import annotations

import hashlib
import math
import pathlib
import re
import statistics
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

from .lint import LintConfig, _strip_markup

NOTE = ("A heuristic from word lists and sentence rhythm. It points at passages worth rereading; it cannot tell who or "
        "what wrote a text, and a high score is not proof.")
_SENT = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[A-Z0-9\"'(\[])")
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’-]*")


def _prose(text: str) -> str:
    """The author's running prose: no front matter, code, references, headings, tables, images or bare links."""
    body = _strip_markup(text)
    keep = [ln for ln in body.splitlines()
            if ln.strip() and not ln.lstrip().startswith(("|", "#", "![", ">", "```")) and not re.fullmatch(r"\s*https?://\S+\s*", ln)]
    return "\n".join(keep)


def sentences(text: str) -> List[str]:
    out = []
    for para in re.split(r"\n\s*\n|\n(?=\s*(?:[-*+]|\d+[.)])\s)", _prose(text)):
        para = " ".join(para.split())
        para = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", para)
        out += [s.strip() for s in _SENT.split(para) if len(_WORD.findall(s)) >= 3]
    return out


def ai_text_signals(text: str, cfg: LintConfig, watch_words: Iterable[str] = (), min_words: int = 80) -> Dict:
    """{score 0-100, level, reasons[], counts{}, heuristic, note}. Each reason names what was counted and an example."""
    prose = _prose(text)
    words = _WORD.findall(prose)
    n = len(words)
    out = {"heuristic": True, "note": NOTE, "words": n, "score": 0, "level": "too short", "reasons": [], "counts": {}}
    if n < min_words:
        out["reasons"].append(f"only {n} words; the check needs at least {min_words} to say anything")
        return out
    low = prose.lower()
    per_k = 1000.0 / n
    points = 0.0

    # 1. Flagged words and phrases from your lists.
    phrases = list(dict.fromkeys([p.lower() for p in [*cfg.banned_phrases, *cfg.warn_phrases, *watch_words] if p]))
    hits = Counter()
    for p in phrases:
        k = len(re.findall(r"(?<![a-z])" + re.escape(p) + r"(?![a-z])", low))
        if k:
            hits[p] = k
    for name, rx in (cfg.banned_regex or {}).items():
        rx = rx[5:] if rx.startswith("warn:") else rx
        k = len(re.findall(rx, prose, flags=re.I | re.M))
        if k:
            hits[name] = k
    flagged = sum(hits.values())
    rate = flagged * per_k
    out["counts"]["flagged_per_1000_words"] = round(rate, 1)
    if flagged:
        points += min(35.0, rate * 7)
        top = ", ".join(f"{w} ({c})" for w, c in hits.most_common(5))
        out["reasons"].append(f"{flagged} flagged words or phrases ({rate:.1f} per 1,000 words): {top}")

    # 2. Sentence rhythm: machine text runs in sentences of much the same length.
    sents = sentences(text)
    lens = [len(_WORD.findall(s)) for s in sents]
    if len(lens) >= 6:
        mean = statistics.fmean(lens)
        cv = statistics.pstdev(lens) / mean if mean else 0.0
        out["counts"]["sentence_length_mean"] = round(mean, 1)
        out["counts"]["sentence_length_spread"] = round(cv, 2)
        if cv < 0.45:
            points += min(30.0, (0.45 - cv) * 120)
            out["reasons"].append(f"sentence lengths are very even (spread {cv:.2f}; varied writing is usually above 0.45), "
                                  f"most between {min(lens)} and {max(lens)} words")
        short = sum(1 for x in lens if x <= 6) / len(lens)
        if short < 0.05 and len(lens) >= 15:
            points += 5
            out["reasons"].append("almost no short sentences (six words or fewer)")

    # 3. Repeated openers: the same first word, or the same two, again and again.
    if len(sents) >= 6:
        first = Counter(_WORD.findall(s)[0].lower() for s in sents if _WORD.findall(s))
        word, k = first.most_common(1)[0]
        share = k / len(sents)
        out["counts"]["top_opener_share"] = round(share, 2)
        if share >= 0.2 and k >= 4 and word not in ("i",):
            points += min(15.0, (share - 0.15) * 60)
            out["reasons"].append(f"{k} of {len(sents)} sentences open with {word!r}")
        runs = 0
        for a, b, c in zip(sents, sents[1:], sents[2:]):
            if len({tuple(_WORD.findall(x)[:1]) for x in (a, b, c)}) == 1:
                runs += 1
        if runs:
            points += min(10.0, runs * 3)
            out["reasons"].append(f"{runs} places where three sentences in a row open the same way")

    # 4. Em dashes, which machine text uses far more than people do.
    dashes = prose.count("—") + len(re.findall(r" -- ", prose))
    if dashes:
        d = dashes * per_k
        out["counts"]["em_dashes_per_1000_words"] = round(d, 1)
        if d >= 2:
            points += min(10.0, d * 2)
            out["reasons"].append(f"{dashes} em dashes ({d:.1f} per 1,000 words)")

    score = int(round(min(100.0, points)))
    out["score"] = score
    out["level"] = "few signals" if score < 25 else "some signals" if score < 55 else "many signals"
    if not out["reasons"]:
        out["reasons"].append("nothing from your word lists, and the sentence rhythm varies")
    return out


# ---------- the writer's own archive ----------

def _norm_words(text: str) -> List[str]:
    return [w.lower().replace("’", "'") for w in _WORD.findall(_prose(text))]


def _shingles(words: List[str], k: int) -> Dict[int, int]:
    """{hash of the k words starting at i: i}, first position only."""
    out: Dict[int, int] = {}
    for i in range(0, max(0, len(words) - k + 1)):
        h = int.from_bytes(hashlib.blake2b(" ".join(words[i:i + k]).encode(), digest_size=8).digest(), "big")
        out.setdefault(h, i)
    return out


class ArchiveIndex:
    """Shingles of every text file under a folder, rebuilt only for files that changed since the last build."""

    def __init__(self, k: int = 8):
        self.k = k
        self.files: Dict[str, Tuple[float, int, set]] = {}  # rel path: (mtime, words, shingle hashes)
        self.where: Dict[int, set] = defaultdict(set)

    def build(self, root: pathlib.Path, exts: Iterable[str], skip_dir=lambda name: False, max_files: int = 5000) -> int:
        exts = {e.lower() for e in exts}
        seen = set()
        count = 0
        for f in sorted(root.rglob("*")):
            if count >= max_files:
                break
            rel_parts = f.relative_to(root).parts
            if any(skip_dir(p) or p.startswith(".") for p in rel_parts[:-1]) or not f.is_file() or f.suffix.lower() not in exts:
                continue
            rel = "/".join(rel_parts)
            seen.add(rel)
            count += 1
            mt = f.stat().st_mtime
            if rel in self.files and self.files[rel][0] == mt:
                continue
            self._drop(rel)
            words = _norm_words(f.read_text(encoding="utf-8", errors="replace"))
            sh = set(_shingles(words, self.k))
            self.files[rel] = (mt, len(words), sh)
            for h in sh:
                self.where[h].add(rel)
        for rel in [r for r in self.files if r not in seen]:
            self._drop(rel)
        return len(self.files)

    def _drop(self, rel: str) -> None:
        old = self.files.pop(rel, None)
        if old:
            for h in old[2]:
                s = self.where.get(h)
                if s:
                    s.discard(rel)
                    if not s:
                        del self.where[h]

    def compare(self, text: str, exclude: Optional[str] = None, min_overlap: float = 0.08, top: int = 8) -> Dict:
        """Files that share passages with the text: share of the text's shingles found there, and the passages."""
        words = _norm_words(text)
        sh = _shingles(words, self.k)
        if not sh:
            return {"shingles": 0, "matches": [], "note": f"the text is shorter than {self.k} words"}
        per: Dict[str, List[int]] = defaultdict(list)
        for h, i in sh.items():
            for rel in self.where.get(h, ()):
                if rel != exclude:
                    per[rel].append(i)
        matches = []
        for rel, pos in per.items():
            share = len(pos) / len(sh)
            if share < min_overlap:
                continue
            matches.append({"file": rel, "share": round(share, 3), "shared_runs": len(pos),
                            "passages": _passages(words, sorted(pos), self.k)[:3]})
        matches.sort(key=lambda m: -m["share"])
        return {"shingles": len(sh), "words": self.k, "matches": matches[:top]}


def _passages(words: List[str], pos: List[int], k: int) -> List[str]:
    """Joins neighbouring shared runs into the passages they cover, longest first."""
    spans: List[List[int]] = []
    for i in pos:
        if spans and i <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], i + k)
        else:
            spans.append([i, i + k])
    spans.sort(key=lambda s: -(s[1] - s[0]))
    return [" ".join(words[a:b]) for a, b in spans]


def web_phrases(text: str, count: int = 3, min_words: int = 8, max_words: int = 14) -> List[str]:
    """Short phrases worth searching for as exact quotes: the most distinctive sentences of a fitting length, cut to
    max_words, with no links or numbers-only runs. Only these leave the computer, and only on click."""
    cands = []
    for s in sentences(text):
        w = _WORD.findall(s)
        if len(w) < min_words or "http" in s:
            continue
        phrase = " ".join(w[:max_words])
        rare = sum(1 for x in w if len(x) >= 7) / len(w)  # longer words make a quote more telling
        cands.append((rare + 0.01 * math.log(len(w)), phrase))
    cands.sort(key=lambda x: -x[0])
    out: List[str] = []
    for _s, p in cands:
        if p not in out:
            out.append(p)
        if len(out) >= count:
            break
    return out
