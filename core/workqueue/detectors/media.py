"""Video folders (video.enabled) and the clip log (clips.enabled)."""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import sys
from collections import defaultdict
from typing import Any, Dict, Iterable, List

from workqueue.core import Ctx, Item, detector, iso


# ---------- demo videos (core/video) ----------

def _video_stage(base: pathlib.Path) -> str:
    from video import build as B
    plan = B.read_plan(base)
    if not plan:
        return "script"
    if not B.approved(base, plan):
        return "plan"
    f = B.files(base)
    if not f["video"].exists():
        return "approved"
    rp = f["build"] / "report.json"
    report = json.loads(rp.read_text()) if rp.exists() else None
    if not report or report.get("of") != B.fingerprint(base, plan):
        return "approved"
    return "problems" if report.get("problems") else "done"


def _busy_video():
    mod = sys.modules.get("studio_api.video")  # a build running in this process right now
    return getattr(mod, "_NOW", {}).get("video") if mod else None


@detector("video.no_plan", "video.plan_unapproved", "video.not_built", "video.build_problems")
def videos(ctx: Ctx) -> Iterable[Item]:
    if not ctx.root or not ctx.on("video"):
        return
    glob = (ctx.cfg.get("video") or {}).get("folder_glob") or "**/videos/*/script.md"
    busy = _busy_video()
    for script in sorted(ctx.root.glob(glob)):
        base = script.parent
        if ".farocast" in "".join(base.parts) or base == busy:
            continue
        rel, project = base.relative_to(ctx.root).as_posix(), base.relative_to(ctx.root).parts[0]
        stage = _video_stage(base)
        href = f"/studio/videos?path={rel}"
        mk = lambda kind, title, why, nxt, owner, pri=2: Item(kind, rel, title, why, nxt, owner, project=project,  # noqa: E731
                                                              priority=pri, href=href, since=iso(dt.datetime.fromtimestamp(script.stat().st_mtime, dt.timezone.utc)))
        if stage == "script":
            yield mk("video.no_plan", f"Plan the video {base.name}", "It has a script but no plan.",
                     "Make the plan (Video, Plan): the model chooses what each sentence shows.", "agent")
        elif stage == "plan":
            yield mk("video.plan_unapproved", f"Approve the plan of the video {base.name}", "The plan is made and not approved.",
                     "Read the plan in Video and approve it or change it.", "you")
        elif stage == "approved":
            yield mk("video.not_built", f"Build the video {base.name}", "The plan is approved and no film matches it yet.",
                     "Build it (Video, Build); one heavy job at a time.", "agent")
        elif stage == "problems":
            yield mk("video.build_problems", f"Fix the video {base.name}", "The last build reported problems.",
                     "Read the build report, fix the plan or the script, and build again.", "agent", 1)


@detector("video.build_error")
def video_errors(ctx: Ctx) -> Iterable[Item]:
    if not ctx.on("video"):
        return
    from agent import activity
    last: Dict[str, Dict[str, Any]] = {}
    for r in reversed(activity.recent(limit=int(ctx.conf.get("activity_rows", 3000)))):  # oldest first
        if r.get("kind") in ("video.error", "video.done"):
            name = str(r.get("title") or "").split(":", 1)[0]
            last[name] = r
    for name, r in last.items():
        if r["kind"] == "video.error":
            yield Item("video.build_error", name, f"The video {name} stopped", str(r.get("detail") or r.get("title"))[:300],
                       "Read the error in Logs, fix the cause, and run the step again.", "agent", priority=1,
                       since=r.get("at"), href="/studio/videos", fp=str(r.get("at")))


# ---------- the clip log ----------

def _film_found(ctx: Ctx, rel: str, roots: List[pathlib.Path]) -> bool:
    for base in roots:
        at = base / rel
        if any(f.is_file() for f in (at, at / "clip.mp4", at / "section.mp4", at.with_name(at.name + ".mp4"))):
            return True
    return False


@detector("clip.permission", "clip.held", "clip.not_cut", "clip.film_missing", "clip.no_cover", "clip.no_subtitles",
          "clip.to_check", "clip.unposted")
