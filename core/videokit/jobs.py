"""A producer job's folder, its credits, and the shared helpers: light runs, headless Chromium, the play check.

    <jobs_dir>/<job>/
      job.json        what each step did last: {"steps": {"assets": {...}, "design": {...}, ...}}
      credits.json    every third-party or own asset with its licence, author and source (credits.md is made from it)
      sources/        the saved copy of every source (the file and the record the service gave), made before use
      assets/         pictures and clips taken into the job
      designs/        covers, thumbnails and post images (PNG) with their check reports
      motion/         motion graphics (MP4, or MOV with transparency for overlays)
      edit/           the cut, its subtitles, its timeline and a frame sheet to look at
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
from typing import Any, Dict, Iterator, List, Optional

SUBDIRS = ("sources", "assets", "designs", "motion", "edit")


class VideoKitError(RuntimeError):
    """A step stopped; the message says why and what to do."""


def conf(cfg: Dict[str, Any]) -> Dict[str, Any]:
    return cfg.get("videokit") or {}


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def slug(text: str, words: int = 8) -> str:
    parts = re.findall(r"[a-z0-9]+", str(text or "").lower())[:words]
    return "-".join(parts)[:70].strip("-") or "video"


def jobs_root(cfg: Dict[str, Any]) -> pathlib.Path:
    d = str(conf(cfg).get("jobs_dir") or "")
    if d:
        return pathlib.Path(d).expanduser()
    import cf_config
    return pathlib.Path(cf_config.cf_home()) / "producer" / "jobs"


def job(cfg: Dict[str, Any], name: str) -> pathlib.Path:
    """The job's folder, made with its subfolders. The name becomes a slug, so it can never leave the jobs folder."""
    d = jobs_root(cfg) / slug(name)
    for s in SUBDIRS:
        (d / s).mkdir(parents=True, exist_ok=True)
    if not (d / "job.json").exists():
        write_json(d / "job.json", {"name": str(name), "created": now(), "steps": {}})
    return d


def jobs(cfg: Dict[str, Any]) -> List[pathlib.Path]:
    root = jobs_root(cfg)
    return sorted(p.parent for p in root.glob("*/job.json")) if root.is_dir() else []


