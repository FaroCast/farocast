"""Checks on the finished film (never on the plan), the subtitle check, and the plan check made before a render.

    shots(film)            every frame decoded and every change of shot found, whatever the picture shows (a face, a title,
                           an empty ground, black); every shot under `short_shot` seconds is grouped into an event, scored and
                           shown on a frame strip. A flash shows a picture unlike the ones on either side; a fade or a wipe lies
                           between them
    strip(film, first, n)  n frames from frame `first` exactly, on one picture, each with its frame number and time
    subtitles(srt, words)  order, overlaps, a cue that ends before it starts, too short or long, lines and characters per line,
                           characters a second, gaps; with the word times, a cue whose words are said elsewhere or after it ends
    screen_text(film)      on-screen text (tesseract) every few seconds: web addresses outside the show's allow list, banned and
                           internal words, labels that speak of the speaker in the third person
    plan(plan)             before a render: long stretches of the speaker alone, the speaker back between two pictures too
                           briefly, and the film-excerpt policy (no original sound unless marked, the line as text, the source);
                           with check.visual_rules, a definition or quote without its source, and flags for an insert without
                           `why`, a plain text box and a card over the word cap

Each returns {"ok": ..., "problems": [...], ...}; nothing here changes a film. Settings: videokit.check.
"""
from __future__ import annotations

import csv
import io
import pathlib
import re
import subprocess
from typing import Any, Dict, List, Optional, Sequence

from videokit.jobs import VideoKitError, conf, fps_of, seek

SW, SH = 64, 36          # the size every frame is compared at


