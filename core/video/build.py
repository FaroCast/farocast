"""From a video folder to a finished MP4.

    my-video/
      script.md        what is said and what is shown (the format is in spec.py)
      notes.md         optional: facts about your project for the model, such as commands and ports
      project/         optional: the files the demo opens and runs; a copy goes into the studio
      plan.yaml        made by `plan`, approved by you
      my-video.mp4     the result
      .build/          voice, recording and the check report

Steps: plan, then your approval, then voice, record, join and verify. Editing the script or the plan removes the approval.

    farocast video plan FOLDER | check FOLDER | approve FOLDER | build FOLDER [--from voice|record|join|verify]
    farocast video new FOLDER | studio   (a sample to start from; the recording studio image, built once)
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml

from video import plan as planner
from video import spec, voice

HERE = pathlib.Path(__file__).parent
FPS, SR, XF = 30, 48000, 0.4
CMD = "farocast video"           # how the person calls this, for the messages
STEPS = ["voice", "record", "join", "verify"]
ERRORS = re.compile(r"command not found|No such file or directory|Traceback \(most recent|Permission denied|npm ERR!|^Error:|"
                    r"syntax error", re.I | re.M)


class BuildError(RuntimeError):
    """A step stopped; the message says why and what to do."""


# ---------- the folder ----------
def files(base: pathlib.Path) -> Dict[str, pathlib.Path]:
    return {"script": base / "script.md", "plan": base / "plan.yaml", "notes": base / "notes.md", "build": base / ".build",
            "video": base / f"{base.name}.mp4"}


def read_plan(base: pathlib.Path) -> Optional[Dict[str, Any]]:
    p = files(base)["plan"]
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else None


def write_plan(base: pathlib.Path, plan: Dict[str, Any]) -> None:
    files(base)["plan"].write_text(yaml.safe_dump(plan, sort_keys=False, allow_unicode=True, width=1000), encoding="utf-8")


def fingerprint(base: pathlib.Path, plan: Dict[str, Any]) -> str:
    """Changes when the script or anything in the plan (but the approval itself) changes."""
    body = {k: v for k, v in plan.items() if k != "approved"}
    return hashlib.sha256((files(base)["script"].read_text(encoding="utf-8") + json.dumps(body, sort_keys=True)).encode()).hexdigest()[:16]


def approved(base: pathlib.Path, plan: Optional[Dict[str, Any]]) -> bool:
    return bool(plan and (plan.get("approved") or {}).get("of") == fingerprint(base, plan))


def make_plan(base: pathlib.Path, ask: Optional[Callable[[str, str], Dict[str, Any]]], rounds: int = 3) -> Dict[str, Any]:
    """Copy the narration into a new plan and, with `ask`, let the model choose the actions."""
    f = files(base)
    if not f["script"].exists():
        raise BuildError(f"{f['script'].name} is missing in {base}")
    text = f["script"].read_text(encoding="utf-8")
    plan = spec.skeleton(text)
    if not plan["scenes"]:
        raise BuildError("the script has no scene with spoken lines. Start a scene with '## Name' and spoken lines with '> '.")
    old = read_plan(base) or {}
    for k in ("start", "folder", "setup"):
        if old.get(k):
            plan[k] = old[k]
    out = {"problems": [], "warnings": [], "model": ""}
    if ask:
        notes = f["notes"].read_text(encoding="utf-8").strip() if f["notes"].exists() else ""
        out = planner.fill(plan, text, base, ask, notes, rounds)
    write_plan(base, plan)
    return out


def check(base: pathlib.Path) -> Tuple[List[str], List[str]]:
    plan = read_plan(base)
    if not plan:
        return ["there is no plan yet"], []
    fails, warns = spec.check(plan, files(base)["script"].read_text(encoding="utf-8"), base)
    try:
        import cf_config
        vc = (cf_config.load().get("video") or {}).get("voice") or {}
    except Exception:                                                  # no settings file: the shipped list alone
        vc = {}
    if vc.get("engine") != "recorded":                                 # how the voice will say each word (pronounce.yaml)
        for k, sc in enumerate(plan.get("scenes") or [], 1):
            for j, b in enumerate(sc.get("beats") or [], 1):
                warns += [f"scene {k} beat {j}: {w}" for w in voice.pronounce_warnings(b.get("say", ""), vc.get("say_as"), vc.get("pronounce", True))]
    return fails, warns


def approve(base: pathlib.Path, who: str = "you") -> None:
    fails, _ = check(base)
    if fails:
        raise BuildError("the plan has problems: " + "; ".join(fails[:3]))
    plan = read_plan(base) or {}
    plan["approved"] = {"by": who, "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "of": fingerprint(base, plan)}
    write_plan(base, plan)


# ---------- tools ----------
def run(cmd: List[str], what: str, **kw) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode:
        tail = "\n".join((r.stderr or r.stdout).strip().splitlines()[-6:])
        raise BuildError(f"{what} stopped: {tail}")
    return r


def missing_tools() -> List[str]:
    need = {"ffmpeg": "install ffmpeg with your package manager", "ffprobe": "it comes with ffmpeg",
            "docker": "install Docker (https://docs.docker.com/get-docker/); the recording runs in a container"}
    return [f"{t} is not installed: {how}" for t, how in need.items() if not shutil.which(t)]


def duration(p: pathlib.Path) -> float:
    return voice.seconds(p)


def has_studio(image: str) -> bool:
    return subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0


def make_studio(image: str) -> None:
    r = subprocess.run(["docker", "build", "-t", image, str(HERE / "studio")])
    if r.returncode:
        raise BuildError("the studio image did not build; see the messages above")


# ---------- the steps ----------
def record(base: pathlib.Path, build: pathlib.Path, cfg: Dict[str, Any], log=print) -> None:
    image = cfg.get("image") or "farocast-studio:1"
    if not has_studio(image):
        raise BuildError(f"the recording studio is not built yet. Run: {CMD} studio (it downloads about 2 GB, once)")
    plan = read_plan(base) or {}
    name = "farocast-studio-" + re.sub(r"[^a-z0-9-]+", "-", base.name.lower())
    cmd = ["docker", "run", "--rm", "--name", name, "--hostname", cfg.get("hostname") or "demo", "--shm-size", "2g",
           "-e", f"STUDIO_PROJECT={plan.get('folder') or 'project'}", "-v", f"{base}:/video:ro", "-v", f"{build}:/out"]
    if cfg.get("docker"):
        cmd += ["--privileged", "-e", "STUDIO_DOCKER=1", "-v", "farocast-studio-docker:/var/lib/docker"]
    log("recording; nothing appears on your own screen")
    r = subprocess.run([*cmd, image, "/video/plan.yaml", "/out/voice/beats.json", "/out"], capture_output=True, text=True)
    (build / "record.log").write_text(r.stdout + r.stderr, encoding="utf-8")
    # the container writes as root; hand the files back to the person who runs Farocast
    subprocess.run(["docker", "run", "--rm", "--entrypoint", "chown", "-v", f"{build}:/out", image, "-R", f"{os.getuid()}:{os.getgid()}", "/out"],
                   capture_output=True)
    if r.returncode not in (0, 3):
        raise BuildError("the recording stopped: " + "\n".join((r.stdout + r.stderr).strip().splitlines()[-4:]))


def segments(t0: float, t1: float, speech: List[Tuple[float, float]], lapses: List[Tuple[float, float]]) -> List[Tuple[float, float, float]]:
    """[t0, t1] as (start, end, speed) pieces: silent stretches over 3 s inside a `time_lapse` wait are played in 2 s."""
    fast = []
    for a, b in lapses:
        cur = a
        for s, e in sorted(speech):
            if e < cur or s > b:
                continue
            if s - 0.5 > cur:
                fast.append((cur, s - 0.5))
            cur = max(cur, e + 0.5)
        if b > cur:
            fast.append((cur, b))
    out, cur = [], t0
    for a, b in sorted((max(a, t0), min(b, t1)) for a, b in fast if b - a > 3.0):
        if a > cur:
            out.append((cur, a, 1.0))
        out.append((a, b, (b - a) / 2.0))
        cur = b
    if t1 > cur:
        out.append((cur, t1, 1.0))
    return out


def remap(t: float, segs: List[Tuple[float, float, float]]) -> float:
    new = 0.0
    for a, b, sp in segs:
        if t <= b:
            return new + (max(t, a) - a) / sp
        new += (b - a) / sp
    return new


def scene_clip(build: pathlib.Path, tl: Dict[str, Any], beats: Dict[int, Dict[str, Any]], n: int, t0: float, t1: float,
               mine: List[Dict[str, Any]]) -> pathlib.Path:
    """One recorded part with its voice, as an MP4."""
    s0 = tl["screen_start"]
    speech = [(b["speech_at"] - s0, b["speech_at"] - s0 + b["dur"]) for b in mine]
    segs = segments(t0, t1, speech, [(a - s0, b - s0) for a, b in tl.get("lapses", []) if t0 <= a - s0 < t1])
    total = sum((b - a) / sp for a, b, sp in segs)
    fc = [f"[0:v]trim={a:.3f}:{b:.3f},setpts=(PTS-STARTPTS)/{sp:.4f},fps={FPS}[v{i}]" for i, (a, b, sp) in enumerate(segs)]
    fc.append("".join(f"[v{i}]" for i in range(len(segs))) + f"concat=n={len(segs)}:v=1:a=0,format=yuv420p[v]")
    ins: List[str] = []
    for i, b in enumerate(mine, 1):
        ins += ["-i", str(build / "voice" / beats[b["k"]]["wav"])]
        at = int(remap(b["speech_at"] - s0, segs) * 1000)
        fc.append(f"[{i}:a]aresample={SR},aformat=channel_layouts=stereo,adelay={at}:all=1[a{i}]")
    fc.append("".join(f"[a{i}]" for i in range(1, len(mine) + 1)) + f"amix=inputs={len(mine)}:normalize=0:dropout_transition=0,apad,"
              f"atrim=0:{total:.3f}[a]")
    out = build / f"part{n}.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(build / "screen.mkv"), *ins, "-filter_complex", ";".join(fc), "-map", "[v]",
         "-map", "[a]", "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-r", str(FPS), "-c:a", "aac",
         "-b:a", "192k", "-ar", str(SR), str(out)], "joining voice and picture")
    return out


def loudness(p: pathlib.Path) -> Tuple[float, float]:
    log = run(["ffmpeg", "-hide_banner", "-i", str(p), "-af", "ebur128=peak=true", "-vn", "-f", "null", "-"], "measuring the sound").stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", log)[-1]), float(re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", log)[-1])


def join(base: pathlib.Path, build: pathlib.Path, cfg: Dict[str, Any], log=print) -> None:
    tl = json.loads((build / "timeline.json").read_text())
    beats = {b["k"]: b for b in json.loads((build / "voice" / "beats.json").read_text())}
    s0, scenes = tl["screen_start"], tl["scenes"]
    end = min(tl["end"] - s0, duration(build / "screen.mkv"))
    parts: List[pathlib.Path] = []
    for p in tl["parts"]:
        if not re.fullmatch(r"DEMO\d+", p):
            parts.append(base / p)
            continue
        n = int(p[4:])
        mine = [s for s in scenes if s["part"] == n]
        after = [s for s in scenes if s["scene"] > mine[-1]["scene"]]
        t0 = max(0.0, mine[0]["at"] - s0 - (0.6 if not parts or mine[0]["scene"] == 1 else 0.0))
        t1 = after[0]["at"] - s0 - 0.1 if after else end
        ids = {s["scene"] for s in mine}
        log(f"part {n}: {t1 - t0:.0f} s recorded")
        parts.append(scene_clip(build, tl, beats, n, t0, t1, [b for b in tl["beats"] if beats[b["k"]]["scene"] in ids]))
    ins, fc, off = [], [], 0.0
    for i, p in enumerate(parts):
        ins += ["-i", str(p)]
        fc.append(f"[{i}:v]fps={FPS},scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:-1:-1,setsar=1,format=yuv420p,"
                  f"settb=AVTB,setpts=PTS-STARTPTS[v{i}];[{i}:a]aresample={SR},aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}]")
    v, a = "[v0]", "[a0]"
    for i in range(1, len(parts)):
        off += duration(parts[i - 1]) - XF
        fc.append(f"{v}[v{i}]xfade=transition=fade:duration={XF}:offset={off:.3f}[vx{i}];{a}[a{i}]acrossfade=d={XF}[ax{i}]")
        v, a = f"[vx{i}]", f"[ax{i}]"
    raw = build / "joined.mp4"
    run(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", ";".join(fc), "-map", v, "-map", a, "-c:v", "libx264", "-profile:v", "high",
         "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(raw)], "joining the parts")
    gain = float(cfg.get("loudness") or -16) - loudness(raw)[0]          # one gain for the whole video, then a peak limiter
    run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-c:v", "copy", "-af", f"volume={gain:.2f}dB,alimiter=limit=0.79:level=false",
         "-c:a", "aac", "-b:a", "192k", "-ar", str(SR), "-movflags", "+faststart", str(files(base)["video"])], "setting the loudness")


def verify(base: pathlib.Path, build: pathlib.Path, cfg: Dict[str, Any]) -> Dict[str, Any]:
    """What can be judged without looking: text on screen, format, length, loudness. Writes report.json and one picture per beat."""
    tl, plan, out = json.loads((build / "timeline.json").read_text()), read_plan(base) or {}, files(base)["video"]
    bad, warn = [f"on screen: {x}" for x in tl.get("problems", [])], []
    flat = [b for s in plan["scenes"] for b in s["beats"]]
    squash = lambda t: re.sub(r"\s+", "", t)  # noqa: E731  (a wrapped line is several rows on screen)
    for b, t in zip(flat, tl["beats"]):
        seen = t["seen"]
        m = ERRORS.search(seen["text"]) if seen["surface"] == "terminal" and not b.get("allow_error") else None
        if m:
            bad.append(f"beat {t['k']}: an error is on the terminal: {m.group(0)}")
        last = (b.get("do") or [{}])[-1]
        name = next((k for k in last if k.startswith("editor_")), "")
        if name in ("editor_select", "editor_cursor") and squash(str(last[name]["from"])) not in squash(seen["text"]):
            bad.append(f"beat {t['k']}: '{last[name]['from']}' is not on screen in the editor")
    p = json.loads(run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,r_frame_rate:format=duration",
                        "-of", "json", str(out)], "reading the result").stdout)
    v = p["streams"][0]
    if (v["codec_name"], v["width"], v["height"], v["r_frame_rate"]) != ("h264", 1920, 1080, f"{FPS}/1"):
        bad.append(f"the format is {v['codec_name']} {v['width']}x{v['height']} at {v['r_frame_rate']}")
    lufs, peak = loudness(out)
    if abs(lufs - float(cfg.get("loudness") or -16)) > 1.5 or peak > -0.5:
        warn.append(f"the sound is {lufs:.1f} LUFS with a peak of {peak:.1f} dBFS")
    d = build / "frames"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    for t in tl["beats"]:
        at = t["shown"] - tl["screen_start"] - 0.15
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{at:.2f}", "-i", str(build / "screen.mkv"), "-frames:v", "1", "-vf", "scale=960:-1",
             str(d / f"beat{t['k']:02d}.jpg")], "taking a picture of a beat")
    report = {"problems": bad, "warnings": warn, "seconds": round(float(p["format"]["duration"]), 1), "lufs": lufs, "peak": peak,
              "beats": len(tl["beats"]), "of": fingerprint(base, plan)}
    (build / "report.json").write_text(json.dumps(report, indent=1))
    return report


def build(base: pathlib.Path, cfg: Dict[str, Any], start: str = "voice", log: Callable[[str], None] = print) -> Dict[str, Any]:
    """Run the steps from `start`. Stops with BuildError and a plain message when one fails."""
    base = base.resolve()
    plan = read_plan(base)
    if not approved(base, plan):
        raise BuildError("the plan is not approved, or it changed since you approved it. Read it, then approve it.")
    tools = missing_tools()
    if tools:
        raise BuildError("; ".join(tools))
    out = files(base)["build"]
    out.mkdir(exist_ok=True)
    report: Dict[str, Any] = {}
    for step in STEPS[STEPS.index(start):]:
        log(f"step: {step}")
        if step == "voice":
            voice.voice_plan(plan or {}, base, out / "voice", cfg.get("voice") or {}, log)
        elif step == "record":
            record(base, out, cfg, log)
        elif step == "join":
            join(base, out, cfg, log)
        else:
            report = verify(base, out, cfg)
    log(f"done: {files(base)['video'].name}, {report.get('seconds', 0):.0f} s, {len(report.get('problems', []))} problems")
    return report


def sample(base: pathlib.Path) -> None:
    """A small script and project to try it with."""
    base.mkdir(parents=True, exist_ok=True)
    src = HERE / "sample"
    for f in src.rglob("*"):
        to = base / f.relative_to(src)
        if f.is_file() and not to.exists():
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, to)


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    import sys
    ap = argparse.ArgumentParser(prog=CMD, description="Narrated demo videos from a script.")
    ap.add_argument("what", choices=["new", "plan", "check", "approve", "build", "studio"])
    ap.add_argument("folder", nargs="?", default=".")
    ap.add_argument("--from", dest="start", choices=STEPS, default="voice")
    ap.add_argument("--no-model", action="store_true", help="plan: copy the narration only, and write the actions yourself")
    a = ap.parse_args(argv)
    import cf_config
    from agent.runtime import chat_json
    cfg = cf_config.load().get("video") or {}
    base = pathlib.Path(a.folder).expanduser().resolve()
    try:
        if a.what == "studio":
            make_studio(cfg.get("image") or "farocast-studio:1")
        elif a.what == "new":
            sample(base)
            print(f"{base}: edit script.md, then run: {CMD} plan {a.folder}")
        elif a.what == "plan":
            ask = None if a.no_model else (lambda system, user: chat_json("video_plan", system, user, max_tokens=int(cfg.get("plan_tokens") or 4000)))
            r = make_plan(base, ask, int(cfg.get("rounds") or 3))
            print(f"plan.yaml written{' by ' + r['model'] if r['model'] else ''}. Read it, then run: {CMD} approve {a.folder}")
        elif a.what == "approve":
            approve(base)
            print(f"approved. Next: {CMD} build {a.folder}")
        elif a.what == "build":
            r = build(base, cfg, a.start)
            for x in r["problems"]:
                print("PROBLEM", x)
            return 1 if r["problems"] else 0
        if a.what in ("plan", "check"):
            fails, warns = check(base)
            for x in fails:
                print("PROBLEM", x)
            for x in warns:
                print("NOTE", x)
            print(f"{len(fails)} problems")
            return 1 if fails else 0
    except (BuildError, voice.VoiceError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0
