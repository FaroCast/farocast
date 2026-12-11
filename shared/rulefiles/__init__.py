"""Rule files: plain Markdown files in the workspace that tell the agents how to write (tone, dos and don'ts,
platform formats). Each starts with a small YAML header:

    ---
    title: Voice and tone
    applies_to: [all]            # platforms, or all
    used_by: [ideas, derive, review]
    ---

The agents put the matching files into their instructions (`rules_for`). Studio > Rules edits them.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re
import shutil
from typing import Dict, List, Optional

import yaml

_HEAD = re.compile(r"\A---\n(.*?)\n---\n?", re.S)
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}\.md$")


def rules_dir(workspace_root: pathlib.Path, workspace_settings: Optional[dict]) -> pathlib.Path:
    rel = ((workspace_settings or {}).get("content") or {}).get("rules_dir") or ".farocast/rules"
    return (workspace_root / rel).resolve()


def parse(text: str) -> Dict:
    m = _HEAD.match(text)
    head = (yaml.safe_load(m.group(1)) or {}) if m else {}
    return {"title": head.get("title"), "applies_to": head.get("applies_to") or [], "used_by": head.get("used_by") or [],
            "body": text[m.end():] if m else text}


def list_rules(folder: pathlib.Path) -> List[Dict]:
    out = []
    for f in sorted(folder.glob("*.md")) if folder.exists() else []:
        text = f.read_text(encoding="utf-8")
        p = parse(text)
        out.append({"name": f.name, "title": p["title"] or f.stem.replace("-", " "), "applies_to": p["applies_to"],
                    "used_by": p["used_by"], "text": text,
                    "updated": dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc).isoformat()})
    return out


def rules_for(folder: pathlib.Path, platform: Optional[str], job: str) -> str:
    """The rule text for one job on one platform, ready to put in a model's instructions."""
    parts = []
    for r in list_rules(folder):
        ap = r["applies_to"]
        if job not in r["used_by"]:
            continue
        if not ("all" in ap or (platform and platform in ap) or (platform is None and ap)):
            continue
        parts.append(f"## {r['title']}\n{parse(r['text'])['body'].strip()}")
    return "\n\n".join(parts)


def save_rule(folder: pathlib.Path, name: str, text: str, backups: pathlib.Path) -> Dict:
    if not _NAME.match(name):
        raise ValueError("file names use lower-case letters, digits and hyphens, ending in .md")
    head = _HEAD.match(text)
    if head:
        yaml.safe_load(head.group(1))  # a broken header raises here, before anything is written
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / name
    if f.exists():
        backups.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, backups / f"{name}.{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.bak")
    tmp = f.with_suffix(".md.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(f)
    return {"name": name, "saved": True}


def delete_rule(folder: pathlib.Path, name: str, backups: pathlib.Path) -> Dict:
    """Removes a rule file from use; the file itself is moved into the backups folder, never destroyed."""
    if not _NAME.match(name):
        raise ValueError("not a rule file name")
    f = folder / name
    if not f.exists():
        raise FileNotFoundError(name)
    backups.mkdir(parents=True, exist_ok=True)
    kept = backups / f"{name}.{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.deleted"
    shutil.move(str(f), str(kept))
    return {"name": name, "deleted": True, "kept_at": str(kept)}


def rename_rule(folder: pathlib.Path, name: str, new: str) -> Dict:
    if not _NAME.match(name) or not _NAME.match(new):
        raise ValueError("file names use lower-case letters, digits and hyphens, ending in .md")
    src, dest = folder / name, folder / new
    if not src.exists():
        raise FileNotFoundError(name)
    if dest.exists():
        raise FileExistsError(new)
    src.rename(dest)
    return {"name": new, "renamed_from": name}
