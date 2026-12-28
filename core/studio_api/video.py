"""Demo videos: list them, plan one with the model, read and approve the plan, build it and watch it.

A video lives in the content folder, under <project>/videos/<name>/ (video.folder in the settings), with its script, its
plan and the finished MP4. The work is done by the video package; this file only serves it to Studio. A build runs in the
background, one at a time, and every step shows in the activity log.
"""
from __future__ import annotations

import pathlib
import re
import threading
from typing import Any, Dict, Optional

import yaml
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from agent import activity, heavy
from agent.runtime import chat_json
from video import build as B
from video import voice as V



def _on() -> None:
    _app().require("video", "Narrated videos")


router = APIRouter(dependencies=[Depends(_on)])
_LOCK = threading.Lock()
_NOW: Dict[str, Any] = {"video": None, "step": None, "log": [], "error": None}


def _app():
    from studio_api import app as A  # app.py imports this module
    return A


def _cfg() -> Dict[str, Any]:
    return _app().cfg().get("video") or {}


def _root() -> pathlib.Path:
    return _app().workspace_root().resolve()


def _base(path: str) -> pathlib.Path:
    """A video folder inside the content folder; anything outside is refused."""
    p = (_root() / path).resolve()
    if _root() not in p.parents or not (p / "script.md").is_file():
        raise HTTPException(404, "No video there.")
    return p


def _stage(base: pathlib.Path) -> str:
    plan = B.read_plan(base)
    f = B.files(base)
    if _NOW["video"] == base:
        return "working"
    if not plan:
        return "script"
    if not B.approved(base, plan):
        return "plan"
    if not f["video"].exists():
        return "approved"
    report = _report(base)
    return "done" if report and report["of"] == B.fingerprint(base, plan) and not report["problems"] else "approved"


def _report(base: pathlib.Path) -> Optional[Dict[str, Any]]:
    import json
    p = B.files(base)["build"] / "report.json"
    return json.loads(p.read_text()) if p.exists() else None


def _brief(base: pathlib.Path) -> Dict[str, Any]:
    from video.spec import parse_script
    f = B.files(base)
    return {"path": base.relative_to(_root()).as_posix(), "name": base.name,
            "title": parse_script(f["script"].read_text(encoding="utf-8"))["title"] or base.name,
            "stage": _stage(base), "has_video": f["video"].exists()}


@router.get("/api/videos")
def videos() -> Dict[str, Any]:
    root = _root()
    found = [p.parent for p in root.glob(_cfg().get("folder_glob") or "**/videos/*/script.md") if ".farocast" not in p.parts]
    return {"videos": [_brief(b) for b in sorted(found)], "missing": B.missing_tools(),
            "studio": B.has_studio(_cfg().get("image") or "farocast-studio:1") if not B.missing_tools() else False,
            "voice": (_cfg().get("voice") or {}).get("engine") or "piper", "studio_command": f"{B.CMD} studio", "now": _now()}


def _now() -> Dict[str, Any]:
    b = _NOW["video"]
    return {"path": b.relative_to(_root()).as_posix() if b else None, "step": _NOW["step"], "log": _NOW["log"][-12:], "error": _NOW["error"]}


@router.get("/api/videos/one")
def one(path: str) -> Dict[str, Any]:
    base = _base(path)
    plan = B.read_plan(base)
    fails, warns = B.check(base) if plan else ([], [])
    return {**_brief(base), "script": B.files(base)["script"].read_text(encoding="utf-8"), "plan": plan,
            "plan_text": B.files(base)["plan"].read_text(encoding="utf-8") if plan else "", "problems": fails, "notes": warns,
            "report": _report(base), "now": _now()}


class NewVideo(BaseModel):
    project: str          # a folder in the content folder
    name: str