def _c(cfg: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return conf(cfg or {}).get("check") or {}


def _hms(f: int, fps: float) -> str:
    t = f / fps
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def _decode(film: pathlib.Path, w: int, h: int, first: int = 0, count: int = 0, fps: float = 30.0, pix: str = "gray"):
    """Frames as numpy arrays, one by one, from frame `first` exactly (every decoded frame, none repeated or dropped)."""
    import numpy as np
    ch = 3 if pix == "rgb24" else 1
    cmd = ["ffmpeg", "-v", "error", "-nostdin", *seek(first, fps), "-i", str(film), *(["-frames:v", str(count)] if count else []),
           "-vf", f"scale={w}:{h}:flags=area", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", pix, "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size = w * h * ch
    try:
        while True:
            b = p.stdout.read(size * 256)
            if not b:
                break
            a = np.frombuffer(b[: len(b) // size * size], np.uint8).reshape(-1, h, w, ch) if ch == 3 else \
                np.frombuffer(b[: len(b) // size * size], np.uint8).reshape(-1, h, w)
            yield from a
    finally:
        p.stdout.close()
        p.wait()


def strip(film: pathlib.Path, first: int, count: int, out: pathlib.Path, width: int = 320, cols: int = 8,
          fps: Optional[float] = None) -> pathlib.Path:
    """Exact frames on one picture, each labelled with its number and its time, to look at a short shot frame by frame."""
    from PIL import Image, ImageDraw
    fps = fps or fps_of(film)
    first = max(0, int(first))
    h = width * 9 // 16
    frames = list(_decode(film, width, h, first, count, fps, "rgb24"))
    if not frames:
        raise VideoKitError(f"no frame {first} in {film.name}")
    rows = (len(frames) + cols - 1) // cols
    img = Image.new("RGB", (cols * width, rows * (h + 16)), (30, 30, 30))
    dr = ImageDraw.Draw(img)
    for i, fr in enumerate(frames):
        x, y = (i % cols) * width, (i // cols) * (h + 16)
        img.paste(Image.fromarray(fr), (x, y + 16))
        dr.text((x + 3, y + 2), f"f{first + i} {_hms(first + i, fps)}", fill=(255, 255, 0))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=85)
    return out


# ---------- short shots and flashes ----------

def changes(film: pathlib.Path, fps: Optional[float] = None):
    """The change of every frame from the one before it (mean over a 64x36 grey copy, 0 to 255), streamed."""
    import numpy as np
    prev, d = None, []
    for f in _decode(film, SW, SH, fps=fps or fps_of(film)):
        x = f.astype(np.int16)
        d.append(0.0 if prev is None else float(np.abs(x - prev).mean()))
        prev = x
    return np.array(d)


def cuts(d, level: float = 12.0, hard: float = 40.0) -> List[int]:
    """Frames that start a new shot: a change large in itself and against the motion around it (the median of 31 frames),
    so fast movement inside a clip is not a cut, or any change over `hard`."""
    import numpy as np
    if len(d) < 2:
        return [0]
    pad = np.pad(d, 15, mode="edge")
    med = np.median(np.lib.stride_tricks.sliding_window_view(pad, 31), axis=1)[: len(d)]
    c = ((d > level) & (d > 3 * med + 2)) | (d > hard)
    c[0] = True
    return [int(i) for i in np.flatnonzero(c)]


def _score(film: pathlib.Path, a: int, b: int, fps: float) -> Dict[str, float]:
    """How new the frames a..b-1 are against the frame before and the frame after: the smaller of the two differences
    (high for a flash) and what is left after the best blend of the two (low for a fade or a dissolve)."""
    import numpy as np
    fr = [f.astype(np.float32) for f in _decode(film, SW, SH, max(0, a - 1), b - a + 2, fps)]
    if len(fr) < 3:
        return {"novelty": 0.0, "blend": 0.0}
    pre, post, mid = fr[0], fr[-1], fr[1:-1]
    nov, res = [], []
    for m in mid:
        nov.append(float(np.minimum(np.abs(m - pre), np.abs(m - post)).mean()))
        dd = pre - post
        den = float((dd * dd).sum())
        al = float(np.clip(((m - post) * dd).sum() / den, 0, 1)) if den > 0 else 0.5
        res.append(float(np.abs(m - (al * pre + (1 - al) * post)).mean()))
    return {"novelty": round(max(nov), 1), "blend": round(max(res), 1)}


def shots(film: pathlib.Path, out: Optional[pathlib.Path] = None, cfg: Optional[Dict[str, Any]] = None,
          designed: Sequence[Sequence[int]] = ()) -> Dict[str, Any]:
    """Every shot of the finished film; every run of shots under `short_shot` s as an event with a frame strip in `out`.
    A flash (one to three frames unlike both neighbours by `flash_novelty`) or a shot of one or two frames that is not a blend
    fails, unless it lies inside a `designed` range of frames (an effect chosen on purpose). Longer short shots, fades and wipes
    are listed to look at."""
    c = _c(cfg)
    fps = fps_of(film)
    d = changes(film, fps)
    n = len(d)
    if not n:
        raise VideoKitError(f"no frame could be decoded from {film.name}")
    starts = cuts(d, float(c.get("cut_level", 12)), float(c.get("hard_cut", 40)))
    spans = list(zip(starts, starts[1:] + [n]))
    short = max(1, int(round(float(c.get("short_shot", 0.5)) * fps)))
    events: List[List[int]] = []
    for a, b in spans:
        if b - a < short and 0 < a and b < n:
            if events and a <= events[-1][1]:
                events[-1][1] = b
            else:
                events.append([a, b])
    flash = float(c.get("flash_novelty", 18))
    rows, problems = [], []
    for k, (a, b) in enumerate(events):
        s = _score(film, a, b, fps)
        # unlike both neighbours and no blend of them (a dissolve frame is unlike both too, but it is their blend): up to three
        # frames that is a flash and fails (one frame is enough to be seen); longer, a short shot to look at on its strip
        new = min(s["novelty"], s["blend"]) >= flash
        kind = ("flash" if b - a <= 3 else "short shot") if new else "one or two frames" if b - a <= 2 and s["blend"] >= 3 else "fade or wipe"
        chosen = any(x <= a and b <= y for x, y in designed)
        row = {"from": a, "to": b, "frames": b - a, "at": _hms(a, fps), "seconds": round((b - a) / fps, 3), "kind": kind, **s, "designed": chosen}
        if out:
            row["strip"] = str(strip(film, max(0, a - 4), b - a + 8, pathlib.Path(out) / f"event-{k + 1:03d}-f{a}.jpg", fps=fps))
        rows.append(row)
        if kind in ("flash", "one or two frames") and not chosen:
            problems.append(f"{row['at']} (frame {a}): {kind}, {b - a} frame(s)")
    return {"ok": not problems, "frames": n, "fps": fps, "shots": len(spans), "events": rows, "problems": problems}


# ---------- subtitles ----------

def _t(s: str) -> float:
    h, m, r = s.strip().replace(".", ",").split(":")
    sec, _, ms = r.partition(",")
    return int(h) * 3600 + int(m) * 60 + int(sec) + int((ms or "0").ljust(3, "0")[:3]) / 1000


def parse_srt(text: str) -> List[Dict[str, Any]]:
    cues = []
    for blk in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = blk.split("\n")
        if len(lines) < 2 or "-->" not in lines[1]:
            cues.append({"n": lines[0] if lines else "?", "bad": True, "lines": lines})
            continue
        a, b = lines[1].split("-->")
        cues.append({"n": lines[0].strip(), "start": _t(a), "end": _t(b), "lines": lines[2:]})
    return cues


_W = re.compile(r"[^\w']+")


def _nw(w: str) -> str:
    return _W.sub("", w.lower())


def subtitles(text: str, words: Sequence[Sequence[Any]] = (), cfg: Optional[Dict[str, Any]] = None, vertical: bool = False,
              fps: float = 30.0) -> Dict[str, Any]:
    """The subtitle rules (videokit.check.subtitles) on an SRT's text, and with `words` ([(word, start, end), ...], for
    example footage.words() of the finished film) whether each cue is shown while its words are said."""
    r = {"line": 42, "lines": 2, "cps": 20, "shortest": 0.833, "longest": 7.0, "gap_frames": 2, "match": 0.5, **(_c(cfg).get("subtitles") or {})}
    most = int(r["lines"]) + (1 if vertical else 0)
    cues, problems = parse_srt(text), []
    ws = [(_nw(str(w)), float(s), float(e)) for w, s, e in words]
    prev = None
    for k, c in enumerate(cues):
        say = f"cue {c['n']}"
        if c.get("bad"):
            problems.append(f"{say}: not a cue (number, time line, text)")
            continue
        if str(c["n"]) != str(k + 1):
            problems.append(f"{say}: numbered out of order (should be {k + 1})")
        a, b, lines = c["start"], c["end"], c["lines"]
        dur, chars = b - a, sum(len(x) for x in lines)
        if dur <= 0:
            problems.append(f"{say}: ends before it starts, players refuse the file")
        elif dur < float(r["shortest"]):
            problems.append(f"{say}: shown {dur:.2f} s (at least {r['shortest']})")
        if dur > float(r["longest"]):
            problems.append(f"{say}: shown {dur:.2f} s (at most {r['longest']})")
        if dur > 0 and chars / dur > float(r["cps"]):
            problems.append(f"{say}: {chars / dur:.1f} characters a second (at most {r['cps']})")
        if len(lines) > most:
            problems.append(f"{say}: {len(lines)} lines (at most {most})")
        problems += [f"{say}: a line of {len(x)} characters (at most {r['line']})" for x in lines if len(x) > int(r["line"])]
        if prev:
            if a < prev["start"]:
                problems.append(f"{say}: starts before cue {prev['n']}")
            elif a < prev["end"] - 1e-6:
                problems.append(f"{say}: overlaps cue {prev['n']} by {prev['end'] - a:.2f} s")
            elif a - prev["end"] < int(r["gap_frames"]) / fps - 1e-6:
                problems.append(f"{say}: {a - prev['end']:.3f} s after cue {prev['n']} (at least {r['gap_frames']} frames)")
        prev = c
        cw = [w for w in (_nw(x) for x in " ".join(lines).split()) if w]
        if ws and cw and dur > 0:
            heard = {w for w, s, _ in ws if a - 0.6 <= s <= b + 0.6}
            share = sum(1 for w in cw if w in heard) / len(cw)
            c["match"] = round(share, 2)
            if share < float(r["match"]):
                problems.append(f"{say}: only {share:.0%} of its words are said while it is shown; timed at the wrong place?")
            else:
                last = next((e for w, s, e in ws if w == cw[-1] and a <= s <= b + 3), None)
                if last is not None and last > b + 0.5:
                    problems.append(f"{say}: ends {last - b:.1f} s before its last word is said")
    return {"ok": not problems, "cues": len(cues), "problems": problems}


# ---------- on-screen text ----------

ADDRESS = re.compile(r"(https?://\S+|www\.\S+|\b[\w-]+(\.[\w-]+)*\.(com|org|net|io|es|pk|tv|eu|gov|edu|uk|ai|dev|me|co|in|info|ly)\b(/\S*)?)", re.I)
INTERNAL = [r"\b[\w-]+\.(md|json|ya?ml|py|srt|tsv|csv|txt|mp4|mov|wav|png|jpe?g)\b", r"\bTODO\b", r"\bFIXME\b", r"\bplaceholder\b", r"\bdraft\b"]
THIRD = [r"\b{name}'s\b", r"\bas {name} \w+", r"\b{name} (says|said|recalls|remembers|explains|tells)\b", r"\b(his|her|their) own words\b"]


def text_problems(lines: Sequence[str], cfg: Optional[Dict[str, Any]] = None, allow: Sequence[str] = ()) -> List[str]:
    """What may not stand on screen, in lines of read text: an address outside the allow list (a show's own banner), a
    banned or internal word, a label about the speaker in the third person (names in videokit.check.ocr.speaker)."""
    o = _c(cfg).get("ocr") or {}
    ok = [a.lower() for a in list(o.get("allow_addresses") or []) + list(allow) if a]
    banned = [re.compile(r"\b" + re.escape(w) + r"\b", re.I) for w in o.get("banned") or []]
    internal = [re.compile(p, re.I) for p in (o.get("internal") if o.get("internal") is not None else INTERNAL)]
    names = [n for n in o.get("speaker") or [] if n]
    third = [re.compile(p.replace("{name}", re.escape(n)), re.I) for p in (o.get("third_person") or THIRD)
             for n in (names if "{name}" in p else [""])]
    out = []
    for ln in lines:
        for m in ADDRESS.finditer(ln):
            if not any(a in m.group(0).lower() for a in ok):
                out.append(f"web address \"{m.group(0)}\" in \"{ln}\"")
        out += [f"banned \"{p.pattern[2:-2]}\" in \"{ln}\"" for p in banned if p.search(ln)]
        out += [f"internal \"{m.group(0)}\" in \"{ln}\"" for p in internal for m in [p.search(ln)] if m]
        out += [f"third person \"{m.group(0)}\" in \"{ln}\"" for p in third for m in [p.search(ln)] if m]
    return out


def read_text(image: pathlib.Path, least: float = 40.0) -> List[str]:
    """The lines tesseract reads in a picture (sparse text, words under `least` confidence left out)."""
    r = subprocess.run(["tesseract", str(image), "-", "--psm", "11", "tsv"], capture_output=True, text=True, timeout=120)
    rows = list(csv.DictReader(io.StringIO(r.stdout), delimiter="\t", quoting=csv.QUOTE_NONE))
    lines: Dict[tuple, List[str]] = {}
    for w in rows:
        t = (w.get("text") or "").strip()
        try:
            good = t and float(w.get("conf") or -1) >= least
        except ValueError:
            good = False
        if good:
            lines.setdefault((w["block_num"], w["par_num"], w["line_num"]), []).append(t)
    return [" ".join(v) for v in lines.values()]


def screen_text(film: pathlib.Path, work: pathlib.Path, cfg: Optional[Dict[str, Any]] = None, allow: Sequence[str] = ()) -> Dict[str, Any]:
    """One frame every `every` seconds (videokit.check.ocr.every), doubled in size and read; every hit with its time and its
    frame kept in `work` to look at. Frames already read in `work` are not read again (a stopped check resumes)."""
    import shutil
    if not shutil.which("tesseract"):
        raise VideoKitError("tesseract is not installed on this computer (the OCR check needs it)")
    o = _c(cfg).get("ocr") or {}
    every = float(o.get("every", 2.0))
    work.mkdir(parents=True, exist_ok=True)
    if not (work / "done").is_file():
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(film), "-vf", f"fps=1/{every},scale=iw*2:ih*2", "-q:v", "2",
                        str(work / "%06d.jpg")], check=True, timeout=7200)
        (work / "done").write_text("frames\n")
    hits = []
    for f in sorted(work.glob("[0-9]*.jpg")):
        seen = f.with_suffix(".txt")
        if not seen.is_file():
            seen.write_text("\n".join(read_text(f)), encoding="utf-8")
        lines = [x for x in seen.read_text(encoding="utf-8").splitlines() if x.strip()]
        t = (int(f.stem) - 1) * every
        hits += [{"at": f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:04.1f}", "frame": str(f), "problem": p}
                 for p in text_problems(lines, cfg, allow)]
    return {"ok": not hits, "frames_read": len(list(work.glob("[0-9]*.txt"))), "hits": hits,
            "problems": [f"{h['at']}: {h['problem']}" for h in hits]}


# ---------- the plan, before a render ----------

def plan(p: Dict[str, Any], cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A film plan of the speaker's recording with pictures over it, in whole frames:
        {"fps": 30, "frames": 5400, "inserts": [{"from": 0, "to": 90, "kind": "photo", "file": "...", "source": "..."},
          {"from": ..., "to": ..., "kind": "film", "source": "Title (year), owner", "line": "the quoted line", "sound": false}]}
    An insert with "overlay": true (a lower third, a jargon box) leaves the speaker visible. Flags (to cover) each stretch of the
    speaker alone of `face_only` s or more; fails when the speaker comes back between two pictures for less than
    `face_between` s, on a time that is not a whole frame, and on a film or game excerpt that breaks the excerpt policy.
    With `visual_rules` on, every insert may say `why` (the spoken words it relates to or explains) and `text` (its words on
    screen): a `definition` or `quote` without `source` fails, and an insert without `why`, a `text` kind (a plain text box)
    and a card over `text_words` words (`long_words` for a definition or quote) are flagged."""
    c = _c(cfg)
    fps = float(p.get("fps") or conf(cfg or {}).get("fps") or 30)
    total = p.get("frames")
    problems, flags = [], []
    ins = sorted(p.get("inserts") or [], key=lambda x: (x.get("from", 0), x.get("to", 0)))
    for x in ins:
        name = x.get("file") or x.get("source") or x.get("kind") or "an insert"
        for k in ("from", "to"):
            if not isinstance(x.get(k), int) or isinstance(x.get(k), bool):
                problems.append(f"{name}: {k} is {x.get(k)!r}, not a whole frame number")
        if x.get("kind") in ("film", "game"):
            if x.get("sound") and not str(x.get("exception") or "").strip():
                problems.append(f"{name}: plays the {x['kind']}'s own sound; mute it, or mark it as an exception with the reason")
            if not str(x.get("line") or "").strip():
                problems.append(f"{name}: the line it stands for is not on screen as text (line)")
            if not str(x.get("source") or "").strip():
                problems.append(f"{name}: the source is not on screen (source)")
            if x.get("mirror") or x.get("pitch") or float(x.get("speed") or 1) != 1:
                problems.append(f"{name}: sped up, mirrored or pitch-shifted; excerpts play as they are")
        if x.get("kind") == "show":   # a show clip shows the host with the guest, and the show's own logo and line
            if not x.get("host"):
                problems.append(f"{name}: a show clip shows the host with the guest, never the guest alone (host: true)")
            if not x.get("logo"):
                problems.append(f"{name}: the show's logo and news line stay in the clip (logo: true)")
            if not str(x.get("source") or "").strip():
                problems.append(f"{name}: the source is not on screen (source)")
        trim = x.get("trim", 0)
        if not isinstance(trim, int) or trim < 0:
            problems.append(f"{name}: trim is {trim!r}, not a whole number of frames")
        elif trim and not str(x.get("trim_why") or "").strip():
            problems.append(f"{name}: starts {trim} frames into the piece; a piece plays from its first frame unless trim_why says why")
    if c.get("visual_rules"):
        problems_v, flags_v = visual_rules(ins, c)
        problems += problems_v
        flags += flags_v
    ids = [x["id"] for x in ins if x.get("id")]
    problems += [f"insert id {i} is used twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
    for ch in p.get("changes") or []:   # one timing authority: every change of a time or a piece says who made it and why
        if not str(ch.get("why") or "").strip() or not str(ch.get("step") or "").strip():
            problems.append(f"change of {ch.get('id')} ({ch.get('field')}) has no step or no reason; use retime or replace")
        if ch.get("field") == "file" and ch.get("old") and not ch.get("kept"):
            problems.append(f"{ch.get('old')} was replaced without being kept for shorts; use replace")
    es = p.get("end_screen") or {}
    bare = set(c.get("no_end_screens") or ["rumble", "vimeo", "substack"]) & {str(h).lower() for h in p.get("hosts") or []}
    if es and bare:
        problems += [f"end-screen box {k + 1} is empty, and {', '.join(sorted(bare))} draw no end screen over it; fill it"
                     for k, b in enumerate(es.get("boxes") or []) if not b.get("fill")]
    if problems:
        return {"ok": False, "problems": problems, "flags": flags}
    cover = []
    for x in ins:
        if x.get("overlay"):
            continue
        if cover and x["from"] <= cover[-1][1]:
            cover[-1][1] = max(cover[-1][1], x["to"])
        else:
            cover.append([x["from"], x["to"]])
    end = int(total) if total else (cover[-1][1] if cover else 0)
    longest, between = float(c.get("face_only", 20)) * fps, float(c.get("face_between", 2.0)) * fps
    edges = [0] + [v for a, b in cover for v in (a, b)] + [end]
    for k in range(0, len(edges), 2):
        a, b = edges[k], edges[k + 1]
        if b - a >= longest:
            flags.append(f"{_hms(a, fps)} to {_hms(b, fps)}: {(b - a) / fps:.0f} s of the speaker alone; cover it with a fitting picture")
        elif 0 < b - a < between and 0 < k < len(edges) - 2:
            problems.append(f"{_hms(a, fps)}: the speaker comes back for {(b - a) / fps:.2f} s between two pictures "
                            f"(at least {between / fps:.1f} s, or join the pictures)")
    return {"ok": not problems, "problems": problems, "flags": flags}


def _words(t: Any) -> int:
    return len(" ".join(t if isinstance(t, (list, tuple)) else [str(t or "")]).split())


def visual_rules(ins: Sequence[Dict[str, Any]], c: Dict[str, Any]) -> tuple:
    """The plan side of choosing a visual: a definition or quote names its source (for a saying with no author found, the
    source is "Proverb" or "Old saying"); every insert says `why`; words on screen stay under the cap; a plain text box is
    a last resort. Returns (problems, flags)."""
    problems, flags, missing = [], [], []
    short, long_ = int(c.get("text_words", 12)), int(c.get("long_words", 30))
    for x in ins:
        name = x.get("id") or x.get("file") or x.get("kind") or "an insert"
        kind = str(x.get("kind") or "")
        if kind in ("definition", "quote") and not str(x.get("source") or "").strip():
            problems.append(f"{name}: a {kind} card names its source on screen (source; \"Proverb\" for a saying with no author)")
        if not x.get("overlay") and not str(x.get("why") or "").strip():
            missing.append(str(name))
        n, cap = _words(x.get("text")), long_ if kind in ("definition", "quote") else short
        if n > cap:
            flags.append(f"{name}: {n} words on screen (at most {cap}); show key words beside a picture, or split it")
        if kind == "text":
            flags.append(f"{name}: a plain text box; try icons, a photo, a diagram or a split card first")
    if missing:
        flags.append(f"{len(missing)} inserts do not say which words they relate to (why): {', '.join(missing[:8])}"
                     + (" ..." if len(missing) > 8 else ""))
    return problems, flags


# ---------- the finished film against its plan ----------

def first_frames(film: pathlib.Path, p: Dict[str, Any], base: pathlib.Path, fps: float, limit: float = 20.0) -> List[str]:
    """Each full-frame motion piece (kind "motion", or "full_frame": true) must show its own first frame (or frame `trim`)
    where the plan places it: a piece whose opening was skipped starts late and leaves an empty gap."""
    import numpy as np
    out = []
    for x in p.get("inserts") or []:
        if x.get("overlay") or not (x.get("kind") == "motion" or x.get("full_frame")) or not x.get("file"):
            continue
        f = (base / x["file"]) if not pathlib.Path(x["file"]).is_absolute() else pathlib.Path(x["file"])
        if not f.is_file():
            out.append(f"{x['file']}: the piece is not there to compare")
            continue
        a = next(iter(_decode(film, SW, SH, int(x["from"]), 1, fps)), None)
        b = next(iter(_decode(f, SW, SH, int(x.get("trim") or 0), 1, fps_of(f))), None)
        if a is None or b is None:
            continue
        d = float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())
        if d > limit:
            out.append(f"{_hms(int(x['from']), fps)}: {x['file']} does not start on its frame {int(x.get('trim') or 0)} (difference {d:.0f})")
    return out


def end_boxes(film: pathlib.Path, p: Dict[str, Any], fps: float, flat: float = 6.0) -> List[str]:
    """On a host that draws no end screen, the end-screen boxes must not be empty: each box (x, y, w, h in pixels of
    plan["size"], default 1920x1080, or as fractions) is read one second into the end screen; a flat box is empty."""
    import numpy as np
    es = p.get("end_screen") or {}
    if not es.get("boxes"):
        return []
    W, H = p.get("size") or [1920, 1080]
    fr = next(iter(_decode(film, 480, 270, int(es.get("from", 0)) + int(fps), 1, fps)), None)
    if fr is None:
        return ["the end screen could not be read"]
    out = []
    for k, b in enumerate(es["boxes"]):
        sx, sy = (480, 270) if max(b["x"], b["y"], b["w"], b["h"]) <= 1 else (480 / W, 270 / H)
        x0, y0 = int(b["x"] * sx), int(b["y"] * sy)
        box = fr[y0:y0 + max(1, int(b["h"] * sy)), x0:x0 + max(1, int(b["w"] * sx))]
        if box.size and float(np.std(box)) < flat:
            out.append(f"end-screen box {k + 1} is empty on the film; fill it for hosts without end screens")
    return out


def _level(film: pathlib.Path, start: float, seconds: float, rate: int = 16000):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{max(0.0, start):.3f}", "-t", f"{seconds:.3f}", "-i", str(film),
                          "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.int16)


def cuts_heard(film: pathlib.Path, frames: Sequence[int], fps: float, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Every cut of the finished film, by its sound: it sits at the quietest moment near it (within 150 ms), and, with
    faster-whisper installed, no word runs across it and no word is said twice over it. Without faster-whisper only the
    sound level is checked, and the report says so."""
    import numpy as np
    c = _c(cfg)
    ratio, floor = float(c.get("cut_ratio", 4)), float(c.get("cut_floor", 300))
    model = None
    if c.get("whisper", True):
        try:
            from faster_whisper import WhisperModel
            model = WhisperModel(str(c.get("whisper_model") or "small"), device="cpu", compute_type="int8")
        except Exception:  # not installed, or no model: the level check alone
            model = None
    problems = []
    for f in frames:
        t = int(f) / fps
        start = max(0.0, t - 2.0)
        a = _level(film, start, 4.0)
        if not len(a):
            continue
        k = 160
        lv = np.abs(a[: len(a) // k * k].astype(np.float32)).reshape(-1, k).mean(axis=1)   # per 10 ms
        i = int(round((t - start) * 100))
        if 0 <= i < len(lv):
            near = lv[max(0, i - 15):i + 16]
            here = float(lv[max(0, i - 1):i + 2].mean())
            if here > floor and here > ratio * float(near.min()):
                q = (int(np.argmin(near)) + max(0, i - 15) - i) * 10
                problems.append(f"{_hms(int(f), fps)}: the cut is not at the quietest moment (level {here:.0f}, {near.min():.0f} at {q:+d} ms)")
        if model is None:
            continue
        segs, _ = model.transcribe(a.astype(np.float32) / 32768, word_timestamps=True, vad_filter=False)
        ws = [(_nw(w.word), w.start + start, w.end + start, w.word.strip()) for s in segs for w in (s.words or [])]
        for w, s, e, raw in ws:
            if s < t - 0.08 and e > t + 0.08:
                problems.append(f"{_hms(int(f), fps)}: the cut falls inside the word \"{raw}\"")
        for (w1, _, e1, raw), (w2, s2, _, _) in zip(ws, ws[1:]):
            if w1 and w1 == w2 and e1 <= t + 0.1 and s2 >= t - 0.1:
                problems.append(f"{_hms(int(f), fps)}: \"{raw}\" is said twice over the cut")
    return {"ok": not problems, "cuts": len(frames), "whisper": model is not None, "problems": problems}
