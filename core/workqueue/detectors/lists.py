"""The workspace's own to-do files (work_queue.todo_files): `- [ ]` open, `- [~]` started, `- [!]` waits on you,
`- [x]` done. A line's label (E1, A17) under its `## ` heading keeps the item's id while its notes grow."""
from __future__ import annotations

import hashlib
import re
from typing import Iterable

from workqueue.core import Ctx, Item, detector

LINE = re.compile(r"^\s*[-*]\s+\[( |~|!)\]\s+(.+)$")
LABEL = re.compile(r"^([A-Z]{1,3}\d{1,3})\b")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _plain(text: str) -> str:
    """The request without its dated progress notes in brackets."""
    t = re.sub(r"\((?:[^()]|\([^()]*\))*\d{4}-\d{2}-\d{2}(?:[^()]|\([^()]*\))*\)", "", text)
    return re.sub(r"\s+", " ", t).strip()


@detector("todo.open")
def todo_files(ctx: Ctx) -> Iterable[Item]:
    if not ctx.root:
        return
    for rel in ctx.conf.get("todo_files") or []:
        f = ctx.root / str(rel)
        if not f.is_file():
            continue
        head, since = "", None
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("## "):
                head = line[3:].strip()
                m = DATE.search(head)
                since = m.group(0) if m else None
                continue
            m = LINE.match(line)
            if not m:
                continue
            mark, text = m.groups()
            lab = LABEL.match(text)
            key = f"{rel}:{head[:60]}:{lab.group(1) if lab else hashlib.sha1(text[:80].encode()).hexdigest()[:10]}"
            plain = _plain(text) or text
            age = ctx.days_since(since)
            yield Item("todo.open", key, plain[:140], {" ": "Open", "~": "Started", "!": "Waits on you"}[mark]
                       + f" in {rel}" + (f", {head}" if head else "") + ".",
                       "Read the whole line for its notes, do the next part, and update the line's state and notes.",
                       "you" if mark == "!" else "agent_then_you", priority=2 if age is not None and age <= 7 else 3,
                       since=since, href=f"/studio/explorer?open={rel}", fp=mark, detail={"file": str(rel), "line": text[:600]})