def clips(ctx: Ctx) -> Iterable[Item]:
    if not ctx.on("clips"):
        return
    from db.clips import Clip, ClipPosting
    with ctx.sf() as s:
        rows = s.query(Clip).all()
        posted = {r[0] for r in s.query(ClipPosting.clip_id).filter(ClipPosting.status == "posted")}
    if not rows:
        return
    by: Dict[str, Dict[str, List[Clip]]] = defaultdict(lambda: defaultdict(list))
    for c in rows:
        show = c.show or "Clips without a show"
        if c.permission == "open":
            by["clip.permission"][show].append(c)
        elif c.permission == "held":
            by["clip.held"][show].append(c)
        if c.permission == "no":
            continue
        if not c.film:
            by["clip.not_cut"][show].append(c)
        lang = (c.language or "").strip().lower()
        if lang and lang != "english" and not c.english_subtitles:
            by["clip.no_subtitles"][show].append(c)
        if c.permission == "yes":
            if not c.cover:
                by["clip.no_cover"][show].append(c)
            if (c.to_check or "").strip():
                by["clip.to_check"][show].append(c)
            elif c.film and c.cover and c.id not in posted:
                by["clip.unposted"][show].append(c)
    words = {
        "clip.permission": ("Decide on {n} clips of {show}", "Nobody has said yet whether they may be posted.",
                            "Watch them in Video, Clips and set yes, no or held, with the condition.", "you", 2),
        "clip.held": ("{n} held clips of {show}", "They are held until a condition is met.",
                      "Check each condition (shown in Clips); set yes or no once it is met.", "you", 3),
        "clip.not_cut": ("Cut {n} clips of {show}", "They are in the clip log with no film recorded.",
                         "Cut each film from the recording (whole words, a second of room after the last one).", "agent", 2),
        "clip.no_subtitles": ("English subtitles for {n} clips of {show}", "Not in English and no English subtitles recorded.",
                              "Make the English subtitles of each.", "agent", 2),
        "clip.no_cover": ("Covers for {n} clips of {show}", "They may be posted but have no cover.",
                          "Make the cover of each.", "agent", 2),
        "clip.to_check": ("Check {n} clips of {show}", "They may be posted, but each has a note of what to check first.",
                          "Work through the notes in Clips; the ones that ask you go to you.", "agent_then_you", 2),
        "clip.unposted": ("Schedule {n} clips of {show}", "They may be posted, have a film and a cover, and are posted nowhere.",
                          "Schedule them one by one on each platform (uploads private first), then log each posting.",
                          "agent_then_you", 2),
    }
    for kind, shows in by.items():
        title, why, nxt, owner, pri = words[kind]
        for show, cs in sorted(shows.items()):
            extra = ""
            if kind == "clip.held":
                conds = list(dict.fromkeys(c.condition for c in cs if c.condition))[:2]
                extra = (" Conditions: " + "; ".join(conds)) if conds else ""
            yield Item(kind, show, title.format(n=len(cs), show=show), why + extra, nxt, owner, priority=pri, count=len(cs),
                       href="/studio/clips", detail={"clips": [c.clip_id for c in cs][:50]})
    # films recorded but not reachable from here (often the drive is not attached); a sample keeps it light
    roots = [r for r in [ctx.root, *[pathlib.Path(x).expanduser() for x in (ctx.cfg.get("clips") or {}).get("film_roots") or []]] if r]
    with_film = [c for c in rows if c.film and c.permission != "no"]
    sample = with_film[: int(ctx.conf.get("film_sample", 20))]
    missing = [c for c in sample if not _film_found(ctx, c.film, roots)]
    if missing:
        yield Item("clip.film_missing", "sample", f"{len(missing)} of {len(sample)} clip films checked are not found",
                   f"{len(with_film)} clips have a film recorded; none of the places tried holds the checked ones "
                   f"({', '.join(str(r) for r in roots) or 'no folder set'}).",
                   "Attach the drive, or add the folder that holds the films to clips.film_roots in the settings.", "you",
                   priority=2, count=len(missing), href="/studio/settings", detail={"example": missing[0].film})


@detector("clip.readings_due")
def clip_readings(ctx: Ctx) -> Iterable[Item]:
    if not ctx.on("clips"):
        return
    from studio_api import clips as C
    with ctx.sf() as s:
        due = C.due(s, ctx.now)
    by = defaultdict(list)
    for d in due:
        by[d["platform"]].append(d)
    for plat, ds in by.items():
        yield Item("clip.readings_due", plat, f"Read the numbers of {len(ds)} clip posting{'s' if len(ds) != 1 else ''} on {plat}",
                   "Their day " + ", ".join(sorted({str(d['slot']) for d in ds})) + " readings are due.",
                   "Read each posting's numbers and enter them in Clips (or import the platform's file).", "agent",
                   platform=plat, priority=2, count=len(ds), href="/studio/clips")
