"""Audio editing and the branding check: measured by code, on this computer, with ffmpeg and Pillow.

    measure(path)                    loudness (LUFS), true peak, loudness range, length and the long pauses
    clean(path, out_dir, ...)        no pause of a voice recording longer than max_pause (shorter ones untouched), loudness to the target;
                                     a video keeps its picture and timing, only its loudness changes
    brand_kit(cfg)                   the brand of the settings, with what is missing or too faint to read
    brand_check(cfg, image, fmt)     an image's size against a format, and how much of it is in the brand's colours

Nothing here uploads or overwrites a source: every result is a new file.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Sequence, Tuple

AUDIO = (".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus")
VIDEO = (".mp4", ".mov", ".mkv", ".webm")


def _ffmpeg(args: List[str], timeout: float = 1800) -> subprocess.CompletedProcess:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is not installed on this computer")
    return subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *args], capture_output=True, text=True, timeout=timeout)


def _loudness(path: pathlib.Path) -> Dict[str, float]:
    r = _ffmpeg(["-i", str(path), "-vn", "-af", "loudnorm=print_format=json", "-f", "null", "-"])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr)
    if not m:
        raise RuntimeError(f"no sound could be measured in {path.name}: {r.stderr.strip()[-300:]}")
    j = json.loads(m.group(0))
    return {"lufs": float(j["input_i"]), "peak": float(j["input_tp"]), "range": float(j["input_lra"]),
            "threshold": float(j["input_thresh"]), "offset": float(j["target_offset"])}


def pauses(path: pathlib.Path, longer_than: float = 1.2, below_db: float = -40) -> List[Tuple[float, float]]:
    r = _ffmpeg(["-i", str(path), "-vn", "-af", f"silencedetect=n={below_db}dB:d={longer_than}", "-f", "null", "-"])
    st = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return [(round(max(0.0, a), 2), round(b, 2)) for a, b in zip(st, en)]


def _seconds(path: pathlib.Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, timeout=60)
    try:
        return round(float(r.stdout.strip()), 2)
    except ValueError:
        return 0.0


def measure(path: pathlib.Path, longer_than: float = 1.2) -> Dict[str, Any]:
    gaps = pauses(path, longer_than)
    return {"file": str(path), "seconds": _seconds(path), **_loudness(path), "long_pauses": len(gaps),
            "pause_seconds": round(sum(b - a for a, b in gaps), 2), "pauses": gaps[:50]}


def clean(path: pathlib.Path, out_dir: pathlib.Path, target: float = -14.0, peak: float = -1.5,
          max_pause: float = 1.2, below_db: float = -40) -> Dict[str, Any]:
    """A new file, never over the source: <stem>-clean.m4a for a recording, <stem>-clean.mp4 for a video. A pause up to
    max_pause stays as it was (a pause carries meaning); a longer one is cut down to max_pause, never removed."""
    if not 0.3 <= max_pause <= 10:
        raise ValueError("max_pause is between 0.3 and 10 seconds")
    video = path.suffix.lower() in VIDEO
    if not video and path.suffix.lower() not in AUDIO:
        raise ValueError(f"{path.name} is not a sound or video file Farocast reads ({', '.join(AUDIO + VIDEO)})")
    before = measure(path, max_pause)
    first = _loudness(path)  # two passes, so the loudness lands on the target and the sound is not squeezed
    norm = (f"loudnorm=I={target}:TP={peak}:LRA=11:measured_I={first['lufs']}:measured_TP={first['peak']}"
            f":measured_LRA={first['range']}:measured_thresh={first['threshold']}:offset={first['offset']}:linear=true")
    out_dir.mkdir(parents=True, exist_ok=True)
    if video:  # the picture and its timing stay as they are; cutting pauses in a film is a video edit
        out = out_dir / f"{path.stem}-clean.mp4"
        args = ["-y", "-i", str(path), "-map", "0:v?", "-map", "0:a", "-c:v", "copy", "-af", norm, "-ar", "48000",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
    else:
        out = out_dir / f"{path.stem}-clean.m4a"
        # ffmpeg 6: silence is kept up to stop_duration and the rest of the pause is dropped
        trim = f"silenceremove=stop_periods=-1:stop_duration={max_pause}:stop_threshold={below_db}dB:detection=rms"
        args = ["-y", "-i", str(path), "-vn", "-af", f"{trim},{norm}", "-ar", "48000", "-c:a", "aac", "-b:a", "192k", str(out)]
    r = _ffmpeg(args)
    if r.returncode or not out.is_file():
        raise RuntimeError(f"ffmpeg could not write {out.name}: {r.stderr.strip()[-400:]}")
    after = measure(out, max_pause + 0.1)
    on_target = abs(after["lufs"] - target) <= 1.0 and after["peak"] <= peak + 0.5
    return {"file": str(out), "before": before, "after": after, "on_target": on_target, "video": video, "max_pause": None if video else max_pause}


# ---------- branding ----------

def _hex(c: str) -> Optional[Tuple[int, int, int]]:
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(c or "").strip())
    return tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4)) if m else None  # type: ignore[return-value]


def _font_installed(family: str) -> Optional[bool]:
    if not family:
        return None
    if not shutil.which("fc-list"):
        return None
    r = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=30)
    return family.lower() in r.stdout.lower()


def brand_kit(cfg: Dict[str, Any]) -> Dict[str, Any]:
    from videokit import design as D
    b = D.brand(cfg)
    text, ground = _hex(b["text"]), [_hex(g) for g in b["ground"]]
    colours = {k: b[k] for k in ("ground", "line", "accent", "text", "muted", "ink")}
    faint = [f"text on ground {g} reads at {D.ratio(text, rgb):.1f} to 1 (4.5 needed)" for g, rgb in zip(b["ground"], ground)
             if text and rgb and D.ratio(text, rgb) < 4.5]
    missing = [f"{k} file {b[k]} is not there" for k in ("logo", "portrait", "head_font") if b.get(k) and not pathlib.Path(b[k]).is_file()]
    fonts = {k: b[k] for k in ("head_family", "body_family", "urdu_family")}
    missing += [f"font {f} is not installed" for k, f in fonts.items() if _font_installed(f) is False]
    unset = [k for k in ("name", "logo") if not b.get(k)]
    return {"name": b.get("name") or "", "colours": colours, "fonts": fonts, "logo": b.get("logo") or "", "portrait": b.get("portrait") or "",
            "faint": faint, "missing": missing, "unset": unset}


def brand_check(cfg: Dict[str, Any], image: pathlib.Path, fmt: str = "") -> Dict[str, Any]:
    """Size against a format (named, or the one of the same size), and the share of pixels near a brand colour."""
    from PIL import Image
    from videokit import design as D, jobs as J
    with Image.open(image) as im:
        w, h = im.size
        small = im.convert("RGB").resize((max(1, w // 8), max(1, h // 8)))
        px = list(small.getdata())
    sized = {k: v["size"] for k, v in D.FORMATS.items()}
    fmt = fmt or next((k for k, s in sized.items() if s == (w, h)), "")
    problems = []
    if fmt and fmt not in sized:
        raise ValueError(f"unknown format {fmt} ({', '.join(sized)})")
    if fmt and sized[fmt] != (w, h):
        want = sized[fmt]
        same_shape = abs(w / h - want[0] / want[1]) < 0.01
        problems.append(f"{w}x{h} is not {want[0]}x{want[1]} for {fmt}" + (" (same shape, so it can be scaled)" if same_shape else " (another shape: it would be cropped)"))
    b = D.brand(cfg)
    palette = [c for c in (_hex(x) for x in list(b["ground"]) + [b["line"], b["accent"], b["text"], b["muted"], b["ink"]]) if c]
    near = sum(1 for p in px if any(sum((a - c) ** 2 for a, c in zip(p, q)) <= 40 ** 2 for q in palette))
    share = round(near / max(1, len(px)), 3)
    if share < float((J.conf(cfg).get("brand_min_share") or 0.15)):
        problems.append(f"only {share:.0%} of the picture is in the brand's colours")
    return {"file": str(image), "size": [w, h], "format": fmt or None, "brand_share": share, "problems": problems, "ok": not problems}


# ---------- the sound check: raw footage and the finished film ----------

FIXES = {
    "clipping": "repair --fix declip; if the word still sounds torn, make a correction clip of the same words (patch)",
    "dropout": "repair --fix dropouts (short holes are filled from the sound around them); a hole over 30 ms lost sound: patch",
    "click": "repair --fix declick",
    "hum": "repair --fix denoise (it takes out the hum band and the steady noise)",
    "noise": "repair --fix denoise, lightly; a louder floor than this needs a better room or microphone",
    "level jump": "repair --fix ride, or match the two sides of the cut",
    "loudness": "clean (two-pass loudness to the target and the peak limit)",
    "music": "lower the music bed under speech (18 to 22 LU below the voice) or take it out where he talks without pause",
    "breath": "move the cut past the breath (footage reach and tighten) or cut the breath out",
}


def _pcm(path: pathlib.Path, rate: int = 48000, start: float = 0.0, seconds: float = 0.0):
    """The sound as mono float samples, read in one-minute blocks so a long film never sits whole in memory."""
    import numpy as np
    cmd = ["ffmpeg", "-v", "error", "-nostdin", *(["-ss", f"{start:.3f}"] if start else []), "-i", str(path),
           *(["-t", f"{seconds:.3f}"] if seconds else []), "-vn", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    block = rate * 60 * 4
    try:
        while True:
            b = p.stdout.read(block)
            if not b:
                break
            yield np.frombuffer(b[: len(b) // 4 * 4], np.float32)
    finally:
        p.stdout.close()
        p.wait()


def _group(times: List[float], within: float = 0.25) -> List[Tuple[float, float, int]]:
    out: List[List[float]] = []
    for t in sorted(times):
        if out and t - out[-1][1] <= within:
            out[-1][1], out[-1][2] = t, out[-1][2] + 1
        else:
            out.append([t, t, 1])
    return [(a, b, int(n)) for a, b, n in out]


def _db(x: float) -> float:
    import math
    return 20 * math.log10(max(x, 1e-9))


def sound_check(path: pathlib.Path, out_dir: Optional[pathlib.Path] = None, cuts: Sequence[float] = (), rate: int = 48000,
                target: float = -14.0, peak: float = -1.0, clip_seconds: float = 2.0, raw: bool = False) -> Dict[str, Any]:
    """Every fault a listener hears, with its time, a short clip (out_dir/clips) and its fix: clipping (flat tops), dropouts
    to digital silence inside sound, clicks and pops, hum (50 or 60 Hz over the floor), a high noise floor, a level jump at a
    cut (`cuts`, seconds), a breath right at a cut, and loudness and true peak. The noise floor counts only on a raw recording
    (`raw`), since in a finished film the music bed is the floor. The file is only read."""
    import numpy as np
    found: Dict[str, List[float]] = {k: [] for k in ("clipping", "dropout", "click")}
    frame = rate // 100                       # 10 ms
    rms: List[float] = []
    flat: List[float] = []                    # spectral flatness per 10 ms, for breaths
    quiet_spec = np.zeros(rate // 2 + 1)
    quiet_n = 0
    at = 0
    for x in _pcm(path, rate):
        t0 = at / rate
        a = np.abs(x)
        # clipping: three or more samples in a row at the top with no change between them
        top = a >= 0.985
        same = np.r_[False, np.abs(np.diff(x)) < 1e-5]
        run = top & same & np.r_[False, top[:-1]]
        found["clipping"] += list(t0 + np.flatnonzero(run[2:] & run[1:-1]) / rate)
        # dropouts: at least 1.5 ms of exact silence with sound within 20 ms on both sides
        z = np.flatnonzero(np.diff(np.r_[0, (a < 2e-5).astype(np.int8), 0]))
        for s, e in zip(z[::2], z[1::2]):
            if e - s >= 0.0015 * rate and s > 0 and e < len(x):
                w = int(0.02 * rate)
                if a[max(0, s - w):s].max(initial=0) > 0.003 and a[e:e + w].max(initial=0) > 0.003:
                    found["dropout"].append(t0 + s / rate)
        # clicks: a jump far larger than the sound around it
        d2 = np.abs(np.diff(x, 2))
        n = len(d2) // frame * frame
        if n:
            loc = np.repeat(np.median(d2[:n].reshape(-1, frame), axis=1), frame)
            hit = np.flatnonzero((d2[:n] > 0.25) & (d2[:n] > 30 * (loc + 1e-4)))
            found["click"] += list(t0 + hit / rate)
        m = len(x) // frame * frame
        blocks = x[:m].reshape(-1, frame)
        r = np.sqrt((blocks ** 2).mean(axis=1))
        rms += r.tolist()
        spec = np.abs(np.fft.rfft(blocks * np.hanning(frame), axis=1)) + 1e-9
        flat += (np.exp(np.log(spec).mean(axis=1)) / spec.mean(axis=1)).tolist()
        # hum: the spectrum of quiet seconds (room sound), where a steady tone stands out
        sec = len(x) // rate
        for k in range(sec):
            y = x[k * rate:(k + 1) * rate]
            ry = float(np.sqrt((y ** 2).mean()))
            if 1e-4 < ry < 0.01:
                quiet_spec += np.abs(np.fft.rfft(y * np.hanning(rate)))
                quiet_n += 1
        at += len(x)
    rms_a, flat_a = np.array(rms), np.array(flat)
    problems: List[Dict[str, Any]] = []

    def add(kind: str, a: float, b: float, what: str) -> None:
        problems.append({"kind": kind, "at": round(a, 2), "to": round(b, 2), "what": what, "fix": FIXES[kind]})

    for kind, label in (("clipping", "flat tops: the sound was clipped"), ("dropout", "a hole of digital silence"), ("click", "a click or pop")):
        for a, b, n in _group(found[kind]):
            add(kind, a, b, f"{label} ({n} place{'s' if n > 1 else ''})")
    live = rms_a[rms_a > 1e-5]
    floor = float(np.percentile(live, 10)) if len(live) else 0.0
    if raw and floor and _db(floor) > -50:
        add("noise", 0, at / rate, f"the noise floor sits at {_db(floor):.0f} dBFS (quieter than -50 is clean)")
    if quiet_n >= 2:
        s = quiet_spec / quiet_n
        for base in (50, 60):
            band = [s[h * base] for h in (1, 2, 3)]
            side = [np.median(s[h * base - 12:h * base - 4].tolist() + s[h * base + 4:h * base + 12].tolist()) for h in (1, 2, 3)]
            over = max(_db(b) - _db(c) for b, c in zip(band, side))
            if over > 15:
                add("hum", 0, at / rate, f"hum at {base} Hz, {over:.0f} dB over the room sound around it")
                break
    speech = float(np.percentile(live, 80)) if len(live) else 0.0
    for c in cuts:
        i = int(c * 100)
        before, after = rms_a[max(0, i - 20):i], rms_a[i:i + 20]
        if len(before) and len(after):
            b, a = float(np.percentile(before, 80)), float(np.percentile(after, 80))
            if min(a, b) > speech * 0.3 and abs(_db(a) - _db(b)) > 6:
                add("level jump", c, c, f"the level jumps {(_db(a) - _db(b)):+.0f} dB at the cut")
        near = slice(max(0, i - 30), i + 30)
        br = (flat_a[near] > 0.35) & (rms_a[near] > floor * 3) & (rms_a[near] < speech * 0.25)
        if br.sum() >= 15:   # 150 ms of soft noise-like sound within 300 ms of the cut
            add("breath", c, c, "a breath or throat sound right at the cut")
    try:
        loud = _loudness(path)
        if abs(loud["lufs"] - target) > 1.0 or loud["peak"] > peak + 0.5:
            add("loudness", 0, at / rate, f"{loud['lufs']:.1f} LUFS, true peak {loud['peak']:.1f} dBFS (want {target} LUFS, {peak} dBFS)")
    except RuntimeError:
        loud = {}
    if out_dir:
        cd = pathlib.Path(out_dir) / "clips"
        cd.mkdir(parents=True, exist_ok=True)
        for k, pr in enumerate(problems):
            if pr["to"] - pr["at"] > 30:   # a whole-file finding has no single place to hear
                continue
            s0 = max(0.0, pr["at"] - clip_seconds / 2)
            clip = cd / f"{k + 1:03d}-{pr['kind'].replace(' ', '-')}-{pr['at']:.2f}.m4a"
            _ffmpeg(["-y", "-ss", f"{s0:.3f}", "-t", f"{clip_seconds + pr['to'] - pr['at']:.3f}", "-i", str(path), "-vn", "-c:a", "aac", str(clip)])
            pr["clip"] = str(clip)
    return {"file": str(path), "seconds": round(at / rate, 2), "loudness": loud, "noise_floor_db": round(_db(floor), 1) if floor else None,
            "problems": problems, "ok": not problems}


def _mend(x, rate: int, longest: float = 0.03):
    """Holes of digital silence filled from the sound just before them, crossfaded into what follows (length unchanged, so
    the picture stays in step). Holes longer than `longest` are left: that sound is lost, and a correction clip says it again."""
    import numpy as np
    y = x.copy()
    z = np.flatnonzero(np.diff(np.r_[0, (np.abs(x) < 2e-5).astype(np.int8), 0]))
    left = []
    for s, e in zip(z[::2], z[1::2]):
        n = e - s
        if n < 0.0015 * rate or s == 0 or e >= len(x):
            continue
        if n > longest * rate:
            left.append(round(s / rate, 3))
            continue
        src = y[max(0, s - n):s]
        if len(src) < n:
            continue
        fill = src[::-1].copy()           # the mirror of the sound before: no jump at the start of the hole
        k = min(n, int(0.004 * rate))
        if k:
            ramp = np.linspace(0, 1, k, dtype=np.float32)
            fill[-k:] = fill[-k:] * (1 - ramp) + x[e:e + k] * ramp if e + k <= len(x) else fill[-k:]
        y[s:e] = fill
    return y, left


def repair(path: pathlib.Path, out: pathlib.Path, fixes: Sequence[str] = ("dropouts", "declip", "declick", "denoise", "ride"),
           rate: int = 48000) -> Dict[str, Any]:
    """A repaired copy; the original is never touched. dropouts (short holes filled), declip (adeclip), declick (adeclick),
    denoise (afftdn, light, after a high-pass under 80 Hz that takes the hum's floor), ride (a slow level ride between phrases).
    A video keeps its picture untouched; only its sound is replaced."""
    import numpy as np
    path, out = pathlib.Path(path), pathlib.Path(out)
    if out.resolve() == path.resolve():
        raise ValueError("the repair is a new file; the original stays as it is")
    unknown = set(fixes) - {"dropouts", "declip", "declick", "denoise", "ride"}
    if unknown:
        raise ValueError(f"unknown fixes {sorted(unknown)}")
    x = np.concatenate(list(_pcm(path, rate)) or [np.zeros(0, np.float32)])
    left: List[float] = []
    if "dropouts" in fixes:
        x, left = _mend(x, rate)
    chain = [f for f, on in (("adeclip", "declip" in fixes), ("adeclick", "declick" in fixes),
                             ("highpass=f=80,afftdn=nr=10:nf=-50", "denoise" in fixes), ("dynaudnorm=f=400:g=21:m=8", "ride" in fixes)) if on]
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.stem + ".part" + out.suffix)
    video = path.suffix.lower() in VIDEO
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-"]
    if video:
        cmd += ["-i", str(path), "-map", "1:v?", "-map", "0:a", "-c:v", "copy"]
    cmd += (["-af", ",".join(chain)] if chain else []) + (["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"] if part.suffix in (".mp4", ".m4a", ".mov")
                                                         else []) + [str(part)]
    r = subprocess.run(cmd, input=x.astype(np.float32).tobytes(), capture_output=True, timeout=7200)
    if r.returncode or not part.is_file():
        raise RuntimeError(f"the repair could not be written: {r.stderr.decode('utf-8', 'replace')[-400:]}")
    part.replace(out)
    return {"file": str(out), "original": str(path), "fixes": list(fixes), "filters": chain, "lost_sound_at": left,
            "note": "holes in lost_sound_at are too long to fill; say those words again with a correction clip" if left else ""}


# ---------- music: the step that chooses it, and its place under the voice ----------

def mood_of(text: str, cfg: Dict[str, Any]) -> str:
    """The music's mood from what is said: the mood whose words (videokit.music.mood_words) the text names most, else the default."""
    mc = ((cfg.get("videokit") or {}).get("music") or {})
    words = re.findall(r"[a-z']+", text.lower())
    score = {m: sum(words.count(w.lower()) for w in ws) for m, ws in (mc.get("mood_words") or {}).items()}
    best = max(score.items(), key=lambda kv: kv[1], default=(None, 0))
    return best[0] if best[1] else str(mc.get("default_mood") or "explain")


def music_under_speech(voice: pathlib.Path, music: pathlib.Path, under: float = 18.0, heavy: float = 0.85, rate: int = 16000) -> Dict[str, Any]:
    """Music against the voice it sits under (both as separate files, same start): while he speaks the bed stays `under` dB below
    the voice, and where he talks without pause (speech in more than `heavy` of 10 s) there is no music at all."""
    import numpy as np
    v = np.concatenate(list(_pcm(voice, rate)) or [np.zeros(1, np.float32)])
    m = np.concatenate(list(_pcm(music, rate)) or [np.zeros(1, np.float32)])
    n = min(len(v), len(m)) // (rate // 10) * (rate // 10)
    rv = np.sqrt((v[:n].reshape(-1, rate // 10) ** 2).mean(1)) + 1e-9
    rm = np.sqrt((m[:n].reshape(-1, rate // 10) ** 2).mean(1)) + 1e-9
    talking = rv > max(np.percentile(rv, 60) * 0.25, 1e-4)
    loud = talking & (20 * np.log10(rv / rm) < under) & (rm > 1e-4)
    problems = [{"kind": "music", "at": round(a / 10, 1), "to": round(b / 10, 1), "what": "music less than "
                 f"{under:.0f} dB under the voice", "fix": FIXES["music"]} for a, b, _ in _group(list(np.flatnonzero(loud).astype(float)), 5)
                if b - a >= 5]
    for k in range(0, len(rv) - 100, 100):
        if talking[k:k + 100].mean() > heavy and (rm[k:k + 100] > 1e-3).mean() > 0.5:
            problems.append({"kind": "music", "at": k / 10, "to": (k + 100) / 10, "what": "music under ten seconds of speech without a pause",
                             "fix": FIXES["music"]})
    return {"ok": not problems, "problems": problems}


def music_plan(plan: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """The plan's music (plan["music"]: [{id or theme, from, to, mood}]) against the cleared list: every track is in the library
    or a fixed theme, a comic track plays only under the mood "fun", and two neighbouring pieces never share a track."""
    mc = ((cfg.get("videokit") or {}).get("music") or {})
    lib_file = pathlib.Path(str(mc.get("library") or "")).expanduser()
    tracks = ((json.loads(lib_file.read_text(encoding="utf-8")) if lib_file.is_file() else {}).get("tracks") or {})
    themes = mc.get("themes") or {}
    problems = []
    rows = sorted(plan.get("music") or [], key=lambda m: m.get("from", 0))
    for m in rows:
        name = m.get("theme") or m.get("id") or "a track"
        if m.get("theme"):
            if m["theme"] not in themes:
                problems.append(f"{name}: not a fixed theme ({', '.join(sorted(themes)) or 'none set'})")
        elif m.get("id") not in tracks:
            problems.append(f"{name}: not in the cleared list; only tracks with saved terms are used")
        elif tracks[m["id"]].get("comic") and m.get("mood") != "fun":
            problems.append(f"{name}: a comic track plays only under a real joke (mood fun)")
    for a, b in zip(rows, rows[1:]):
        if (a.get("id") or a.get("theme")) == (b.get("id") or b.get("theme")) and not a.get("theme"):
            problems.append(f"{a.get('id')}: the same track twice in a row; take the next least used one")
    return {"ok": not problems, "problems": problems, "tracks": len(rows)}
