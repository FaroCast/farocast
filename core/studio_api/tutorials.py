"""Tutorials (docs/tutorials/*.md) served to Studio, so each platform panel in Settings can open "How to connect" in
place, beside the fields it explains."""
from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException

router = APIRouter()
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")


def _dir():
    from studio_api import app as A
    return A.ROOT / "docs" / "tutorials"


def _title(text: str, name: str) -> str:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else name.replace("-", " ")


@router.get("/api/tutorials")
def tutorials():
    d = _dir()
    out = []
    for f in sorted(d.glob("*.md")) if d.is_dir() else []:
        if f.stem == "README":
            continue
        out.append({"name": f.stem, "title": _title(f.read_text(encoding="utf-8"), f.stem)})
    return out


@router.get("/api/tutorials/{name}")
def tutorial(name: str):
    if not _NAME.match(name):
        raise HTTPException(400, "not a tutorial name")
    f = _dir() / f"{name}.md"
    if not f.is_file():
        raise HTTPException(404, f"no tutorial named {name}")
    text = f.read_text(encoding="utf-8")
    return {"name": name, "title": _title(text, name), "path": f"docs/tutorials/{name}.md", "text": text}
