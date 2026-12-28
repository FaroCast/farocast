"""Find what a video is about: "lesson 0.2" or a few words of a title become the lesson or script file, its title, its line, what
is said in it, and words to look for pictures with. Only reads files under the content folder (workspace.root), by the
patterns in videokit.find_globs.
"""
from __future__ import annotations

import pathlib
import re
from typing import Any, Dict, List, Optional

import yaml

from videokit.assets import STOP, words
from videokit.jobs import VideoKitError, conf, slug


def _root(cfg: Dict[str, Any]) -> pathlib.Path:
    return pathlib.Path(str((cfg.get("workspace") or {}).get("root") or ".")).expanduser()


def _candidates(cfg: Dict[str, Any]) -> List[pathlib.Path]:
    root, seen, out = _root(cfg), set(), []
    for g in conf(cfg).get("find_globs") or []:
        for p in sorted(root.glob(g)):
            if p.is_file() and p not in seen and "/node_modules/" not in str(p):
                seen.add(p)
                out.append(p)
    return out


def _lesson_number(text: str) -> Optional[str]:
    m = re.search(r"\b(?:lesson|les|l)?\s*(\d{1,2})\.(\d{1,2})\b", text, re.I)
    return f"{int(m.group(1))}-{int(m.group(2)):02d}" if m else None


