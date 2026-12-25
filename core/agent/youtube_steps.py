"""The steps after a YouTube upload through the API: the post's custom thumbnail and its captions file.

A post's video may name `thumbnail` (JPG or PNG) and `captions` (SRT, VTT or SBV), with `caption_language` (else the
video's `language`, else `platforms.youtube.api.language`) and `caption_name`. Each is sent through the YouTube Data
API once the video is up. The video is already live at that point, so a step that fails is reported with its reason,
and the post is not marked failed.

Each step gives one row: {"step", "route": "api", "browser" or "none", "ok", "detail"}. A refusal Google words in a
known way (missing captions permission, custom thumbnails not enabled) gets a plain cause and fix.

YouTube Studio by browser (experimental, off unless experimental.youtube_studio): a step refused with HTTP 403 is done
in YouTube Studio in your own Chrome instead, through the browser worker (tasks youtube_studio.thumbnail and
youtube_studio.captions). The task checks first that Studio shows the channel in platforms.youtube.studio_browser
.channel_id and changes nothing otherwise. Setup and limits: docs/youtube-studio-browser.md.

Read-only check of that setup (opens Studio, confirms the channel, opens the video's Details page, changes nothing):
  farocast youtube-studio check [VIDEO_ID]
"""
from __future__ import annotations

import json
import pathlib
import sys
from typing import Any, Callable, Dict, List, Optional

TASKS = {"thumbnail": "youtube_studio.thumbnail", "captions": "youtube_studio.captions"}

THUMBNAIL_SUFFIXES = (".jpg", ".jpeg", ".png")
CAPTION_SUFFIXES = (".srt", ".vtt", ".sbv")


def wanted(video: Dict[str, Any]) -> bool:
    """True when the post's video names a thumbnail or a captions file."""
    return bool((video or {}).get("thumbnail") or (video or {}).get("captions"))


def studio_on(cfg: Dict[str, Any]) -> bool:
    """experimental.youtube_studio: the browser fallback is off unless you turn it on."""
    return bool((cfg.get("experimental") or {}).get("youtube_studio"))


def channel_id(cfg: Dict[str, Any]) -> str:
    yt = (cfg.get("platforms") or {}).get("youtube") or {}
    return str((yt.get("studio_browser") or {}).get("channel_id") or "").strip()


def studio_route(cfg: Dict[str, Any], call: Callable[[str, Dict[str, Any]], Dict[str, Any]],
                 tasks: Callable[[], List[str]]) -> Optional[Callable[[str, str, pathlib.Path], Dict[str, Any]]]:
    """None while the fallback is off. Otherwise a function (step, video id, file) -> {"ok", "detail"} that runs the
    step's Studio task as a live change through `call(task, args)` (the browser worker), after checking that the
    channel id is set and the worker offers the task. `tasks()` is asked only when a step was refused."""
    if not studio_on(cfg):
        return None

    def run(step: str, video_id: str, path: pathlib.Path) -> Dict[str, Any]:
        ch = channel_id(cfg)
        if not ch:
            return {"ok": False, "detail": "YouTube Studio by browser is on, but platforms.youtube.studio_browser"
                                           ".channel_id is not set, so Studio's channel cannot be confirmed"}
        if TASKS[step] not in (tasks() or []):
            return {"ok": False, "detail": "YouTube Studio by browser is on, but the browser worker is not running "
                                           "(farocast start --browser)"}
        res = call(TASKS[step], {"channel_id": ch, "video_id": video_id, "path": str(path), "live": True})
        out = res.get("result") or {}
        if res.get("ok") and out.get("ok") is not False:
            return {"ok": True, "detail": "done in YouTube Studio by browser after the API refused it"}
        why = str(out.get("error") or res.get("error") or "not done").splitlines()[0][:300]
        return {"ok": False, "detail": f"YouTube Studio by browser: {why}",
                **({"screenshot": res["screenshot"]} if res.get("screenshot") else {})}

    return run


def _refused(exc: Exception) -> bool:
    """A refusal the browser can get round: HTTP 403 (a missing scope or a channel permission)."""
    from platform_api._http import NotConnected
    return not isinstance(exc, NotConnected) and (getattr(exc, "status", None) == 403 or str(exc).startswith("403 "))


def finish(pc: Dict[str, Any], video_id: str, video: Dict[str, Any], roots: List[pathlib.Path],
           studio: Optional[Callable[[str, str, pathlib.Path], Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Thumbnail, then captions, through the API; a step refused with HTTP 403 goes to `studio` (see studio_route)
    when that is given. Never raises."""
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
            row = {"step": name, "route": "none", "ok": False, "detail": youtube.hint(exc) or str(exc),
                   "api_error": str(exc), "status": getattr(exc, "status", None)}
            if studio is not None and _refused(exc):
                try:
                    got = studio(name, video_id, path)
                except Exception as err:  # the worker answered strangely: report it, the video is up
                    got = {"ok": False, "detail": f"YouTube Studio by browser: {err}"}
                if got.get("ok"):
                    row.update(route="browser", ok=True, detail=got["detail"])
                else:
                    row["detail"] = f"{row['detail']}. {got.get('detail')}"
                    row.update({k: v for k, v in got.items() if k == "screenshot"})
            rows.append(row)
    return rows


def summary(rows: List[Dict[str, Any]]) -> str:
    """One line for the run's step: what was done by which route, and what was not, with the reason."""
    return "; ".join(f"{r['step']} by {r['route']}" if r["ok"] else f"{r['step']} NOT done: {r['detail']}"
                     for r in rows)


def _main(argv: List[str]) -> int:
    import argparse
    from agent.runtime import settings, worker
    ap = argparse.ArgumentParser(prog="farocast youtube-studio",
                                 description="YouTube Studio by browser (experimental): a read-only check of the setup")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="confirm the channel and open the video's Details page; changes nothing")
    c.add_argument("video_id", nargs="?", default="")
    o = ap.parse_args(argv)
    cfg = settings()
    if not studio_on(cfg):
        print("YouTube Studio by browser is off. Turn on experimental.youtube_studio in Settings > Safety and schedule "
              "if you accept the risk (docs/youtube-studio-browser.md).", file=sys.stderr)
        return 2
    if not channel_id(cfg):
        print("Set platforms.youtube.studio_browser.channel_id (UC...) first.", file=sys.stderr)
        return 2
    try:
        res = worker("youtube_studio.check", {"channel_id": channel_id(cfg), "video_id": o.video_id}, cfg, timeout=300)
    except Exception as exc:
        print(f"The browser worker is not answering ({exc}). Start it with: farocast start --browser", file=sys.stderr)
        return 1
    print(json.dumps(res.get("result") if res.get("ok") else {"error": res.get("error")}, indent=1))
    r = res.get("result") or {}
    return 0 if res.get("ok") and r.get("channel_ok") and (not o.video_id or r.get("video_open")) else 1


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
