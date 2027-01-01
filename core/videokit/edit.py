"""The edit: a screenplay (two columns, what is shown and what is said) becomes a cut with B-roll, motion graphics, music,
subtitles and a closing slide.

    screenplay()  a lesson .yaml, a narration .md or the job's screenplay.json becomes edit/screenplay.json and .md
    place()       each row gets its picture: a motion piece that fits its words, else the best fitting picture or clip
                  of the job's credited assets, never the same one twice in a row; jargon boxes go over the row that
                  names the term
    build()       renders each row at low priority, joins them, lays the voice (if given) and a music bed under it,
                  writes the SRT, checks that the film plays, and makes a frame sheet to look at

Whole words and whole thoughts: rows are whole sentences, the voice is never cut (pictures change under it, at pauses
when a voice is given), and the film runs on for about a second after the last word before the closing slide. Without
a voice the cut is a B-roll track timed at the speaking pace, with the music at its bed level, ready for the voice.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image

from videokit import brief as B
from videokit import motion as M
from videokit.assets import topic
from videokit.jobs import (VideoKitError, add_credit, conf, credits, description_inputs, duration, frame_sheet, jobs_root, note_step, playable, read_json,
                           run, slug, to_frame, write_json)

W, H = 1920, 1080
ARABIC = re.compile(r"[\u0600-\u06FF]")


def _b(cfg: Dict[str, Any]) -> Dict[str, Any]:
    return conf(cfg).get("build") or {}


# ---------- the screenplay ----------

def screenplay(cfg: Dict[str, Any], d: pathlib.Path, source: str) -> Dict[str, Any]:
    sp = d / "edit" / "screenplay.json"
    if source in ("", "screenplay.json", str(sp)) and sp.is_file():
        return read_json(sp)
    path = pathlib.Path(source).expanduser()
    if not path.is_file():
        raise VideoKitError(f"no screenplay, lesson or narration at {source}")
    info = B.read(path)
    if not info["rows"]:
        raise VideoKitError(f"{path.name}: nothing is said in it")
    wpm = float(_b(cfg).get("words_per_minute", 150))
    rows = [{"n": i + 1, "scene": r["scene"], "say": r["say"], "seconds": round(max(2.0, len(r["say"].split()) / wpm * 60 + 0.35), 2),
             "words": B.content_words(r["say"]), "slides": r.get("slides") or []} for i, r in enumerate(info["rows"])]
    end = (info.get("slides") or {}).get("end") or {}
    plan = {"source": str(path), "title": info["title"], "line": info["line"], "kicker": info["kicker"], "series": info["series"],
            "closing": end.get("small") or end.get("text") or info["title"], "rows": rows}
    write_json(sp, plan)
    return plan


def write_screenplay_md(d: pathlib.Path, plan: Dict[str, Any]) -> pathlib.Path:
    out = [f"# {plan['title']}", "", "| # | Time | Shown | Said |", "|---|---|---|---|"]
    for r in plan["rows"]:
        v = r.get("visual") or {}
        shown = v.get("file", "ground") + (f", then {r['after']['file']}" if r.get("after") else "") + (f" + {r['overlay']['file']}" if r.get("overlay") else "")
        out.append(f"| {r['n']} | {r.get('start', 0):.1f} s | {shown} | {r['say'].replace('|', '/')} |")
    p = d / "edit" / "screenplay.md"
    p.write_text("\n".join(out) + "\n", encoding="utf-8")
    return p


# ---------- placing pictures ----------

def _motion_pieces(d: pathlib.Path) -> List[Dict[str, Any]]:
    out = []
    for f in sorted((d / "motion").glob("*.json")):
        m = read_json(f, {}) or {}
        if m.get("file") and not m.get("problems") and (d / m["file"]).is_file():
            out.append(m)
    return out


def _motion_words(m: Dict[str, Any]) -> str:
    s = m.get("spec") or {}
    return " ".join(str(s.get(k) or "") for k in ("title", "line", "term", "meaning", "quote", "text", "name")) + " " + " ".join(map(str, s.get("steps") or []))


def _slide(x: Dict[str, Any]) -> str:
    """The lesson slide a picture or motion piece stands for ("slide v_hash" in its credit, or "slide" in its spec)."""
    s = str(x.get("used_for") or "")
    return s[6:].strip() if s.startswith("slide ") else str((x.get("spec") or {}).get("slide") or "")


def _hits(text: str, want: List[str]) -> int:
    have = set(B.content_words(text))
    return sum(1 for w in set(want) if w in have)


def place(cfg: Dict[str, Any], d: pathlib.Path, plan: Dict[str, Any]) -> Dict[str, Any]:
    """Pictures for the rows, in the order a producer would choose them: the title card first, then what the lesson's own
    plan puts on a row (its slides), then motion pieces and pictures on the rows whose words they share, and the rest of
    the rows from the pictures used least, never the same picture on two rows in a row."""
    rows = plan["rows"]
    pool = [c for c in credits(d) if c.get("kind") in ("photo", "video") and str(c.get("file", "")).startswith("assets/") and (d / c["file"]).is_file()]
    pieces = _motion_pieces(d)
    if not pool and not pieces:
        raise VideoKitError("the job has no pictures and no motion graphics yet; find assets or make motion first")
    full = [m for m in pieces if not m.get("overlay") and m["kind"] != "closing"]
    overlays = [m for m in pieces if m.get("overlay")]
    for r in rows:
        for k in ("visual", "overlay", "after"):
            r.pop(k, None)
        r.setdefault("words", B.content_words(r["say"]))
    used: Dict[str, int] = {}

    def asset(c: Dict[str, Any]) -> Dict[str, Any]:
        used[c["file"]] = used.get(c["file"], 0) + 1
        return {"file": c["file"], "type": c["kind"], "credit": c.get("id"), "label": "" if c.get("licence") == "own" else (c.get("label") or ""),
                "fit": str(c.get("used_for") or "").startswith("slide ")}

    def motion(m: Dict[str, Any]) -> Dict[str, Any]:
        used[m["file"]] = 1
        return {"file": m["file"], "type": "motion"}

    def near(i: int) -> set:
        return {(rows[j].get("visual") or {}).get("file") for j in (i - 1, i + 1) if 0 <= j < len(rows)} | \
               {(rows[j].get("after") or {}).get("file") for j in (i - 1,) if 0 <= j < len(rows)}

    opener = next((m for m in full if m["kind"] == "title" and str((m.get("spec") or {}).get("title", "")).lower() == str(plan.get("title", "")).lower()), None)
    if opener:
        rows[0]["visual"] = motion(opener)
    # the lesson's own plan: a row that shows slide X gets the picture or piece made from slide X
    for i, r in enumerate(rows):
        for sl in [str(x).split("/")[0] for x in r.get("slides") or []]:
            m = next((m for m in full + overlays if _slide(m) == sl and m["file"] not in used), None)
            if m and m.get("overlay") and "overlay" not in r:
                r["overlay"] = {"file": m["file"]}
                used[m["file"]] = 1
            elif m and "visual" not in r:
                r["visual"] = motion(m)
            c = next((c for c in pool if _slide(c) == sl), None)
            if c and "visual" not in r and c["file"] not in near(i):
                r["visual"] = asset(c)
    # motion pieces on the row whose words they share most; jargon boxes over the first row that names the term
    for m in full:
        if m["file"] in used:
            continue
        hay = _motion_words(m)
        best = max(((topic({"title": hay}, r["words"]), i) for i, r in enumerate(rows) if "visual" not in r), default=(0, None))
        if best[1] is not None and best[0] >= 0.34:
            rows[best[1]]["visual"] = motion(m)
    for m in overlays:
        if m["file"] in used:
            continue
        term = str((m.get("spec") or {}).get("term") or (m.get("spec") or {}).get("name") or "").lower()
        r = next((r for r in rows if term and term in r["say"].lower() and "overlay" not in r), None)
        if r:
            r["overlay"] = {"file": m["file"]}
    # pictures on the rows that name what they show, each once in this round, the clearest matches first
    words_of = {c["file"]: " ".join(str(c.get(k) or "") for k in ("title", "used_for", "query")) for c in pool}
    pairs = sorted(((_hits(words_of[c["file"]], r["words"]), -i, i, c) for i, r in enumerate(rows) for c in pool), key=lambda x: (-x[0], x[1]))
    placed: set = set()
    for h, _, i, c in pairs:
        if h < 1:
            break
        if "visual" in rows[i] or c["file"] in placed or c["file"] in near(i):
            continue
        rows[i]["visual"] = asset(c)
        placed.add(c["file"])
    # the rest: the pictures used least, never the one beside it
    for i, r in enumerate(rows):
        if "visual" in r or not pool:
            continue
        free = [c for c in pool if c["file"] not in near(i)] or pool
        r["visual"] = asset(min(free, key=lambda c: (used.get(c["file"], 0), pool.index(c))))
    # a motion piece much shorter than its row is followed by a picture, not held still
    for i, r in enumerate(rows):
        v = r.get("visual") or {}
        m = next((x for x in pieces if x["file"] == v.get("file")), None)
        if m and pool and r["seconds"] > float(m.get("seconds") or 0) + 2.5:
            free = [c for c in pool if c["file"] not in near(i) | {v["file"]}] or pool
            want = r["words"]
            c = max(free, key=lambda c: (_hits(words_of[c["file"]], want), -used.get(c["file"], 0)))
            r["after"] = {**asset(c), "at": float(m.get("seconds") or 0)}
    return plan


# ---------- timing ----------

def silences(voice: pathlib.Path, cfg: Dict[str, Any]) -> List[Tuple[float, float]]:
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", str(voice), "-af", "silencedetect=n=-32dB:d=0.25", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=900)
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return list(zip(st, en))


def timing(cfg: Dict[str, Any], plan: Dict[str, Any], voice: Optional[pathlib.Path], seconds: float) -> float:
    """Start and length of each row. With a voice the estimates are stretched to its length and each change of picture
    moves to the nearest pause, so a picture never changes inside a word. Returns where the last word ends."""
    rows = plan["rows"]
    if seconds:
        keep, t = [], 0.0
        for r in rows:
            if keep and t + r["seconds"] > seconds:
                break
            keep.append(r)
            t += r["seconds"]
        plan["rows"] = rows = keep
    est = sum(r["seconds"] for r in rows)
    if voice:
        total = duration(voice)
        gaps = [(a + b) / 2 for a, b in silences(voice, cfg)]
        k = total / est
        t, starts = 0.0, []
        for r in rows:
            starts.append(t)
            t += r["seconds"] * k
        for i in range(1, len(starts)):
            near = [g for g in gaps if abs(g - starts[i]) <= 1.5 and g > starts[i - 1] + 1.0]
            if near:
                starts[i] = min(near, key=lambda g: abs(g - starts[i]))
        ends = starts[1:] + [total]
        for r, s, e in zip(rows, starts, ends):
            r["start"], r["seconds"] = round(s, 3), round(e - s, 3)
        return total
    t = 0.0
    for r in rows:
        r["start"] = round(t, 3)
        t += r["seconds"]
    return t


# ---------- rendering one row ----------

def _font(cfg: Dict[str, Any]) -> str:
    fam = (conf(cfg).get("brand") or {}).get("body_family") or "Montserrat"
    r = subprocess.run(["fc-match", "-f", "%{file}", fam], capture_output=True, text=True)
    return r.stdout.strip()


def _enc(out: pathlib.Path, frames: int, fps: int) -> List[str]:
    return ["-frames:v", str(frames), "-r", str(fps), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(out)]


def render_row(cfg: Dict[str, Any], d: pathlib.Path, r: Dict[str, Any], i: int, secs: float, out: pathlib.Path, font: str) -> None:
    fps = int(conf(cfg).get("fps", 30))
    n = max(1, int(round(secs * fps)))
    v = r.get("visual") or {}
    src = d / v["file"] if v.get("file") else None
    ins: List[str] = []
    if src is None:
        ground = (conf(cfg).get("brand") or {}).get("ground") or ["#103945", "#163E43", "#113034"]
        ins = ["-f", "lavfi", "-i", f"color=c=0x{ground[1].lstrip('#')}:s={W}x{H}:r={fps}"]
        chain = "[0:v]format=yuv420p"
    elif v.get("type") == "motion":
        ins = ["-i", str(src)]
        chain = f"[0:v]scale={W}:{H},tpad=stop_mode=clone:stop_duration={secs + 1:.2f},fps={fps}"
    elif v.get("type") == "video":
        ins = ["-stream_loop", "-1", "-i", str(src)]
        chain = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={fps},setsar=1"
    else:
        with Image.open(src) as im:
            iw, ih = im.size
            if im.mode in ("RGBA", "LA", "P"):  # a drawing with a transparent ground goes on white first
                flat = out.with_name(out.stem + "-flat.jpg")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[3])
                bg.save(flat, quality=92)
                src = flat
            with Image.open(src) as im2:
                edge = "%02x%02x%02x" % im2.convert("RGB").getpixel((2, ih - 3))[:3]
        ins = ["-loop", "1", "-framerate", str(fps), "-i", str(src)]
        whole = v.get("fit") or not 1.6 <= iw / ih <= 1.95   # screenshots and drawings are shown whole, never cropped
        if whole and iw / ih >= 1.3:
            z = f"1+0.035*on/{n}" if i % 2 == 0 else f"1.035-0.035*on/{n}"
            # with a jargon box on top (upper right) the drawing sits smaller and lower left, so the box covers none of it
            k, px, py = (0.70, "(ow-iw)*0.2", "(oh-ih)*0.85") if r.get("overlay") else (0.94, "(ow-iw)/2", "(oh-ih)/2")
            chain = (f"[0:v]scale={round(W * 2 * k)}:{round(H * 2 * k)}:force_original_aspect_ratio=decrease,"
                     f"pad={W * 2}:{H * 2}:{px}:{py}:color=0x{edge},"
                     f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={fps},setsar=1")
        elif iw / ih < 1.3:  # an upright picture: whole, over a blurred, darker copy of itself
            chain = (f"[0:v]split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=28:2,eq=brightness=-0.18[bg];"
                     f"[b]scale=-2:{H}[fg];[bg][fg]overlay=(W-w)/2:0,setsar=1")
        else:  # slow push in or pull out, one way on odd rows and the other on even ones
            z = f"1+0.07*on/{n}" if i % 2 == 0 else f"1.07-0.07*on/{n}"
            chain = (f"[0:v]scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
                     f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={fps},setsar=1")
    label = (v.get("label") or "").strip()
    if label and font:
        lf = out.with_suffix(".label.txt")
        lf.write_text(label, encoding="utf-8")
        chain += (f",drawtext=fontfile='{font}':textfile='{lf}':fontsize=24:fontcolor=white@0.9:box=1:boxcolor=black@0.5:boxborderw=10:"
                  f"x=w-tw-34:y=h-th-34")
    chain += "[base]"
    last = "[base]"
    if r.get("overlay"):
        ins += ["-i", str(d / r["overlay"]["file"])]
        chain += ";[1:v]setpts=PTS-STARTPTS+0.4/TB[ov];[base][ov]overlay=0:0:eof_action=pass,format=yuv420p[out]"
        last = "[out]"
    else:
        chain += ";[base]format=yuv420p[out]"
        last = "[out]"
    tmp = out.with_name(out.stem + ".part.mp4")   # a stopped render never leaves half a part under the part's name
    run(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", chain, "-map", last, *_enc(tmp, n, fps)], f"row {r['n']}", cfg, timeout=1200)
    tmp.replace(out)


def render_part(cfg: Dict[str, Any], d: pathlib.Path, r: Dict[str, Any], i: int, secs: float, out: pathlib.Path, font: str) -> bool:
    """render_row, unless the part is already there from a run that stopped (a reboot): the same row, length, pictures and
    settings leave the same key beside it. Returns whether it rendered."""
    import hashlib
    files = [d / x["file"] for x in (r.get("visual"), r.get("overlay")) if x and x.get("file")]
    stat = [[str(f), f.stat().st_size, f.stat().st_mtime_ns] for f in files if f.is_file()]
    key = hashlib.sha256(json.dumps([r, i, round(secs, 4), conf(cfg).get("fps", 30), font, stat], sort_keys=True, default=str).encode()).hexdigest()
    k = out.with_suffix(".key")
    if out.is_file() and k.is_file() and k.read_text() == key:
        return False
    render_row(cfg, d, r, i, secs, out, font)
    k.write_text(key)
    return True


# ---------- music ----------

def _loudness(path: pathlib.Path) -> float:
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", str(path), "-af", "ebur128=framelog=quiet", "-f", "null", "-"], capture_output=True, text=True, timeout=900)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    return float(m[-1]) if m else -20.0


def _music_cache(cfg: Dict[str, Any]) -> pathlib.Path:
    mc = conf(cfg).get("music") or {}
    p = pathlib.Path(str(mc.get("cache_dir") or "")).expanduser() if mc.get("cache_dir") else jobs_root(cfg).parent / "music-cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


def pick_music(cfg: Dict[str, Any], mood: str, need: float) -> Optional[Dict[str, Any]]:
    """The least used cleared track of the mood (comic tracks only for "fun"), copied once into the cache."""
    mc = conf(cfg).get("music") or {}
    lib_file = pathlib.Path(str(mc.get("library") or "")).expanduser()
    if not lib_file.is_file():
        return None
    lib = read_json(lib_file, {}) or {}
    moods = read_json(lib_file.parent / "moods.json", {}) or {}
    folder = pathlib.Path(str(lib.get("folder") or "")).expanduser()
    cache = _music_cache(cfg)
    used = read_json(cache / "used.json", {}) or {}
    tracks = [(k, t) for k, t in (lib.get("tracks") or {}).items() if mood in (t.get("moods") or []) and (mood == "fun" or not t.get("comic"))]
    if not tracks:
        return None
    tracks.sort(key=lambda kt: (used.get(kt[0], 0), kt[1].get("seconds", 0) < need, -kt[1].get("seconds", 0)))
    for k, t in tracks:
        local = cache / t["file"]
        if not local.is_file():  # the library points into an external drive: copy the one file, with a time limit
            src = folder / t["file"]
            try:
                subprocess.run(["timeout", "90", "cp", "--dereference", str(src), str(local) + ".part"], check=True, capture_output=True)
                pathlib.Path(str(local) + ".part").rename(local)
            except (subprocess.CalledProcessError, OSError):
                pathlib.Path(str(local) + ".part").unlink(missing_ok=True)
                continue
        info = read_json(cache / "loudness.json", {}) or {}
        if t["file"] not in info:
            info[t["file"]] = _loudness(local)
            (cache / "loudness.json").write_text(json.dumps(info, indent=1))
        used[k] = used.get(k, 0) + 1
        (cache / "used.json").write_text(json.dumps(used, indent=1))
        bed = float((moods.get(mood) or {}).get("bed", -20))
        return {"id": k, "file": local, "title": t.get("title"), "credit": t.get("credit"), "lufs": info[t["file"]], "bed": bed, "mood": mood}
    return None


def _cc(credit: str) -> Tuple[str, str]:
    m = re.search(r"(?:Creative Commons:?\s*)?(By Attribution|Attribution)\s*([\d.]+)", credit or "", re.I)
    if m:
        return f"CC BY {m.group(2)}", f"https://creativecommons.org/licenses/by/{m.group(2)}/"
    return "cleared for use, see the credit line", ""


# ---------- subtitles ----------

def _wrap(text: str, width: int = 42) -> List[str]:
    out, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > width:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return out + ([cur] if cur else [])


def _balance(text: str, width: int = 42) -> List[str]:
    """One line if it fits, else two lines of nearly the same length, else as many as needed."""
    if len(text) <= width:
        return [text]
    w = text.split()
    best = None
    for k in range(1, len(w)):
        a, b = " ".join(w[:k]), " ".join(w[k:])
        if len(a) <= width and len(b) <= width and (best is None or max(len(a), len(b)) < max(map(len, best))):
            best = [a, b]
    return best or _wrap(text, width)


def _ts(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt(rows: List[Dict[str, Any]]) -> Tuple[str, List[str]]:
    """Cues of at most two lines of 42 characters, cut at sentence parts, timed by their share of the row."""
    cues, problems = [], []
    for r in rows:
        if ARABIC.search(r["say"]) and not r.get("english"):
            problems.append(f"row {r['n']}: Urdu without its English")
        shown = re.sub(r"\b(?:[A-Z] ){1,5}[A-Z]\b", lambda m: m.group(0).replace(" ", ""), r["say"])  # "L T S" is spoken, "LTS" is read
        parts = [p for p in re.split(r"(?<=[.,;?!])\s+", shown) if p]
        chunks: List[str] = []
        for p in parts:
            lines = _wrap(p)
            for k in range(0, len(lines), 2):
                piece = " ".join(lines[k:k + 2])
                if chunks and len(_wrap(chunks[-1] + " " + piece)) <= 2:
                    chunks[-1] += " " + piece
                else:
                    chunks.append(piece)
        total = sum(len(c) for c in chunks) or 1
        t = r["start"]
        for c in chunks:
            dur = r["seconds"] * len(c) / total
            cues.append((t, t + dur - 0.07, _balance(c)))   # two frames of gap before the next cue
            t += dur
    text = "\n".join(f"{i}\n{_ts(a)} --> {_ts(b)}\n" + "\n".join(lines) + "\n" for i, (a, b, lines) in enumerate(cues, 1))
    from videokit.check import subtitles
    return text, problems + subtitles(text)["problems"]   # the same check as on any finished file: order, length, lines, speed


# ---------- the whole cut ----------

def build(cfg: Dict[str, Any], d: pathlib.Path, source: str = "", mood: str = "", title: str = "", voice: str = "", seconds: float = 0,
          log: Callable[[str], None] = lambda s: None) -> Dict[str, Any]:
    bcfg = _b(cfg)
    plan = screenplay(cfg, d, source)
    if title:
        plan["title"] = title
    vpath = pathlib.Path(voice).expanduser() if voice else None
    if vpath and not vpath.is_file():
        raise VideoKitError(f"no voice file at {voice}")
    spoken = timing(cfg, plan, vpath, seconds)
    place(cfg, d, plan)
    room = float(bcfg.get("room_after_last_word", 1.0))
    plan["rows"][-1]["seconds"] = round(plan["rows"][-1]["seconds"] + room, 3)
    # the closing slide: make it if the job has none
    closing = next((m for m in _motion_pieces(d) if m["kind"] == "closing"), None)
    if closing is None:
        closing = M.make(cfg, d, "closing", {"title": plan.get("closing") or plan["title"], "seconds": float(bcfg.get("closing_seconds", 3.5))}, name="closing")
    parts = d / "edit" / "parts"   # kept until the cut passes, so a run stopped by a reboot renders only what is missing
    parts.mkdir(parents=True, exist_ok=True)
    font = _font(cfg)
    files = []
    fps = float(conf(cfg).get("fps", 30))
    for i, r in enumerate(plan["rows"]):
        out = parts / f"{i + 1:03d}.mp4"
        log(f"row {r['n']}: {(r.get('visual') or {}).get('file', 'ground')} for {r['seconds']:.1f} s")
        # whole frames from the start of the film, so rounding each row's length never adds up to a drift against the words
        f0, f1 = to_frame(r.get("start", 0), fps), to_frame(r.get("start", 0) + r["seconds"], fps)
        secs = (f1 - f0) / fps
        if r.get("after"):
            a = to_frame(float(r["after"]["at"]), fps) / fps
            render_part(cfg, d, {**r, "overlay": None}, i, a, out, font)
            out2 = parts / f"{i + 1:03d}b.mp4"
            render_part(cfg, d, {**r, "visual": r["after"]}, i, secs - a, out2, font)
            files += [out, out2]
            continue
        render_part(cfg, d, r, i, secs, out, font)
        files.append(out)
    cl = parts / "closing.mp4"
    render_part(cfg, d, {"n": "closing", "visual": {"file": closing["file"], "type": "motion"}}, 0, closing["seconds"], cl, font)
    files.append(cl)
    (parts / "list.txt").write_text("".join(f"file '{f.name}'\n" for f in files))
    picture = d / "edit" / "picture.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(parts / "list.txt"), "-c", "copy", str(picture)], "joining the rows", cfg)
    total = duration(picture)
    # sound: the voice untouched, the music bed under it
    music = pick_music(cfg, mood or ("explain" if plan.get("kicker") else "curious"), total)
    target = float(bcfg.get("loudness", -14))
    ins, fl, mix = [], [], []
    if vpath:
        ins += ["-i", str(vpath)]
        fl.append(f"[{len(ins) // 2 - 1}:a]aresample=48000,apad=whole_dur={total:.3f}[vo]")
        mix.append("[vo]")
    if music:
        gain = (target + music["bed"]) - music["lufs"]
        ins += ["-stream_loop", "-1", "-i", str(music["file"])]
        k = len([x for x in ins if x == "-i"]) - 1
        fl.append(f"[{k}:a]aresample=48000,atrim=0:{total:.3f},volume={gain:.1f}dB,afade=t=in:d=1.5,afade=t=out:st={max(total - 3, 0):.3f}:d=3[mu]")
        mix.append("[mu]")
        keep = [x for x in credits(d) if x.get("kind") != "music"]   # one cut, one music credit: the last build's
        write_json(d / "credits.json", keep)
        by = re.search(r'^"[^"]*"\s*(.+?),?\s+licensed', music["credit"] or "")
        add_credit(d, {"kind": "music", "file": f"music/{music['file'].name}", "title": music["title"], "author": by.group(1) if by else "",
                       "licence": _cc(music["credit"])[0],
                       "licence_url": _cc(music["credit"])[1], "source": "music library", "note": music["credit"], "used_for": f"music bed ({music['mood']})"})
    if not mix:
        ins += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        fl.append(f"[0:a]atrim=0:{total:.3f}[mx]")
    elif len(mix) == 1:
        fl.append(f"{mix[0]}anull[mx]")
    else:
        fl.append(f"{''.join(mix)}amix=inputs=2:normalize=0:duration=first,loudnorm=I={target}:TP=-1.5:LRA=11[mx]")
    audio = d / "edit" / "sound.m4a"
    run(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", ";".join(fl), "-map", "[mx]", "-t", f"{total:.3f}", "-c:a", "aac", "-b:a", "192k",
         "-ar", "48000", "-ac", "2", str(audio)], "the sound", cfg)
    name = slug(d.name, 8)
    film = d / "edit" / f"{name}-cut.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(picture), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "copy", "-shortest",
         "-movflags", "+faststart", str(film)], "the film", cfg)
    text, sub_problems = srt(plan["rows"])
    (d / "edit" / f"{name}.en.srt").write_text(text, encoding="utf-8")
    problems = playable(film) + sub_problems
    sheet = frame_sheet(film, d / "edit" / f"{name}-frames.jpg", count=12, cfg=cfg)
    write_screenplay_md(d, plan)
    write_json(d / "edit" / "screenplay.json", plan)
    shown = sorted({(r.get("visual") or {}).get("file") for r in plan["rows"] if r.get("visual")})
    rep = {"film": f"edit/{film.name}", "subtitles": f"edit/{name}.en.srt", "screenplay": "edit/screenplay.md", "frames": f"edit/{sheet.name}",
           "seconds": round(duration(film), 2), "rows": len(plan["rows"]), "voice": str(vpath) if vpath else None, "spoken_until": round(spoken, 2),
           "music": {"title": music["title"], "mood": music["mood"], "bed_lu": music["bed"]} if music else None, "shown": shown,
           "problems": problems, "look": "to do",
           "note": "" if vpath else "B-roll cut at the speaking pace, music at its bed level; give the voice to lay it under the pictures"}
    desc = description_inputs(d, plan.get("chapters") or [], str(conf(cfg).get("voice_note") or ""))
    rep["description"] = {"file": "edit/description-inputs.md", "problems": desc["problems"]}
    write_json(d / "edit" / "edit.json", rep)
    note_step(d, "edit", ok=not problems, film=rep["film"], problems=problems)
    if not problems:   # the scratch goes once the cut has passed its check
        shutil.rmtree(parts, ignore_errors=True)
    return rep