def read(path: pathlib.Path) -> Dict[str, Any]:
    """Title, line, the rows that are said, and the slides that hold text, from a lesson .yaml or a script .md."""
    text = path.read_text(encoding="utf-8")
    if path.suffix in (".yaml", ".yml"):
        y = yaml.safe_load(text) or {}
        slides = y.get("slides") or {}
        first = slides.get(y.get("start") or "title") or {}
        rows = []
        for sc in y.get("scenes") or []:
            for b in sc.get("beats") or []:
                if b.get("say"):
                    rows.append({"scene": sc.get("scene") or "", "say": str(b["say"]).strip(), "slides": [d.get("slide") for d in b.get("do") or [] if isinstance(d, dict) and d.get("slide")]})
        label = str(y.get("label") or "")
        pics_dir = path.parent.parent / "pictures"
        pictures = []
        for name, sl in slides.items():
            if not isinstance(sl, dict):
                continue
            f = pics_dir / str(sl["image"]) if sl.get("image") else (pics_dir / "maps" / f"{sl['map']}.png" if sl.get("map") else None)
            if f is not None and f.is_file():
                said = " ".join(str(x.get("text") or "") for x in sl.get("steps") or [] if isinstance(x, dict))
                pictures.append({"slide": name, "file": str(f), "title": said or f"{sl.get('map') or name} concept map"})
        keys = [{"slide": n, "text": str(sl.get("text")), "small": str(sl.get("small") or "")} for n, sl in slides.items()
                if isinstance(sl, dict) and sl.get("kind") == "key" and sl.get("text")]
        return {"kind": "lesson", "title": first.get("title") or label.split("|")[-1].strip(), "line": first.get("line") or "",
                "kicker": re.sub(r"\s+", " ", str(first.get("part") or "")).title(), "label": label, "series": label.split("|")[0].strip(),
                "rows": rows, "slides": slides, "sources": y.get("sources") or [], "pictures": pictures, "keys": keys}
    # a script or narration in Markdown: the first heading is the title, paragraphs are said
    title, rows = path.stem.replace("-", " "), []
    for block in re.split(r"\n\s*\n", text):
        b = block.strip()
        if not b or b.startswith(("<!--", "---", "|", "```")):
            continue
        if b.startswith("#"):
            if title == path.stem.replace("-", " "):
                title = b.lstrip("#").strip()
            continue
        b = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", re.sub(r"[*_`>]", "", b))
        rows.append({"scene": "", "say": " ".join(b.split()), "slides": []})
    return {"kind": "script", "title": title, "line": "", "kicker": "", "label": "", "series": "", "rows": rows, "slides": {}, "sources": [],
            "pictures": [], "keys": []}


# words that carry no picture: fillers, verbs of saying and doing, numbers spoken as words
FILLER = {"again", "also", "always", "another", "back", "because", "before", "being", "both", "come", "could", "does", "done", "each",
          "every", "first", "from", "give", "gives", "have", "here", "into", "just", "know", "last", "like", "look", "make", "many",
          "more", "most", "much", "must", "need", "never", "next", "only", "other", "really", "right", "same", "says", "second", "should",
          "show", "some", "soon", "still", "take", "than", "that", "their", "them", "then", "there", "these", "they", "thing", "this",
          "those", "three", "through", "very", "want", "well", "were", "when", "where", "which", "while", "will", "with", "would",
          "write", "your", "yourself", "whole", "long", "one", "two", "letter", "word", "words", "stop", "calculates", "arrived", "try"}


def content_words(text: str) -> List[str]:
    return [w for w in words(text) if len(w) > 3 and w not in STOP and w not in FILLER]


def queries(info: Dict[str, Any], n: int = 4) -> List[str]:
    """Words to look for pictures with: the title first, then the content words said most often."""
    qs = [" ".join(content_words(info.get("title") or "")[:3]) or " ".join(words(info.get("title") or "")[:3])]
    # what the slides mark as the key words come next (a lesson's "mark" and slide titles)
    for sl in (info.get("slides") or {}).values():
        if isinstance(sl, dict):
            for k in ("mark", "title"):
                cw = content_words(str(sl.get(k) or ""))
                if cw and k == "mark":
                    qs.append(" ".join(cw[:2]))
    counts: Dict[str, int] = {}
    for r in info.get("rows") or []:
        for w in content_words(r["say"]):
            counts[w] = counts.get(w, 0) + 1
    qs += [w for w, _ in sorted(counts.items(), key=lambda kv: -kv[1]) if w not in qs[0]]
    return [q for q in dict.fromkeys(qs) if q.strip()][:n]


def jargon(text: str):
    """A key line that defines a term ("A hash is the fingerprint of a file") as a jargon box, else None."""
    m = re.match(r"^(?:an?|the)?\s*([A-Za-z][\w-]{1,30}(?: [\w-]{1,30})?) (?:is|means) (.{4,80})$", text.strip().rstrip("."), re.I)
    if not m or len(m.group(2).split()) > 12:
        return None
    return {"term": m.group(1)[:1].upper() + m.group(1)[1:], "meaning": m.group(2)}


def find(cfg: Dict[str, Any], text: str) -> Dict[str, Any]:
    """The best matching lesson or script for a few words ("lesson 0.2", "download ubuntu")."""
    files = _candidates(cfg)
    if not files:
        raise VideoKitError("no lessons or scripts found; set videokit.find_globs and workspace.root")
    num = _lesson_number(text)
    pick = None
    if num:
        pick = next((p for p in files if p.name.startswith(num + "-") or p.parent.name.startswith(num + "-")), None)
    if pick is None:
        want = words(text)
        best = 0.0
        for p in files:
            hay = set(words(p.stem.replace("-", " ") + " " + p.parent.name.replace("-", " ")))
            s = sum(1 for w in want if w in hay) / max(len(want), 1)
            if s > best:
                best, pick = s, p
        if best < 0.5:
            raise VideoKitError(f"nothing matches {text!r} among {len(files)} lessons and scripts")
    info = read(pick)
    said = " ".join(r["say"] for r in info["rows"])
    return {"file": str(pick), "kind": info["kind"], "title": info["title"], "line": info["line"], "kicker": info["kicker"], "series": info["series"],
            "rows": len(info["rows"]), "words": len(said.split()), "queries": queries(info), "job": slug(pick.stem, 8),
            "pictures": info["pictures"], "keys": info["keys"],
            "summary": f"{pick.name}: {info['title']} ({len(info['rows'])} lines said, about {len(said.split())} words)"}