def write_json(path: pathlib.Path, data: Any) -> None:
    """Written to a temporary name first, then moved into place, so a crash never leaves half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def read_json(path: pathlib.Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def note_step(d: pathlib.Path, step: str, **info: Any) -> Dict[str, Any]:
    """Record what a step did (job.json), so the work queue can tell what is left half done."""
    j = read_json(d / "job.json", {}) or {}
    j.setdefault("steps", {})[step] = {"at": now(), **info}
    write_json(d / "job.json", j)
    return j


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ---------- credits ----------

CREDIT_FIELDS = ("id", "kind", "file", "title", "author", "licence", "licence_url", "source", "page_url", "source_url",
                 "saved_copy", "sha256", "used_for", "label", "note")


def credits(d: pathlib.Path) -> List[Dict[str, Any]]:
    return read_json(d / "credits.json", []) or []


def add_credit(d: pathlib.Path, entry: Dict[str, Any]) -> Dict[str, Any]:
    """Add or replace (by file) one asset's credit, then write credits.md again. Refuses an entry without a licence and
    a source, so nothing enters a video unaccounted for."""
    e = {k: entry.get(k) for k in CREDIT_FIELDS if entry.get(k) not in (None, "")}
    if not e.get("licence") or not (e.get("page_url") or e.get("source_url") or e.get("source")):
        raise VideoKitError(f"{e.get('file') or e.get('title')}: an asset needs its licence and where it came from")
    rows = [x for x in credits(d) if x.get("file") != e.get("file")]
    e.setdefault("id", f"{(e.get('kind') or 'x')[:1].upper()}{len(rows) + 1:02d}")
    rows.append(e)
    write_json(d / "credits.json", rows)
    write_credits_md(d, rows)
    return e


def credit_line(e: Dict[str, Any]) -> str:
    """The line for a video description: title, author, source, licence."""
    if e.get("licence") == "own":
        return ""
    parts = [f'"{e["title"]}"' if e.get("title") else "", e.get("author") or "", e.get("source") or "",
             e.get("licence") or "", e.get("page_url") or e.get("source_url") or ""]
    return ", ".join(p for p in parts if p)


def write_credits_md(d: pathlib.Path, rows: Optional[List[Dict[str, Any]]] = None) -> pathlib.Path:
    rows = credits(d) if rows is None else rows
    out = [f"# Credits and asset log, {d.name}", "",
           "| Id | Type | File | Source | Author or owner | Licence | Used for | Shown label |", "|---|---|---|---|---|---|---|---|"]
    cell = lambda v: str(v or "").replace("|", "/").replace("\n", " ")  # noqa: E731
    for e in rows:
        out.append("| " + " | ".join(cell(e.get(k)) for k in ("id", "kind", "file")) + f" | {cell(e.get('page_url') or e.get('source_url') or e.get('source'))} | "
                   + " | ".join(cell(e.get(k)) for k in ("author", "licence", "used_for", "label")) + " |")
    lines = [credit_line(e) for e in rows if credit_line(e)]
    if lines:
        out += ["", "## For the description", ""] + [f"- {x}" for x in lines]
    p = d / "credits.md"
    p.write_text("\n".join(out) + "\n", encoding="utf-8")
    return p


# ---------- running heavy programs lightly ----------

def light(cmd: List[str], cfg: Optional[Dict[str, Any]] = None) -> List[str]:
    """The command at low priority (nice, and idle disk priority with ionice), so Studio and other work stay quick."""
    n = int(conf(cfg or {}).get("nice", 10))
    pre: List[str] = []
    if n and shutil.which("nice"):
        pre += ["nice", "-n", str(n)]
    if shutil.which("ionice"):
        pre += ["ionice", "-c", "3"]
    return pre + cmd


def run(cmd: List[str], what: str, cfg: Optional[Dict[str, Any]] = None, timeout: float = 1800, **kw) -> subprocess.CompletedProcess:
    r = subprocess.run(light(cmd, cfg), capture_output=True, timeout=timeout, **kw)
    if r.returncode:
        err = r.stderr.decode("utf-8", "replace") if isinstance(r.stderr, bytes) else str(r.stderr or "")
        raise VideoKitError(f"{what} failed: {err.strip()[-600:]}")
    return r


def has(tool: str) -> bool:
    return shutil.which(tool) is not None


# ---------- headless Chromium (never your everyday browser) ----------

def chromium(cfg: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """A headless Chromium of Playwright's own: the setting videokit.chromium, else the newest headless shell or Chromium
    Playwright installed. Never Google Chrome or another browser you use every day, so no profile of yours is touched."""
    own = str(conf(cfg or {}).get("chromium") or "")
    if own:
        p = pathlib.Path(own).expanduser()
        if p.is_file():
            return str(p)
        raise VideoKitError(f"videokit.chromium: {own} is not a file")
    base = pathlib.Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or pathlib.Path.home() / ".cache" / "ms-playwright")
    num = lambda p: int(re.sub(r"\D", "", p.parts[-3].split("-")[-1]) or 0)  # noqa: E731
    for pattern in ("chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell", "chromium-*/chrome-linux64/chrome"):
        found = sorted(base.glob(pattern), key=num)
        if found:
            return str(found[-1])
    return None


@contextlib.contextmanager
def browser(cfg: Optional[Dict[str, Any]] = None) -> Iterator[Any]:
    """A fresh headless Chromium with its own empty profile; closed when the block ends."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise VideoKitError("Playwright is not installed in this Python (pip install playwright)") from exc
    exe = chromium(cfg)
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, executable_path=exe, args=["--disable-gpu", "--font-render-hinting=none"]) if exe \
            else p.chromium.launch(headless=True)
        try:
            yield b
        finally:
            b.close()


# ---------- whole frames ----------
# Every insert, cut and seek is a whole frame number, never a time in seconds: a picture placed between two frames shows
# one frame early or late, and the layer under it flashes through (a film of 2027 flashed faces and titles this way).

def to_frame(t: float, fps: float = 30.0) -> int:
    """The frame a time falls on (the nearest one)."""
    return int(round(float(t) * fps + 1e-9))


def frame_time(n: int, fps: float = 30.0) -> float:
    return int(n) / fps


def seek(n: int, fps: float = 30.0) -> List[str]:
    """ffmpeg input options that start decoding on frame n exactly: half a frame before it, so a time rounded a hair low or
    high can neither drop frame n nor keep frame n - 1."""
    return ["-ss", f"{(int(n) - 0.5) / fps:.6f}"] if int(n) > 0 else []


