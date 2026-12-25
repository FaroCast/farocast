"""The video file a post uploads: `extra.video = {path, title, privacy, ...}` on the queued item. A relative path is read
against the workspace; an absolute one must lie inside the workspace or one of `api.video_roots` in settings."""
from __future__ import annotations

import os
import pathlib
from typing import Any, Dict, List

from ._http import ApiError

SUFFIXES = (".mp4", ".mov", ".m4v", ".webm", ".mkv")


def video_file(video: Dict[str, Any], roots: List[pathlib.Path]) -> pathlib.Path:
    raw = str((video or {}).get("path") or "")
    if not raw:
        raise ApiError("this post has no video file attached")
    p = pathlib.Path(os.path.expandvars(raw)).expanduser()
    if not p.is_absolute():
        p = roots[0] / p
    p = p.resolve()
    if p.suffix.lower() not in SUFFIXES:
        raise ApiError(f"{p.name} is not a video file ({', '.join(SUFFIXES)})")
    if not any(p == r.resolve() or r.resolve() in p.parents for r in roots):
        raise ApiError(f"{p.name} is outside the workspace and the video folders in settings (api.video_roots)")
    if not p.is_file():
        raise ApiError(f"the video file does not exist: {p.name}")
    return p


def attached(raw: str, roots: List[pathlib.Path], suffixes: tuple, what: str) -> pathlib.Path:
    """Another file of the post (a thumbnail, a captions file), under the same rule as the video: a relative path is
    read against the workspace, an absolute one must lie inside the workspace or `api.video_roots`."""
    p = pathlib.Path(os.path.expandvars(str(raw or ""))).expanduser()
    if not str(raw or "").strip():
        raise ApiError(f"no {what} file named")
    if not p.is_absolute():
        p = roots[0] / p
    p = p.resolve()
    if p.suffix.lower() not in suffixes:
        raise ApiError(f"{p.name} is not a {what} file ({', '.join(suffixes)})")
    if not any(p == r.resolve() or r.resolve() in p.parents for r in roots):
        raise ApiError(f"{p.name} is outside the workspace and the video folders in settings (api.video_roots)")
    if not p.is_file():
        raise ApiError(f"the {what} file does not exist: {p.name}")
    return p


def meta(text: str, video: Dict[str, Any], path: pathlib.Path) -> Dict[str, Any]:
    """Title (the video's own, else the first line of the text, else the file name), description, privacy, tags, and
    `synthetic` (the altered or synthetic content disclosure; None when the post does not say) and `language`."""
    first = text.strip().splitlines()[0][:100] if text.strip() else path.stem
    return {"title": video.get("title") or first, "description": video.get("description") or text,
            "privacy": video.get("privacy"), "tags": video.get("tags") or [], "synthetic": video.get("synthetic"),
            "language": video.get("language")}