@router.post("/api/videos")
def new(v: NewVideo) -> Dict[str, Any]:
    slug = re.sub(r"[^a-z0-9]+", "-", v.name.lower()).strip("-")
    base = (_root() / v.project / "videos" / slug).resolve()
    if not slug or _root() not in base.parents:
        raise HTTPException(400, "Give the video a name with letters or numbers.")
    if base.exists():
        raise HTTPException(409, "A video with that name is already there.")
    B.sample(base)
    return _brief(base)


class Where(BaseModel):
    path: str


class PlanText(Where):
    text: str


@router.put("/api/videos/plan")
def save_plan(v: PlanText) -> Dict[str, Any]:
    """Your own edits to the plan. The approval goes, because the plan is no longer the one you approved."""
    base = _base(v.path)
    try:
        plan = yaml.safe_load(v.text)
        assert isinstance(plan, dict) and isinstance(plan.get("scenes"), list)
    except (yaml.YAMLError, AssertionError) as exc:
        raise HTTPException(400, f"The plan is not valid YAML with scenes: {str(exc)[:200]}")
    B.write_plan(base, plan)
    return one(v.path)


def _run(base: pathlib.Path, what: str, work) -> None:
    if not _LOCK.acquire(blocking=False):
        raise HTTPException(409, "Another video is being worked on. Wait until it is finished.")
    _NOW.update(video=base, step=what, log=[], error=None)

    def log(line: str) -> None:
        _NOW["log"].append(line)
        if line.startswith("step: "):
            _NOW["step"] = line[6:]
            activity.emit("video.step", f"{base.name}: {line[6:]}", level="debug")

    def go() -> None:
        activity.emit("video.start", f"{base.name}: {what} started")
        try:
            with heavy.gate(_app().cfg(), f"video {base.name}", log):
                done = work(log)
            activity.emit("video.done", f"{base.name}: {what} finished", detail=str(done or ""))
        except (B.BuildError, V.VoiceError, RuntimeError, OSError) as exc:
            _NOW["error"] = str(exc)
            activity.emit("video.error", f"{base.name}: {what} stopped", detail=str(exc)[:500], level="error")
        finally:
            _NOW.update(video=None, step=None)
            _LOCK.release()

    threading.Thread(target=go, daemon=True).start()


@router.post("/api/videos/plan")
def make_plan(v: Where) -> Dict[str, Any]:
    base, cfg = _base(v.path), _cfg()

    def work(log):
        log("asking the model which actions go with each sentence")
        r = B.make_plan(base, lambda s, u: chat_json("video_plan", s, u, max_tokens=int(cfg.get("plan_tokens") or 4000)),
                        int(cfg.get("rounds") or 3))
        return f"{len(r['problems'])} problems, planned by {r['model']}"

    _run(base, "plan", work)
    return _now()


@router.post("/api/videos/approve")
def approve(v: Where) -> Dict[str, Any]:
    try:
        B.approve(_base(v.path), "you, in Studio")
    except B.BuildError as exc:
        raise HTTPException(400, str(exc))
    return one(v.path)


class BuildFrom(Where):
    start: str = "voice"


@router.post("/api/videos/build")
def build(v: BuildFrom) -> Dict[str, Any]:
    base = _base(v.path)
    if v.start not in B.STEPS:
        raise HTTPException(400, f"Start from one of {', '.join(B.STEPS)}.")
    if not B.approved(base, B.read_plan(base)):
        raise HTTPException(400, "Read the plan and approve it first.")
    _run(base, "build", lambda log: f"{B.build(base, _cfg(), v.start, log).get('seconds')} s")
    return _now()


@router.get("/api/videos/file")
def video_file(path: str, beat: Optional[int] = None) -> FileResponse:
    """The finished MP4, or the picture of one beat."""
    f = B.files(_base(path))
    p = f["video"] if beat is None else f["build"] / "frames" / f"beat{beat:02d}.jpg"
    if not p.is_file():
        raise HTTPException(404, "Not made yet.")
    return FileResponse(p)