def fps_of(path: pathlib.Path) -> float:
    v = next((s for s in probe(path).get("streams") or [] if s.get("codec_type") == "video"), {})
    a, _, b = str(v.get("r_frame_rate") or "30/1").partition("/")
    return float(a) / float(b or 1) if float(b or 1) else 30.0


def frame_count(path: pathlib.Path) -> int:
    """The picture's frames, counted from its packets (exact, and fast: nothing is decoded)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=1800)
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        return 0


# ---------- media checks ----------

def probe(path: pathlib.Path) -> Dict[str, Any]:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, text=True)
    return json.loads(r.stdout or "{}")


def duration(path: pathlib.Path) -> float:
    try:
        return float(probe(path)["format"]["duration"])
    except (KeyError, ValueError, TypeError):
        return 0.0


def playable(path: pathlib.Path, alpha_ok: bool = False) -> List[str]:
    """What would stop a player from showing this film (empty when nothing). H.264 in 4:2:0 with AAC sound and the index
    at the front, and a picture that is really there; the rule of the video skill's check_playable.py (2026-12-20: films
    in 4:4:4 gave sound and no picture). An overlay with transparency (alpha_ok) is checked only for its picture."""
    p = probe(path)
    streams = p.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    if not v:
        return ["no picture in the file"]
    if alpha_ok:
        return [] if float((p.get("format") or {}).get("duration") or 0) > 0 else ["the overlay has no length"]
    bad = []
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v.get("codec_name") != "h264":
        bad.append(f"picture is {v.get('codec_name')}, not h264")
    if v.get("pix_fmt") != "yuv420p":
        bad.append(f"colour format {v.get('pix_fmt')}; players show no picture. Export with -pix_fmt yuv420p")
    if not a or a.get("codec_name") != "aac":
        bad.append("no AAC sound")
    seen = []
    with open(path, "rb") as h:
        at, size = 0, path.stat().st_size
        while at < size and len(seen) < 8:
            h.seek(at)
            b = h.read(16)
            n = int.from_bytes(b[:4], "big")
            seen.append(b[4:8])
            if n == 1:
                n = int.from_bytes(b[8:16], "big")
            if n < 8:
                break
            at += n
    if b"moov" not in seen or (b"mdat" in seen and seen.index(b"mdat") < seen.index(b"moov")):
        bad.append("index at the end; add -movflags +faststart")
    total = float((p.get("format") or {}).get("duration") or 0)
    flat = []
    for k in range(6):
        t = total * (k + 0.5) / 6
        raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1", "-vf",
                              "scale=160:90,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
        if not raw or max(raw) - min(raw) < 12:
            flat.append(f"{t:.0f} s")
    if len(flat) > 1:
        bad.append("empty picture at " + ", ".join(flat))
    return bad


def frame_sheet(video: pathlib.Path, out: pathlib.Path, count: int = 8, width: int = 480, cfg: Optional[Dict[str, Any]] = None) -> pathlib.Path:
    """One picture with `count` frames of the film, the first a second in and the rest spread evenly to the end, each with
    its time in the corner, to look at before anything counts as done."""
    import tempfile
    from PIL import Image, ImageDraw
    total = max(duration(video), 0.1)
    times = [min(1.0, total / 2)] + [total * (k + 0.5) / (count - 1) for k in range(count - 1)] if count > 1 else [total / 2]
    cols = 4
    shots = []
    with tempfile.TemporaryDirectory() as tmp:
        for k, t in enumerate(times):
            f = pathlib.Path(tmp) / f"{k:03d}.png"
            run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", "-vf", f"scale={width}:-2", str(f)],
                "a frame for the sheet", cfg, timeout=300)
            if f.is_file():
                shots.append((t, Image.open(f).convert("RGB")))
    if not shots:
        raise VideoKitError("no frame could be read from the film")
    w, h = shots[0][1].size
    rows = (len(shots) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * w + (cols - 1) * 6, rows * h + (rows - 1) * 6), "white")
    for k, (t, im) in enumerate(shots):
        x, y = (k % cols) * (w + 6), (k // cols) * (h + 6)
        sheet.paste(im, (x, y))
        ImageDraw.Draw(sheet).rectangle([x, y, x + 64, y + 20], fill=(0, 0, 0))
        ImageDraw.Draw(sheet).text((x + 5, y + 4), f"{int(t // 60)}:{t % 60:04.1f}", fill=(255, 255, 255))
    sheet.save(out, quality=88)
    return out


# ---------- description inputs ----------

def description_inputs(d: pathlib.Path, chapters: Optional[List[Dict[str, Any]]] = None, voice_note: str = "",
                       out: Optional[pathlib.Path] = None) -> Dict[str, Any]:
    """What the video description needs, written with the film (edit/description-inputs.md and .json): chapters (first at
    0:00, at least three, ten seconds apart, as YouTube asks), a credit line for every third-party source with its owner,
    a note for each AI-made picture (credit `ai: true`, or licence or kind "ai") and the voice note."""
    rows = credits(d)
    ai = [e for e in rows if e.get("ai") or str(e.get("licence") or "").lower() in ("ai", "ai-generated") or e.get("kind") == "ai"]
    lines = [credit_line(e) for e in rows if credit_line(e) and e not in ai]
    problems = [f"{e.get('file') or e.get('title')}: no owner or author for the credit" for e in rows
                if e.get("licence") != "own" and e not in ai and not e.get("author")]
    ch = sorted(({"at": float(c["at"]), "title": str(c["title"]).strip()} for c in chapters or []), key=lambda c: c["at"])
    if ch:
        if ch[0]["at"] > 0:
            problems.append("the first chapter must start at 0:00")
        if len(ch) < 3:
            problems.append("YouTube shows chapters only when there are at least three")
        problems += [f"chapter \"{b['title']}\" starts {b['at'] - a['at']:.0f} s after the one before (10 s at least)"
                     for a, b in zip(ch, ch[1:]) if b["at"] - a["at"] < 10]
    stamp = lambda t: (f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{int(t % 60):02d}" if t >= 3600 else f"{int(t // 60)}:{int(t % 60):02d}")  # noqa: E731
    notes = [f"AI-generated picture: {e.get('title') or e.get('file')}" + (f" ({e['note']})" if e.get("note") else "") for e in ai]
    patched = [r for r in (read_json(d / "edit" / "patches.json", []) or []) if r.get("clip")]   # correction clips (voice.patch)
    voice = voice_note.strip()
    if patched and not voice:
        problems.append(f"{len(patched)} correction clips are in the film: the description needs the voice note")
    rep = {"chapters": [f"{stamp(c['at'])} {c['title']}" for c in ch], "credits": lines, "ai": notes,
           "voice": voice, "synthetic": bool(patched), "patches": len(patched), "problems": problems, "ok": not problems}
    md = ["# Description inputs", ""]
    for head, key in (("Chapters", "chapters"), ("Credits", "credits"), ("AI-made pictures", "ai")):
        if rep[key]:
            md += [f"## {head}", ""] + [x if key == "chapters" else f"- {x}" for x in rep[key]] + [""]
    if rep["voice"]:
        md += ["## Voice", "", rep["voice"], ""]
    if patched:
        md += [f"Set the upload's synthetic-content flag: {len(patched)} words or phrases were said again with the voice model.", ""]
    if problems:
        md += ["## To fix", ""] + [f"- {x}" for x in problems] + [""]
    out = out or d / "edit" / "description-inputs.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(md), encoding="utf-8")
    write_json(out.with_suffix(".json"), rep)
    return rep


# ---------- clearing old runs ----------

def clear_runs(folder: pathlib.Path, keep: str, report: pathlib.Path, inputs: tuple = (), yes: bool = False) -> Dict[str, Any]:
    """Old runs go once the current run has passed its check. `keep` names the current run's film (its name carries the run
    number, "film-run15.mp4"); every file or folder in `folder` named like it with a lower number goes ("film-run14.mp4",
    "film-run14.srt", "film-run13/"), never the current run, never a name in `inputs`. `report` is the check of the current
    run (python -m videokit qa): it must say ok and carry the film's SHA-256. Without yes, only the list is given."""
    folder = pathlib.Path(folder).resolve()
    film = folder / keep
    m = re.search(r"(\d+)(?!.*\d)", pathlib.Path(keep).stem)
    if not m or not film.is_file():
        raise VideoKitError(f"{keep}: name the current run's film in {folder}, with its run number in the name")
    rep = read_json(pathlib.Path(report), {}) or {}
    if not rep.get("ok"):
        raise VideoKitError(f"{report}: the current run has not passed its check, so nothing is cleared")
    if rep.get("sha256") != sha256(film):
        raise VideoKitError(f"{report} is the check of another file, not of {keep}")
    stem = pathlib.Path(keep).stem
    pat = re.compile(re.escape(stem[:m.start()]) + r"(\d+)" + re.escape(stem[m.end():]) + r"(?=$|[._-])")
    gone, freed = [], 0
    for p in sorted(folder.iterdir()):
        hit = pat.match(p.name)
        if not hit or int(hit.group(1)) >= int(m.group(1)) or p.name in inputs:
            continue
        size = p.lstat().st_size if p.is_symlink() or p.is_file() else sum(f.stat().st_size for f in p.rglob("*") if f.is_file() and not f.is_symlink())
        gone.append({"path": str(p), "bytes": size})
        freed += size
        if yes:
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
            else:
                p.unlink()
    return {"kept": str(film), "removed" if yes else "would_remove": gone, "bytes": freed}


