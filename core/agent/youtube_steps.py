"""The steps after a YouTube upload through the API: the post's custom thumbnail and its captions file.

A post's video may name `thumbnail` (JPG or PNG) and `captions` (SRT, VTT or SBV), with `caption_language` (else the
video's `language`, else `platforms.youtube.api.language`) and `caption_name`. Each is sent through the YouTube Data
API once the video is up. The video is already live at that point, so a step that fails is reported with its reason,
and the post is not marked failed.

Each step gives one row: {"step", "route": "api" or "none", "ok", "detail"}. A refusal Google words in a known way
(missing captions permission, custom thumbnails not enabled) gets a plain cause and fix.
"""
from __future__ import annotations

import pathlib
from typing import Any, Dict, List

THUMBNAIL_SUFFIXES = (".jpg", ".jpeg", ".png")
CAPTION_SUFFIXES = (".srt", ".vtt", ".sbv")


def wanted(video: Dict[str, Any]) -> bool:
    """True when the post's video names a thumbnail or a captions file."""
    return bool((video or {}).get("thumbnail") or (video or {}).get("captions"))


def finish(pc: Dict[str, Any], video_id: str, video: Dict[str, Any], roots: List[pathlib.Path]) -> List[Dict[str, Any]]:
    """Thumbnail, then captions, through the API. Never raises."""
    from platform_api import youtube
    from platform_api._http import ApiError
    from platform_api._video import attached

    a = pc.get("api") or {}
    rows: List[Dict[str, Any]] = []
    steps = []
    if video.get("thumbnail"):
        steps.append(("thumbnail", video["thumbnail"], THUMBNAIL_SUFFIXES, "thumbnail",
                      lambda p: youtube.set_thumbnail(video_id, p, pc)))
    if video.get("captions"):
        lang = video.get("caption_language") or video.get("language") or a.get("language")
        if not lang:
            rows.append({"step": "captions", "route": "none", "ok": False,
                         "detail": "the captions need a language: set caption_language on the post's video, or "
                                   "platforms.youtube.api.language"})
        else:
            steps.append(("captions", video["captions"], CAPTION_SUFFIXES, "captions",
                          lambda p: youtube.insert_caption(video_id, p, lang, video.get("caption_name") or "", pc)))
    for name, raw, suffixes, what, send in steps:
        try:
            path = attached(raw, roots, suffixes, what)
        except ApiError as exc:
            rows.append({"step": name, "route": "none", "ok": False, "detail": str(exc)})
            continue
        try:
            send(path)
            rows.append({"step": name, "route": "api", "ok": True, "detail": path.name})
        except (ApiError, OSError) as exc:
            rows.append({"step": name, "route": "none", "ok": False, "detail": youtube.hint(exc) or str(exc),
                         "api_error": str(exc), "status": getattr(exc, "status", None)})
    return rows


def summary(rows: List[Dict[str, Any]]) -> str:
    """One line for the run's step: what was done by which route, and what was not, with the reason."""
    return "; ".join(f"{r['step']} by {r['route']}" if r["ok"] else f"{r['step']} NOT done: {r['detail']}"
                     for r in rows)
