"""Starter packs: ready-made rule files shipped in `examples/rules/<pack>/` that a writer can copy into a workspace.

Copying never replaces a file the writer already has: a rule file with the same name is left alone and reported as
skipped. Only `*.md` rule files are copied; the pack's README and any `.yaml` reference files stay in the repo.
"""
from __future__ import annotations

import pathlib
import shutil
from typing import Dict, List

EXAMPLES = pathlib.Path(__file__).resolve().parents[2] / "examples" / "rules"


def available() -> List[str]:
    """Pack names: the folders under examples/rules that hold rule files."""
    if not EXAMPLES.is_dir():
        return []
    return sorted(d.name for d in EXAMPLES.iterdir() if d.is_dir() and any(d.glob("*.md")))


def install(pack: str, dest: pathlib.Path, examples: pathlib.Path = EXAMPLES) -> Dict[str, List[str]]:
    """Copy a pack's rule files into `dest`; existing files are kept. Returns the names copied and skipped."""
    src = (examples / pack).resolve()
    if src.parent != examples.resolve() or not src.is_dir():
        raise FileNotFoundError(f"no rule pack named {pack!r}; packs: {', '.join(available()) or 'none'}")
    dest.mkdir(parents=True, exist_ok=True)
    copied, skipped = [], []
    for f in sorted(src.glob("*.md")):
        if f.name.lower() == "readme.md":
            continue
        target = dest / f.name
        if target.exists():
            skipped.append(f.name)
            continue
        tmp = target.with_suffix(".md.tmp")
        shutil.copy2(f, tmp)
        tmp.replace(target)
        copied.append(f.name)
    return {"copied": copied, "skipped": skipped}