# ---------- the film plan: one timing authority ----------

def _insert(plan: Dict[str, Any], iid: str) -> Dict[str, Any]:
    x = next((x for x in plan.get("inserts") or [] if str(x.get("id")) == str(iid)), None)
    if x is None:
        raise VideoKitError(f"no insert with id {iid} in the plan")
    return x


def retime(plan_file: pathlib.Path, iid: str, start: int, end: int, why: str, step: str) -> Dict[str, Any]:
    """The only way a step changes a time: the insert's frames are written back into the plan file, with the step and the reason
    in plan["changes"], so no second script can set a length the plan does not know (a chapter card was once stretched that way)."""
    if not why.strip() or not step.strip():
        raise VideoKitError("a change of time needs the step that makes it and the reason")
    if not (isinstance(start, int) and isinstance(end, int) and 0 <= start < end):
        raise VideoKitError("from and to are whole frames, from before to")
    plan = read_json(pathlib.Path(plan_file), None)
    if plan is None:
        raise VideoKitError(f"{plan_file} is not a plan file")
    x = _insert(plan, iid)
    plan.setdefault("changes", []).append({"id": iid, "field": "time", "old": [x.get("from"), x.get("to")], "new": [start, end],
                                           "why": why, "step": step, "at": now()})
    x["from"], x["to"] = start, end
    write_json(pathlib.Path(plan_file), plan)
    return {"id": iid, "from": start, "to": end, "changes": len(plan["changes"])}


