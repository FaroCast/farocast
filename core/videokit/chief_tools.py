"""The video producer's tools in the chief's catalogue (core/chief/tools.py adds them with `tools()`).

Every tool works in a producer job folder (<data folder>/producer/jobs/<job>) and only on this computer: nothing is posted
or uploaded. Renders run as a child process at low priority (`python -m videokit`), one heavy job at a time (agent.heavy),
so Studio stays quick and the browser of the render never touches yours.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
from typing import Any, Dict, List, Literal, Optional

from pydantic import Field

from chief.tools import Ctx, Tool, ToolResult, _Args

HERE = pathlib.Path(__file__).resolve().parent
TEMPLATES = Literal["thumbnail", "short_cover", "post_wide", "post_tall", "article", "quote"]
MOTION = Literal["title", "lower_third", "jargon", "source", "diagram", "closing"]


def _cli(c: Ctx, args: List[str], what: str, heavy: bool = True, timeout: float = 3600, report: bool = False) -> Dict[str, Any]:
    """Run `python -m videokit ...` and read its one JSON answer. With `report`, a check that found problems is an answer,
    not a failure; only a check that could not run raises."""
    from agent.heavy import gate
    cmd = [sys.executable, "-m", "videokit", *args]
    import contextlib
    with (gate(c.cfg, what) if heavy else contextlib.nullcontext()):
        r = subprocess.run(cmd, cwd=str(HERE.parent), capture_output=True, text=True, timeout=timeout)
    try:
        out = json.loads(r.stdout or "{}")
    except ValueError:
        out = {"ok": False, "error": (r.stderr or r.stdout or "no answer").strip()[-600:]}
    if not out.get("ok") and not (report and "problems" in out and "error" not in out):
        raise RuntimeError(out.get("error") or (r.stderr or "").strip()[-600:] or f"{what} failed")
    return out


def _job_dir(c: Ctx, job: str) -> pathlib.Path:
    from videokit import jobs as J
    return J.job(c.cfg, job)


def _files(d: pathlib.Path, rels: List[Optional[str]]) -> List[str]:
    return [str(d / x) for x in rels if x and (d / x).exists()]


# ---------- find ----------

class FindArgs(_Args):
    what: str = Field(min_length=2, max_length=200)   # "lesson 0.2", "download ubuntu", a script's title


def video_find(c: Ctx, a: FindArgs) -> ToolResult:
    from videokit import brief
    got = brief.find(c.cfg, a.what)
    return ToolResult(ok=True, result=got | {"files": [got["file"]]})


# ---------- assets ----------

class AssetArgs(_Args):
    job: str = Field(min_length=2, max_length=80)
    query: str = Field(min_length=2, max_length=120)
    kinds: List[Literal["photo", "video"]] = ["photo", "video"]
    count: int = Field(4, ge=1, le=12)
    own_photos: bool = False                           # also the writer's own photos (of him alone); off for other people's videos


def _empty_code(errors: Dict[str, Any]) -> str:
    """Nothing taken: a throttled service is a wait (quota_hit), not a search to repeat in other words (run 0b0562b2 asked
    Openverse four more times while it answered 429)."""
    from chief import doctor
    said = " ".join(str(v) for v in errors.values())
    return "quota_hit" if errors and doctor.classify(said) == "quota_hit" else "nothing_found"


def video_assets(c: Ctx, a: AssetArgs) -> ToolResult:
    from videokit import assets as A, brief
    if brief._lesson_number(a.query) or not [w for w in A.words(a.query) if w not in ("lesson", "video", "broll", "roll", "cover")]:
        info = brief.find(c.cfg, a.query)   # a lesson or video was named: search with its own words
        a = a.model_copy(update={"query": info["queries"][0]})
    srcs = [s for s in ("library", "own", "openverse", "wikimedia", "pexels", "pixabay") if a.own_photos or s != "own"]
    got = _cli(c, ["assets", a.job, a.query, "--kinds", ",".join(a.kinds), "-n", str(a.count), "--sources", ",".join(srcs)], "finding pictures", heavy=False)
    d = _job_dir(c, a.job)
    files = _files(d, [e.get("file") for e in got.get("taken") or []])
    left = ", ".join(f"{k} {v}" for k, v in (got.get("left_out") or {}).items())
    return ToolResult(ok=bool(files), result={"job": a.job, "folder": str(d), "files": files, "credits": str(d / "credits.md"),
                                              "summary": f"Took {len(files)} pictures or clips for '{a.query}' into {d.name}/assets, each credited in credits.md"
                                              + (f"; left out: {left}" if left else "") + "."},
                      error_code=None if files else _empty_code(got.get("errors") or {}),
                      detail="" if files else f"nothing with a clear licence for '{a.query}'" + "".join(f"; {k}: {v}" for k, v in (got.get("errors") or {}).items()))


# ---------- designs ----------

class DesignArgs(_Args):
    job: str = Field(min_length=2, max_length=80)
    template: TEMPLATES = "thumbnail"
    title: str = Field(min_length=2, max_length=140)
    line: str = Field("", max_length=200)
    kicker: str = Field("", max_length=60)
    image: str = Field("", max_length=300)             # an asset of the job (P01 or assets/...), or "" for the plain ground
    urdu: str = Field("", max_length=300)              # a quote card's Urdu; its English goes in title


def video_design(c: Ctx, a: DesignArgs) -> ToolResult:
    got = _cli(c, ["design", a.job, a.template, "--title", a.title, "--line", a.line, "--kicker", a.kicker, "--image", a.image, "--urdu", a.urdu],
               "a design")
    d = _job_dir(c, a.job)
    files = _files(d, [got.get("file")])
    probs = got.get("problems") or []
    return ToolResult(ok=not probs, result={"job": a.job, "files": files, "problems": probs,
                                            "summary": f"{a.template} rendered: {files[0] if files else '?'}" + (f"; problems: {'; '.join(probs)}" if probs else "; text fits, contrast passes")},
                      error_code="design_problems" if probs else None, detail="; ".join(probs))


class CoversArgs(_Args):
    job: str = Field(min_length=2, max_length=80)
    title: str = Field(min_length=2, max_length=140)
    line: str = Field("", max_length=200)
    kicker: str = Field("", max_length=60)
    image: str = Field("", max_length=300)


def video_covers(c: Ctx, a: CoversArgs) -> ToolResult:
    from videokit import jobs as J
    about = ((J.read_json(_job_dir(c, a.job) / "job.json", {}) or {}).get("steps") or {}).get("about") or {}
    if about and (not a.title or a.title.lower() == str(about.get("title", "")).lower()):  # the video's own line and picture
        a = a.model_copy(update={"line": a.line or about.get("line") or "", "kicker": a.kicker or about.get("kicker") or "",
                                 "image": a.image or about.get("cover_image") or ""})
    got = _cli(c, ["covers", a.job, "--title", a.title, "--line", a.line, "--kicker", a.kicker, "--image", a.image], "covers")
    d = _job_dir(c, a.job)
    made = got.get("made") or []
    files = _files(d, [m.get("file") for m in made])
    probs = [f"{m.get('template')}: {p}" for m in made for p in m.get("problems") or []] + [f"{k}: {v}" for k, v in (got.get("failed") or {}).items()]
    return ToolResult(ok=bool(files) and not probs, result={"job": a.job, "files": files, "problems": probs,
                                                            "summary": f"{len(files)} covers in {d.name}/designs (thumbnail, short cover, post images)" + (f"; problems: {'; '.join(probs)}" if probs else "")},
                      error_code="design_problems" if probs else None, detail="; ".join(probs))


# ---------- motion ----------

class MotionArgs(_Args):
    job: str = Field(min_length=2, max_length=80)
    kind: MOTION
    title: str = Field("", max_length=160)
    line: str = Field("", max_length=200)
    kicker: str = Field("", max_length=60)
    term: str = Field("", max_length=60)
    meaning: str = Field("", max_length=120)
    name: str = Field("", max_length=80)
    role: str = Field("", max_length=120)
    steps: List[str] = []
    quote: str = Field("", max_length=400)
    by: str = Field("", max_length=120)
    text: str = Field("", max_length=200)
    value: Optional[float] = None
    unit: str = Field("", max_length=40)
    source_kind: Optional[Literal["quote", "person", "figure", "chart", "event"]] = None
    source: str = Field("", max_length=200)            # who and where, for a source slide
    url: str = Field("", max_length=400)
    read: str = Field("", max_length=40)               # the day the source was read
    shape: Literal["wide", "upright"] = "wide"
    slide: str = Field("", max_length=60)              # the lesson slide it stands for, so the cut shows it on that line


def video_motion(c: Ctx, a: MotionArgs) -> ToolResult:
    spec = {k: v for k, v in a.model_dump().items() if k not in ("job", "kind", "source_kind") and v not in ("", None, [])}
    if a.kind == "source":
        spec["kind"] = a.source_kind or ""
    got = _cli(c, ["motion", a.job, a.kind, "--spec", json.dumps(spec, ensure_ascii=False)], "a motion graphic")
    d = _job_dir(c, a.job)
    files = _files(d, [got.get("file"), got.get("preview"), got.get("look_frame")])
    probs = got.get("problems") or []
    return ToolResult(ok=not probs, result={"job": a.job, "files": files, "problems": probs,
                                            "summary": f"{a.kind} made ({got.get('seconds')} s): {got.get('file')}" + (f"; problems: {'; '.join(probs)}" if probs else "; it plays")},
                      error_code="motion_problems" if probs else None, detail="; ".join(probs))


# ---------- the cut ----------

class BuildArgs(_Args):
    job: str = Field(min_length=2, max_length=80)
    source: str = Field("", max_length=400)            # a lesson .yaml or narration .md (full path), or "" for the job's screenplay
    mood: str = Field("", max_length=20)
    voice: str = Field("", max_length=400)             # the voice track, if there is one already
    seconds: float = Field(0, ge=0, le=7200)           # only the first whole sentences up to this length (0: all)


def video_build(c: Ctx, a: BuildArgs) -> ToolResult:
    args = ["build", a.job, a.source or "screenplay.json"] + (["--mood", a.mood] if a.mood else []) + (["--voice", a.voice] if a.voice else []) \
        + (["--seconds", str(a.seconds)] if a.seconds else [])
    got = _cli(c, args, "a video cut")
    d = _job_dir(c, a.job)
    files = _files(d, [got.get("film"), got.get("subtitles"), got.get("screenplay"), got.get("frames"), "credits.md"])
    probs = got.get("problems") or []
    return ToolResult(ok=not probs, result={"job": a.job, "files": files, "problems": probs, "film": files[0] if files else None,
                                            "summary": f"Cut of {got.get('seconds')} s with {got.get('rows')} lines, music '{(got.get('music') or {}).get('title')}'"
                                            + (f"; {got['note']}" if got.get("note") else "") + (f"; problems: {'; '.join(probs)}" if probs else "; it plays")},
                      error_code="cut_problems" if probs else None, detail="; ".join(probs))


# ---------- everything for one video ----------

class PackageArgs(_Args):
    what: str = Field(min_length=2, max_length=200)   # the lesson or video, in words: "lesson 0.2"
    parts: List[Literal["covers", "broll", "motion"]] = ["covers", "broll", "motion"]
    seconds: float = Field(0, ge=0, le=7200)           # a shorter B-roll cut for a first look (0: the whole video)


def video_package(c: Ctx, a: PackageArgs) -> ToolResult:
    """The producer's round for one video: find it, find pictures for its main words, make the covers, the title card and
    the jargon boxes, and cut the B-roll against what is said. Everything lands in one job folder."""
    from videokit import brief
    info = brief.find(c.cfg, a.what)
    job, files, notes = info["job"], [], []
    lesson = info["kind"] == "lesson"
    for q in info["queries"][:3]:
        try:
            r = video_assets(c, AssetArgs(job=job, query=q, count=3, own_photos=not lesson))
            files += r.result["files"]
            if not r.ok and any(w in r.detail for w in ("429", "throttled", "too busy")):
                notes.append(f"picture services are busy or throttled now, searched once: {r.detail[:200]}")
                break
        except Exception as exc:  # one query without pictures does not stop the round
            notes.append(f"pictures for '{q}': {exc}")
    d = _job_dir(c, job)
    from videokit import assets as A, jobs as J
    for p in info.get("pictures") or []:  # the lesson's own screenshots and concept maps come first
        try:
            e = A.take(c.cfg, d, {"source": "own", "id": f"course-{J.slug(p['slide'], 4)}", "kind": "photo", "title": p["title"], "file_path": p["file"],
                                  "licence": "own", "author": info.get("series") or "own course material"}, used_for=f"slide {p['slide']}")
            files.append(str(d / e["file"]))
        except Exception as exc:
            notes.append(f"course picture {p['slide']}: {exc}")
    pics = [e for e in J.credits(d) if e.get("kind") == "photo" and e.get("licence") != "own"] or [e for e in J.credits(d) if e.get("kind") == "photo"]
    want = A.words(info["title"] + " " + info["line"])
    cover_pic = max(pics, key=lambda e: A.topic({"title": e.get("title") or ""}, want))["id"] if pics else ""
    J.note_step(d, "about", title=info["title"], line=info["line"], kicker=info["series"] or info["kicker"], file=info["file"], cover_image=cover_pic)
    if "covers" in a.parts:
        r = video_covers(c, CoversArgs(job=job, title=info["title"], line=info["line"], kicker=info["series"] or info["kicker"], image=cover_pic))
        files += r.result["files"]
        if r.result["problems"]:
            notes.append("covers: " + "; ".join(r.result["problems"]))
    if "motion" in a.parts or "broll" in a.parts:
        r = video_motion(c, MotionArgs(job=job, kind="title", title=info["title"], line=info["line"], kicker=info["kicker"] or info["series"]))
        files += r.result["files"]
        for k in info.get("keys") or []:  # the lesson's key lines: a jargon box where one defines a term, else a card
            try:
                jg = brief.jargon(k["text"])
                r = video_motion(c, MotionArgs(job=job, kind="jargon", slide=k["slide"], **jg) if jg
                                 else MotionArgs(job=job, kind="title", title=k["text"], line=k["small"], slide=k["slide"]))
                files += r.result["files"]
            except Exception as exc:
                notes.append(f"key line {k['slide']}: {exc}")
    if "broll" in a.parts:
        r = video_build(c, BuildArgs(job=job, source=info["file"], seconds=a.seconds))
        files += r.result["files"]
        if r.result["problems"]:
            notes.append("cut: " + "; ".join(r.result["problems"]))
    films = [f for f in files if f.endswith((".mp4", ".mov"))]
    pngs = [f for f in files if f.endswith(".png")]
    # busy picture services are a note, not a failure, when every part asked for was made
    made = ("covers" not in a.parts or any("/designs/" in f for f in files)) and ("broll" not in a.parts or any(f.endswith("-cut.mp4") for f in files))
    faults = [n for n in notes if not n.startswith("picture services are busy")]
    return ToolResult(ok=made and not faults, result={"job": job, "folder": str(d), "files": files, "credits": str(d / "credits.md"),
                                            "summary": (f"Done for {info['title']}: " + ", ".join(x for x in (
                                                "the covers (designs/)" if "covers" in a.parts else "", "the B-roll cut (edit/)" if "broll" in a.parts else "",
                                                "the motion graphics (motion/)") if x) + f", {len(pngs)} pictures and covers and {len(films)} films in {d}, "
                                                "every film plays, credits in credits.md; nothing more needs making for this request"
                                                + (f". Notes: {'; '.join(notes)}" if notes else ""))},
                      error_code=None if made and not faults else "package_partial", detail="; ".join(faults))


# ---------- audio and branding (videokit/finish.py) ----------

def media_file(c: Ctx, path: str) -> pathlib.Path:
    """A file inside the content folder or Farocast's data folder (producer jobs, chief runs); a relative path is read
    against the content folder. Nothing outside them is opened."""
    import cf_config
    p = pathlib.Path(path).expanduser()
    if not p.is_absolute() and c.root:
        p = c.root / p
    p = p.resolve()
    inside = [pathlib.Path(cf_config.cf_home()).resolve()] + ([c.root.resolve()] if c.root else [])
    if not any(base == p or base in p.parents for base in inside):
        raise ValueError("choose a file inside the content folder or one Farocast made")
    if not p.is_file():
        raise ValueError(f"there is no file {path}")
    return p


class AudioArgs(_Args):
    path: str = Field(min_length=2, max_length=600)


class CleanArgs(AudioArgs):
    target_lufs: float = Field(-14.0, ge=-30, le=-8)
    max_pause: float = Field(1.2, ge=0.3, le=10)     # a longer pause is cut down to this; shorter ones stay as they are


def audio_measure(c: Ctx, a: AudioArgs) -> ToolResult:
    from videokit import finish as F
    got = F.measure(media_file(c, a.path))
    return ToolResult(ok=True, result=got | {"summary": f"{pathlib.Path(got['file']).name}: {got['seconds']} s, {got['lufs']} LUFS, peak {got['peak']} dBTP, "
                                                        f"{got['long_pauses']} pauses over 1.2 s ({got['pause_seconds']} s in all)."})


def audio_clean(c: Ctx, a: CleanArgs) -> ToolResult:
    from agent.heavy import gate
    from videokit import finish as F
    src = media_file(c, a.path)
    with gate(c.cfg, "audio clean"):
        got = F.clean(src, c.folder, target=a.target_lufs, max_pause=a.max_pause)
    b, f = got["before"], got["after"]
    said = (f"{pathlib.Path(got['file']).name}: {b['lufs']} to {f['lufs']} LUFS, peak {f['peak']} dBTP"
            + ("; the picture and its timing are unchanged" if got["video"] else f"; {b['seconds']} s to {f['seconds']} s, {b['long_pauses']} pauses over {a.max_pause} s cut down to {a.max_pause} s")
            + ("." if got["on_target"] else f". Not on the target of {a.target_lufs} LUFS; listen before using it."))
    return ToolResult(ok=got["on_target"], result=got | {"files": [got["file"]], "summary": said},
                      error_code=None if got["on_target"] else "off_target", detail="" if got["on_target"] else said)


def brand_kit(c: Ctx, a: _Args) -> ToolResult:
    from videokit import finish as F
    k = F.brand_kit(c.cfg)
    notes = k["faint"] + k["missing"] + [f"no {u} is set (producer brand settings)" for u in k["unset"]]
    return ToolResult(ok=True, result=k | {"summary": f"Brand {k['name'] or '(no name)'}: text {k['colours']['text']} on {', '.join(k['colours']['ground'])}, accent "
                                                      f"{k['colours']['accent']}, fonts {k['fonts']['head_family']} and {k['fonts']['body_family']}."
                                                      + (" To look at: " + "; ".join(notes) + "." if notes else " Nothing is missing.")})


class BrandCheckArgs(_Args):
    path: str = Field(min_length=2, max_length=600)
    format: Literal["", "thumbnail", "short_cover", "post_wide", "post_tall", "article", "quote"] = ""


def brand_check(c: Ctx, a: BrandCheckArgs) -> ToolResult:
    from videokit import finish as F
    got = F.brand_check(c.cfg, media_file(c, a.path), a.format)
    said = f"{pathlib.Path(got['file']).name}: {got['size'][0]}x{got['size'][1]}" + (f" ({got['format']})" if got["format"] else "") + \
        f", {got['brand_share']:.0%} in the brand's colours" + (". " + "; ".join(got["problems"]) + "." if got["problems"] else ", fits.")
    return ToolResult(ok=True, result=got | {"summary": said})


# ---------- checks: the plan before the render, the finished film, its sound and music ----------

class PlanArgs(_Args):
    plan: str = Field(min_length=2, max_length=600)    # the film plan JSON (whole frames)


class QaArgs(_Args):
    film: str = Field(min_length=2, max_length=600)
    plan: str = Field("", max_length=600)
    srt: str = Field("", max_length=600)
    words: str = Field("", max_length=600)            # the word times of the finished voice (Whisper JSON)
    ocr: bool = True
    allow: str = Field("", max_length=400)            # web addresses the film may show, comma separated
    host: str = Field("", max_length=20)              # the host of this version: rumble, vimeo, substack get the end-box check


class SoundArgs(_Args):
    path: str = Field(min_length=2, max_length=600)
    plan: str = Field("", max_length=600)             # the plan, for level jumps and breaths at its cuts
    raw: bool = False                                 # a raw recording: the noise floor counts too


class RepairArgs(_Args):
    path: str = Field(min_length=2, max_length=600)
    fix: List[Literal["dropouts", "declip", "declick", "denoise", "ride"]] = ["dropouts", "declip", "declick"]


class MusicArgs(_Args):
    mood: str = Field("", max_length=20)
    text: str = Field("", max_length=600)             # a script or transcript file; the mood comes from its words
    theme: str = Field("", max_length=40)             # a fixed theme by kind of episode
    seconds: float = Field(60, ge=5, le=7200)


def _said(kind: str, got: Dict[str, Any], n: int = 6) -> str:
    probs = got.get("problems") or []
    return f"{kind}: " + ("passed" if not probs else f"{len(probs)} problems: " + "; ".join(
        (p if isinstance(p, str) else f"{p.get('at')} s {p.get('what')} (fix: {p.get('fix')})") for p in probs[:n]) + (" ..." if len(probs) > n else ""))


def video_plan_check(c: Ctx, a: PlanArgs) -> ToolResult:
    got = _cli(c, ["plan", str(media_file(c, a.plan))], "a plan check", heavy=False, report=True)
    said = _said("Plan", got) + (f"; to cover: {'; '.join(got['flags'][:4])}" if got.get("flags") else "")
    return ToolResult(ok=not got.get("problems"), result=got | {"summary": said}, error_code="plan_problems" if got.get("problems") else None,
                      detail=said)


def video_qa(c: Ctx, a: QaArgs) -> ToolResult:
    film = media_file(c, a.film)
    out = c.folder / f"qa-{film.stem}"
    args = ["qa", str(film), "--out", str(out)] + (["--ocr"] if a.ocr else []) + (["--allow", a.allow] if a.allow else []) \
        + [x for k, v in (("--plan", a.plan), ("--srt", a.srt), ("--words", a.words)) if v for x in (k, str(media_file(c, v)))] \
        + (["--host", a.host] if a.host else [])
    got = _cli(c, args, "a film check", report=True)
    said = _said("Film check", got, 8) + f". Report: {out / 'report.json'}. A second check by another agent, who did not make the film, comes before the writer sees it."
    return ToolResult(ok=bool(got.get("ok")), result=got | {"files": [str(out / "report.json")], "summary": said},
                      error_code=None if got.get("ok") else "qa_problems", detail="" if got.get("ok") else said)


def audio_check(c: Ctx, a: SoundArgs) -> ToolResult:
    src = media_file(c, a.path)
    out = c.folder / f"sound-{src.stem}"
    got = _cli(c, ["sound", str(src), "--out", str(out)] + (["--plan", str(media_file(c, a.plan))] if a.plan else []) + (["--raw"] if a.raw else []),
               "a sound check", report=True)
    said = _said("Sound check", got, 8) + f". Clips of each fault: {out / 'clips'}."
    return ToolResult(ok=bool(got.get("ok")), result=got | {"files": [str(out / "sound-report.json")], "summary": said},
                      error_code=None if got.get("ok") else "sound_problems", detail="" if got.get("ok") else said)


def audio_repair(c: Ctx, a: RepairArgs) -> ToolResult:
    src = media_file(c, a.path)
    dst = c.folder / f"{src.stem}-repaired{src.suffix}"
    got = _cli(c, ["repair", str(src), "--out", str(dst), "--fix", ",".join(a.fix)], "a sound repair")
    said = f"{dst.name}: {', '.join(a.fix)} applied, the original kept" + (f"; {got['note']} ({got['lost_sound_at']})" if got.get("note") else "")
    return ToolResult(ok=True, result=got | {"files": [str(dst)], "summary": said + ". Check it again with audio.check and listen."})


def music_pick(c: Ctx, a: MusicArgs) -> ToolResult:
    args = ["music", "pick", "--seconds", str(a.seconds)] + (["--mood", a.mood] if a.mood else []) + (["--theme", a.theme] if a.theme else []) \
        + (["--text", str(media_file(c, a.text))] if a.text else [])
    got = _cli(c, args, "a music choice", heavy=False)
    t = got.get("track") or got
    return ToolResult(ok=True, result=got | {"summary": f"Music: {t.get('title') or t.get('id')} ({got.get('mood') or got.get('theme')}); credit: {t.get('credit')}"})


def tools() -> List[Tool]:
    return [
        Tool("video.find", "find a lesson or video script by number or words (\"lesson 0.2\"): its file, title, what is said, words for pictures", "read",
             FindArgs, video_find, label="Find a video", gives=("file", "job", "title", "queries", "files")),
        Tool("video.assets", "search more pictures or clips for a video job, in words of what to show (\"server rack\", not a lesson name); "
             "video.package already makes the usual search", "local",
             AssetArgs, video_assets, label="Find pictures", gives=("files", "credits")),
        Tool("video.design", "make one cover, thumbnail, post image or quote card from a template, checked for fit and contrast", "local",
             DesignArgs, video_design, label="Make an image", gives=("files",)),
        Tool("video.covers", "make the thumbnail, the short cover and the post images of a video in one go; title and line are the video's own "
             "(from video.find), never made up", "local",
             CoversArgs, video_covers, label="Make the covers", gives=("files",)),
        Tool("video.motion", "make a motion graphic: title card, lower third, jargon box, source slide, diagram reveal or closing slide", "local",
             MotionArgs, video_motion, label="Make a motion graphic", gives=("files",)),
        Tool("video.build", "cut a video from a lesson, narration or screenplay: B-roll, motion, music, subtitles, closing slide", "local",
             BuildArgs, video_build, label="Cut the video", gives=("files", "film")),
        Tool("video.package", "the first choice when a lesson or video is named (\"cover and B-roll for lesson 0.2\"): in one step its own "
             "screenshots and maps, found pictures, the covers, title card, jargon boxes and the B-roll cut; parts limits what is made", "local",
             PackageArgs, video_package, label="Prepare a video", gives=("files", "job", "folder")),
        Tool("audio.measure", "measure a sound or video file: loudness (LUFS), peak and the long pauses", "read",
             AudioArgs, audio_measure, label="Measure the sound", gives=("lufs", "pauses")),
        Tool("audio.clean", "a new copy of a recording with no pause longer than max_pause and the loudness on target; a video keeps its picture "
             "and timing, only its loudness changes", "local", CleanArgs, audio_clean, label="Clean the sound", gives=("files",)),
        Tool("video.plan_check", "check a film plan before the render: whole frames, pictures tied to the words, short returns of the face, "
             "film and show excerpts, trims, end-screen boxes, the change log", "read", PlanArgs, video_plan_check, label="Check the plan",
             gives=("problems", "flags")),
        Tool("video.qa", "check a finished film: playback, flashes and short shots on frame strips, subtitles against the words, on-screen "
             "text by OCR, frame count and first frames against the plan, words at every cut, end boxes", "local", QaArgs, video_qa,
             label="Check the film", gives=("problems", "files")),
        Tool("audio.check", "the sound check of a recording or a film: clipping, dropouts, clicks, hum, noise, level jumps and breaths at cuts, "
             "loudness; a short clip and a fix for each fault", "local", SoundArgs, audio_check, label="Check the sound", gives=("problems", "files")),
        Tool("audio.repair", "a repaired copy of a recording (dropouts, declip, declick, denoise, ride); the original stays", "local",
             RepairArgs, audio_repair, label="Repair the sound", gives=("files",)),
        Tool("music.pick", "choose the music: a fixed theme by kind of episode, or the least used cleared track of the mood of what is said",
             "read", MusicArgs, music_pick, label="Choose the music", gives=("file", "credit")),
        Tool("brand.kit", "read the brand of the settings: colours, fonts, logo, and what is missing or too faint to read", "read",
             _Args, brand_kit, label="Read the brand", gives=("colours", "fonts")),
        Tool("brand.check", "check an image against the brand: its size for a format and how much is in the brand's colours", "read",
             BrandCheckArgs, brand_check, label="Check an image's brand", gives=("problems",)),
    ]
