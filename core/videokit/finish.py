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
from typing import Any, Dict, List, Optional, Tuple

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