def replace(plan_file: pathlib.Path, iid: str, new_file: str, why: str, step: str = "replace") -> Dict[str, Any]:
    """Swap an insert's piece. The old piece is copied into the plan's shorts folder (plan["shorts_pieces"], default
    shorts-pieces/ beside the plan) with a line in its index, since a replaced piece often makes a good short."""
    plan_file = pathlib.Path(plan_file)
    plan = read_json(plan_file, None)
    if plan is None:
        raise VideoKitError(f"{plan_file} is not a plan file")
    if not why.strip():
        raise VideoKitError("a replaced piece needs the reason")
    x = _insert(plan, iid)
    base = plan_file.parent
    old = base / str(x.get("file") or "")
    keep = base / str(plan.get("shorts_pieces") or "shorts-pieces")
    kept = None
    if x.get("file") and old.is_file():
        keep.mkdir(parents=True, exist_ok=True)
        kept = keep / f"{slug(str(iid), 4)}-{old.name}"
        shutil.copy2(old, kept)
        index = read_json(keep / "index.json", []) or []
        index.append({"file": kept.name, "was": str(x["file"]), "insert": iid, "frames": [x.get("from"), x.get("to")],
                      "kind": x.get("kind"), "why_replaced": why, "at": now(), "sha256": sha256(kept)})
        write_json(keep / "index.json", index)
        (keep / "index.md").write_text("# Replaced pieces, kept for shorts\n\n| File | Was | Insert | Why replaced |\n|---|---|---|---|\n" +
                                       "".join(f"| {e['file']} | {e['was']} | {e['insert']} | {e['why_replaced']} |\n" for e in index), encoding="utf-8")
    plan.setdefault("changes", []).append({"id": iid, "field": "file", "old": x.get("file"), "new": new_file, "why": why, "step": step,
                                           "at": now(), "kept": str(kept.relative_to(base)) if kept else None})
    x["file"] = new_file
    write_json(plan_file, plan)
    return {"id": iid, "file": new_file, "kept_for_shorts": str(kept) if kept else None}
