"""Recorded footage: a speaker's own take becomes a clean cut, retakes and dead air out, every word whole.

    words()       the word list of a transcript (faster-whisper words.json: segments with words w, s, e)
    candidates()  places worth a look: "sorry" restarts, a run of words said twice, long pauses
    paper_edit()  the cuts a person (or a model) chose, as word numbers, read back as text so they can be checked
    spans()       the parts of the recording that stay, each cut placed in the quietest moment near the word boundary
    render()      one ffmpeg pass: picture from the film, sound from the film or a mastered voice, a 30 ms fade at each cut

The paper edit is a JSON file kept beside the topic, so the same cut can be made again, by hand or by a small model:
    {"film": "...mp4", "words": "...words.json", "voice": "...flac", "pause": 0.6,
     "cuts": [{"from": 52, "to": 60, "why": "retake"}], "holds": [{"after": 1288, "hold": 1.0}]}
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import wave
from typing import Any, Dict, List, Optional, Sequence, Tuple

Word = Tuple[str, float, float]
_NORM = re.compile(r"[^\w']+")


def words(path: pathlib.Path) -> List[Word]:
    d = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    return [(x["w"].strip(), float(x["s"]), float(x["e"])) for s in d["segments"] for x in s.get("words", [])]


def _n(w: str) -> str:
    return _NORM.sub("", w.lower())


def candidates(ws: Sequence[Word], longest: int = 8, pause: float = 3.0) -> List[Dict[str, Any]]:
    """Where a retake probably is. Only a list to look at: the choice of what to cut stays with a person."""
    out: List[Dict[str, Any]] = []
    t = [_n(w) for w, _, _ in ws]
    for i, w in enumerate(t):
        if w == "sorry":
            out.append({"at": i, "time": ws[i][1], "kind": "sorry"})
        if i and ws[i][1] - ws[i - 1][2] > pause:
            out.append({"at": i, "time": ws[i][1], "kind": "pause", "seconds": round(ws[i][1] - ws[i - 1][2], 1)})
    i = 0
    while i < len(t):  # the same 1 to 8 words said twice in a row
        for n in range(longest, 0, -1):
            if t[i:i + n] == t[i + n:i + 2 * n] and all(t[i:i + n]):
                out.append({"at": i, "time": ws[i][1], "kind": "repeat", "words": " ".join(w for w, _, _ in ws[i:i + n])})
                i += n - 1
                break
        i += 1
    return sorted(out, key=lambda x: x["at"])


def paper_edit(ws: Sequence[Word], cuts: Sequence[Dict[str, Any]], around: int = 6) -> List[Dict[str, Any]]:
    """Each cut read back: what goes, and how the sentence reads once it is gone."""
    gone = _gone(ws, cuts)
    rows = []
    for c in sorted(cuts, key=lambda c: c["from"]):
        a, b = c["from"], c["to"]
        before = [w for w, *_ in ws[max(0, a - around):a]]
        after = [ws[j][0] for j in range(b + 1, min(len(ws), b + 1 + around * 2)) if j not in gone][:around]
        rows.append({"from": a, "to": b, "time": round(ws[a][1], 1), "why": c.get("why", ""),
                     "cut": " ".join(w for w, *_ in ws[a:b + 1]), "reads": " ".join(before) + " | " + " ".join(after)})
    return rows


def _gone(ws: Sequence[Word], cuts: Sequence[Dict[str, Any]]) -> set:
    g = set()
    for c in cuts:
        if not (0 <= c["from"] <= c["to"] < len(ws)):
            raise ValueError(f"cut {c} is outside the {len(ws)} words")
        g.update(range(c["from"], c["to"] + 1))
    return g


def loudness(wav: pathlib.Path, step: float = 0.01) -> List[float]:
    """Mean absolute level per 10 ms of a 16-bit mono WAV, for finding the quietest moment at a cut."""
    import numpy as np
    with wave.open(str(wav)) as f:
        rate, a = f.getframerate(), np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16)
    k = int(rate * step)
    a = np.abs(a[: len(a) // k * k].astype(np.float32)).reshape(-1, k).mean(axis=1)
    return a.tolist()


def _quiet(level: Optional[List[float]], lo: float, hi: float, step: float = 0.01) -> float:
    """The quietest 10 ms between lo and hi (seconds); the middle if no level was given."""
    if not level or hi - lo < 2 * step:
        return (lo + hi) / 2
    i, j = max(0, int(lo / step)), min(len(level), int(hi / step))
    if j <= i:
        return (lo + hi) / 2
    k = min(range(i, j), key=lambda x: level[x])
    return k * step + step / 2


def spans(ws: Sequence[Word], cuts: Sequence[Dict[str, Any]], end: float, pause: float = 0.6,
          holds: Sequence[Dict[str, Any]] = (), level: Optional[List[float]] = None,
          lead: float = 0.35, tail: float = 1.0, pauses: Optional[Dict[str, float]] = None) -> List[Tuple[float, float]]:
    """Parts of the recording that stay, in order. Between two kept words the silence is at most `pause` seconds, or with
    `pauses` the length for the word's punctuation (see `room`), or the hold given after that word; a cut sits in the quietest
    moment of the silence, never inside a word."""
    gone, hold = _gone(ws, cuts), {h["after"]: float(h["hold"]) for h in holds}
    keep = [i for i in range(len(ws)) if i not in gone]
    if not keep:
        return []
    out: List[List[float]] = [[max(0.0, ws[keep[0]][1] - lead), 0.0]]
    for i, j in zip(keep, keep[1:]):
        a_end, b_start = ws[i][2], ws[j][1]
        room = hold.get(i, room_after(ws[i][0], pauses, pause))
        if j == i + 1 and b_start - a_end <= room:
            continue  # spoken on, nothing to cut
        # the next word said after word i (kept or not) and the last word said before word j bound the silences we may use
        nxt, prv = ws[i + 1][1] if i + 1 < len(ws) else end, ws[j - 1][2]
        half = room / 2
        out[-1][1] = _quiet(level, a_end + 0.04, min(nxt, a_end + max(half, 0.08) + 0.15)) if nxt - a_end > 0.12 else a_end + 0.02
        out[-1][1] = max(out[-1][1], a_end + 0.02)
        s = _quiet(level, max(prv, b_start - max(half, 0.08) - 0.15), b_start - 0.04) if b_start - prv > 0.12 else b_start - 0.02
        out.append([min(s, b_start - 0.02), 0.0])
        if out[-1][0] < out[-2][1]:  # the two words were too close for a gap: join them where they meet
            out[-2][1] = out[-1][0] = (out[-2][1] + out[-1][0]) / 2
    out[-1][1] = min(end, ws[keep[-1]][2] + tail)
    return [(round(a, 3), round(b, 3)) for a, b in out if b - a > 0.05]


PAUSES = {"stop": 0.85, "comma": 0.55, "word": 0.45}  # longest silence kept after a full stop, a comma, a word (natural speech, pauses/findings.md)


def room_after(word: str, pauses: Optional[Dict[str, float]], default: float) -> float:
    """The longest silence after this word: a sentence end breathes longer than a comma, a comma longer than a word in mid-phrase."""
    if not pauses:
        return default
    w = word.rstrip("\"')]")
    return pauses["stop"] if w.endswith((".", "?", "!")) else pauses["comma"] if w.endswith((",", ";", ":")) else pauses["word"]


def tighten(parts: Sequence[Tuple[float, float]], level: List[float], lead: float = 0.25, tail: float = 0.3,
            floor: float = 25.0, peak: float = 100.0, shortest: float = 0.08, step: float = 0.01,
            kept: Sequence[Tuple[float, float]] = (), removed: Sequence[Tuple[float, float]] = (),
            rooms: Sequence[Tuple[float, float]] = ()) -> List[Tuple[float, float]]:
    """Cut by the sound itself. A transcript stretches the first word after a pause over the silence before it, so a part
    can begin with seconds of dead air or a breath. Inside each part, speech is a run above `floor` that lasts `shortest`
    and peaks above `peak` (a breath or a click does not). Given the kept words (`kept`, start and end), a run counts
    when it falls in the last half second of one of them, or when it is loud, lies in a kept word and touches no removed
    word (`removed`): a quiet sentence ending stays, a breath or a scrap of a removed retake before a stretched word goes.
    Silence between runs is cut to lead + tail, or with `rooms` ([(end of a kept word, longest silence after it)]) to the
    silence that word's punctuation allows, so a sentence end keeps more room than a word in mid-phrase."""
    import bisect
    cores = sorted((max(s, e - 0.5), e) for s, e in kept)  # a stretched word is stretched at its start, not its end
    starts = [c[0] for c in cores]

    def hits(spans_: List[Tuple[float, float]], firsts: List[float], a: float, b: float) -> bool:
        i = bisect.bisect_right(firsts, b) - 1
        return any(spans_[j][1] >= a for j in range(max(0, i - 3), i + 1))

    whole, gone_ = sorted(kept), sorted(removed)
    wfirst, gfirst = [s for s, _ in whole], [s for s, _ in gone_]

    def in_kept_word(a: float, b: float) -> bool:
        if hits(cores, starts, a, b):
            return True
        loud = max(level[int(a / step):int(b / step) + 1] or [0.0]) > peak
        return loud and hits(whole, wfirst, a, b) and not hits(gone_, gfirst, a, b)

    room_at, room_len = [e for e, _ in sorted(rooms)], [r for _, r in sorted(rooms)]

    def room(off: float) -> float:  # the kept word that ends nearest before this sound stops sets the silence after it
        i = bisect.bisect_right(room_at, off + 0.3) - 1
        return room_len[i] if i >= 0 and off - room_at[i] < 0.8 else lead + tail

    out: List[Tuple[float, float]] = []
    k = max(1, int(round(shortest / step)))
    for a, b in parts:
        i, j = int(a / step), min(len(level), int(b / step))
        runs, s = [], None
        for x in range(i, j + 1):
            loud = x < j and level[x] > floor
            if loud and s is None:
                s = x
            elif not loud and s is not None:
                if x - s >= k and (in_kept_word(s * step, x * step) if cores else max(level[s:x]) > peak):
                    runs.append([s * step, x * step])
                s = None
        merged: List[List[float]] = []
        for r in runs:  # runs closer than the gap we would leave anyway stay together
            if merged and r[0] - merged[-1][1] <= room(merged[-1][1]) + 0.1:
                merged[-1][1] = r[1]
            else:
                merged.append(r)
        out += [(round(max(a, on - lead), 3), round(min(b, off + max(tail, room(off) - lead)), 3)) for on, off in merged]
    if out and parts:  # the room after the last word stays as spans() left it (a whole ending, then about a second)
        out[-1] = (out[-1][0], max(out[-1][1], parts[-1][1]))
    return out


def hold(parts: Sequence[Tuple[float, float]], ws: Sequence[Word], holds: Sequence[Dict[str, Any]], level: List[float],
         floor: float = 25.0, step: float = 0.01) -> List[Tuple[float, float]]:
    """A pause that carries meaning keeps its length: after word `after`, the part runs on in silence until the pause
    lasts `hold` seconds, never into the next sound (so a removed retake cannot come back)."""
    out = [list(p) for p in parts]
    for h in holds:
        t = ws[h["after"]][2]
        k = next((k for k, (a, b) in enumerate(out) if a <= t <= b + 0.5), None)
        if k is None or k + 1 >= len(out):
            continue
        gap = out[k + 1][0] - out[k][1] if out[k + 1][0] > out[k][1] else 0.0
        want = float(h["hold"]) - (out[k][1] - t) - min(gap, 0.25)  # silence already kept on both sides counts
        x = int(out[k][1] / step)
        while want > 0 and x < len(level) and level[x] <= floor and x * step < out[k + 1][0]:
            x, want = x + 1, want - step
        out[k][1] = round(x * step, 3)
    return [tuple(p) for p in out]


def drop(parts: Sequence[Tuple[float, float]], ranges: Sequence[Dict[str, Any]]) -> List[Tuple[float, float]]:
    """Take raw-time ranges out of the parts ({"from": s, "to": s}): retakes the transcript never wrote down have no word to cut by."""
    out = list(parts)
    for r in sorted(ranges, key=lambda r: r["from"]):
        lo, hi = float(r["from"]), float(r["to"])
        out = [q for a, b in out for q in ((a, min(b, lo)), (max(a, hi), b)) if q[1] - q[0] > 0.04]
    return out


def reach(parts: Sequence[Tuple[float, float]], level: List[float], ws: Sequence[Word], floor: float = 25.0,
          after: float = 0.12, before: float = 0.04, longest: float = 0.45, gap: float = 0.02,
          step: float = 0.01) -> List[Tuple[float, float]]:
    """Let every part end where the voice really stops and begin where it really starts. A transcript stamps a word's end
    early (wav2vec2 alignment put Whisper's ends a median 0.11 s late on a 100 min recording), and a part cut there loses
    the end of its last word ("proj-" for "project"). Each end moves on while the sound is above `floor`, then keeps
    `after` of its fade, each start moves back the same way and keeps `before`; neither passes the nearest word outside
    the part (a cut retake is never let back in) nor the neighbouring part, and neither moves more than `longest`."""
    import bisect
    ss, ends = [s for _, s, _ in ws], sorted((e, s) for _, s, e in ws)
    es = [e for e, _ in ends]
    n = len(level)

    def quiet(x: int) -> bool:
        return all(level[k] <= floor for k in range(max(0, x), min(n, x + 4)))

    out = [list(p) for p in parts]
    for i, (a, b) in enumerate(out):
        x = int(round(b / step))
        if not quiet(x) or not quiet(x - 3):                      # the voice sounds at the end or in its last 30 ms: follow it
            j = bisect.bisect_left(ss, b - 0.03)                  # the next word outside the part
            while j < len(ws) and ws[j][2] <= b + 0.02:
                j += 1
            nxt_s, nxt_e = (ws[j][1], ws[j][2]) if j < len(ws) else (b + longest, b + longest)
            wall = min(b + longest, out[i + 1][0] - gap if i + 1 < len(out) else b + longest)
            while x * step < min(nxt_e, wall) and not quiet(x):
                x += 1
            if quiet(x) and x * step < nxt_e:                     # it fell quiet before the next word ended: a pause, and the
                y = x                                             # transcript may have stretched that word back over it
                while y < n and quiet(y) and y * step < nxt_e:
                    y += 1
                bound = y * step - gap
            else:                                                 # running speech: the next word itself is the wall
                bound = nxt_s - gap
            end_ = max(b, min(x * step + after, bound, wall))
            if not quiet(int(round(end_ / step)) - 3):            # blocked by the next word while still sounding: cut in
                end_ = _quiet(level, b - 0.08, end_ + step, step)    # the quietest moment between the two words instead
            out[i][1] = round(end_, 3)
        x = int(round(a / step))
        if not quiet(x - 4) or not quiet(x):                      # the voice sounds before the start or in its first 40 ms
            k = bisect.bisect_right(es, a + 0.03) - 1             # the previous word outside the part
            while k >= 0 and ends[k][1] >= a - 0.02:
                k -= 1
            prv_s, prv_e = (ends[k][1], ends[k][0]) if k >= 0 else (a - longest, a - longest)
            wall = max(a - longest, out[i - 1][1] + gap if i else a - longest)
            while x * step > max(prv_s, wall) and not quiet(x - 4):
                x -= 1
            if quiet(x - 4) and x * step > prv_s:
                y = x
                while y > 0 and quiet(y - 4) and y * step > prv_s:
                    y -= 1
                bound = y * step + gap
            else:
                bound = prv_e + gap
            start_ = max(0.0, min(a, max(x * step - before, bound, wall)))
            if start_ > 0 and not quiet(int(round(start_ / step))):
                start_ = _quiet(level, start_ - step, a + 0.08, step)
            out[i][0] = round(start_, 3)
    return [(a, b) for a, b in out]


def close_gaps(parts: Sequence[Tuple[float, float]], ws: Sequence[Word], shortest: float = 0.1) -> List[Tuple[float, float]]:
    """Join two parts that are less than `shortest` apart and hold no word between them. Taking 20 ms out of running
    speech saves nothing, yet its fade dips the voice and its picture jumps a frame or two: a break the ear hears."""
    out: List[List[float]] = []
    for a, b in parts:
        if out and a - out[-1][1] < shortest and not any(out[-1][1] < (s + e) / 2 < a for _, s, e in ws):
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def on_frames(parts: Sequence[Tuple[float, float]], fps: float = 30.0) -> List[Tuple[float, float]]:
    """Each part starts and ends on a frame, so picture and sound are cut at the same instants and cannot drift apart."""
    q = [(round(a * fps) / fps, round(b * fps) / fps) for a, b in parts]
    return [(a, b) for a, b in q if b > a]


def shift(parts: Sequence[Tuple[float, float]], lag: Sequence[Sequence[float]], fps: float = 30.0,
          end: Optional[float] = None) -> List[Tuple[float, float]]:
    """Picture parts moved later by the camera's lag at that moment ([[t, seconds], ...], straight between points), in whole frames,
    so the lips meet the sound. The sound stays cut on its words; only the picture moves. A phone used as a webcam lags, and drifts."""
    if not lag:
        return list(parts)
    import math
    import numpy as np
    t, s = zip(*sorted(lag))
    out = []
    for a, b in parts:
        d = round(float(np.interp((a + b) / 2, t, s)) * fps) / fps
        if end is not None:
            d = min(d, math.floor((end - b) * fps + 1e-6) / fps)  # never past the film's last frame
        out.append((a + d, b + d))
    return out


def cut_sound(src: pathlib.Path, parts: Sequence[Tuple[float, float]], out: pathlib.Path, rate: int = 48000, fade: float = 0.03) -> pathlib.Path:
    """The kept parts of a sound file joined sample-exact, with a short fade on both sides of every join (no clicks)."""
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-f", "f32le", "-ac", "1", "-ar", str(rate), "-"],
                         check=True, capture_output=True).stdout
    a, n = np.frombuffer(raw, dtype=np.float32), int(rate * fade)
    ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
    pieces = []
    for s, e in parts:
        x = a[int(round(s * rate)):int(round(e * rate))].copy()
        if len(x) > 2 * n:
            x[:n] *= ramp
            x[-n:] *= ramp[::-1]
        pieces.append(x)
    y = np.clip(np.concatenate(pieces), -1.0, 1.0)
    with wave.open(str(out), "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(rate)
        f.writeframes((y * 32767).astype("<i2").tobytes())
    return out


def render(film: pathlib.Path, parts: Sequence[Tuple[float, float]], out: pathlib.Path, voice: Optional[pathlib.Path] = None,
           height: int = 1080, crf: int = 18, preset: str = "medium", fps: float = 30.0,
           lag: Sequence[Sequence[float]] = ()) -> pathlib.Path:
    """Picture: the kept frames of the film in one pass (select). Sound: the same instants of the voice (or the film's sound).
    A trim per part would make ffmpeg hold every later part in memory; select streams through once."""
    out, parts = pathlib.Path(out), on_frames(parts, fps)
    wav = cut_sound(voice or film, parts, out.with_suffix(".sound.wav"))
    if lag:
        end = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(film)],
                                   check=True, capture_output=True, text=True).stdout)
        parts = shift(parts, lag, fps, end)
    # half a frame either side: a frame's time can sit a hair below the part start it equals, and would be lost
    keep = "+".join(f"between(t,{a - 0.5 / fps:.4f},{b - 0.5 / fps:.4f})" for a, b in parts)
    scale = f",scale=-2:{height}" if height != 1080 else ""
    script = out.with_suffix(".filters.txt")
    script.write_text(f"[0:v]select='{keep}',setpts=N/({fps}*TB){scale},format=yuv420p[v]", encoding="utf-8")
    part = out.with_name(out.stem + ".part" + out.suffix)   # a render stopped halfway never sits under the film's name
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(film), "-i", str(wav), "-filter_complex_script", str(script),
                    "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-r", str(fps),
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(part)], check=True)
    wav.unlink()
    got = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(part)],
                                    check=True, capture_output=True, text=True).stdout)["streams"]
    lengths = {s["codec_type"]: float(s["duration"]) for s in got}
    if abs(lengths.get("video", 0) - lengths.get("audio", 0)) > 1.5 / fps:  # never hand over a film whose lips drift
        raise RuntimeError(f"picture {lengths.get('video')} s and sound {lengths.get('audio')} s differ: {part}")
    part.replace(out)
    return out


# ---------- smart render: only the changed stretches are encoded again ----------

def keyframes(film: pathlib.Path) -> Tuple[List[int], int]:
    """The frames that start a group of pictures (where a film can be split without encoding), and the number of frames."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts,flags", "-of", "csv=p=0", str(film)],
                       check=True, capture_output=True, text=True, timeout=1800)
    pk = sorted((int(a), "K" in b) for a, _, b in (ln.partition(",") for ln in r.stdout.split()) if a.lstrip("-").isdigit())
    return [i for i, (_, k) in enumerate(pk) if k], len(pk)


def splice_plan(film: pathlib.Path, changes: Sequence[Dict[str, Any]], fps: float = 30.0) -> Dict[str, Any]:
    """Which stretches of the film are encoded again for these changes ({"from": frame, "to": frame, "file": new picture}, the new
    picture replacing frames from..to-1, at any length) and from which second the sound must be mixed again. Each stretch runs
    from the keyframe at or before a change to the keyframe at or after it; the rest of the film is copied as it is."""
    keys, n = keyframes(film)
    if not keys:
        raise RuntimeError(f"{film}: no keyframes found")
    ch = sorted(changes, key=lambda c: c["from"])
    for c, nx in zip(ch, ch[1:] + [None]):
        if not (isinstance(c["from"], int) and isinstance(c["to"], int) and 0 <= c["from"] <= c["to"] <= n):
            raise ValueError(f"change {c}: from and to are whole frames inside the film's {n}")
        if nx and nx["from"] < c["to"]:
            raise ValueError(f"changes {c} and {nx} overlap")
    import bisect
    runs: List[Dict[str, Any]] = []
    for c in ch:
        a = keys[bisect.bisect_right(keys, c["from"]) - 1]
        k = bisect.bisect_left(keys, max(c["to"], c["from"] + 1))
        b = keys[k] if k < len(keys) else n
        if runs and a <= runs[-1]["to"]:
            runs[-1]["to"] = max(runs[-1]["to"], b)
            runs[-1]["changes"].append(c)
        else:
            runs.append({"from": a, "to": b, "changes": [c]})
    import math
    return {"frames": n, "keyframes": len(keys), "runs": runs, "sound_from": math.floor(ch[0]["from"] / fps) if ch else None,
            "encoded": sum(r["to"] - r["from"] for r in runs)}


def _enc_args(film: pathlib.Path) -> List[str]:
    v = next(s for s in json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(film)], check=True,
                                                  capture_output=True, text=True).stdout)["streams"] if s["codec_type"] == "video")
    prof = {"High": "high", "Main": "main", "Constrained Baseline": "baseline", "Baseline": "baseline"}.get(v.get("profile"), "high")
    lvl = v.get("level") or 40
    return ["-c:v", "libx264", "-profile:v", prof, "-level", f"{lvl / 10:.1f}", "-pix_fmt", "yuv420p", "-s", f"{v['width']}x{v['height']}"]


def splice(film: pathlib.Path, changes: Sequence[Dict[str, Any]], out: pathlib.Path, sound: Optional[pathlib.Path] = None,
           sound_from: Optional[float] = None, frames: Optional[int] = None, fps: Optional[float] = None,
           crf: int = 18, preset: str = "medium") -> Dict[str, Any]:
    """The film again with only its changed stretches encoded (see splice_plan); the rest is copied. The sound is the film's own,
    or with `sound` the film's own up to `sound_from` s and the new mix from there (the new file starts at that second), so only
    the sound after the first change is mixed again. Scratch lives beside `out` (<out>.parts), not in /tmp, and a stopped
    splice picks up the stretches it finished. Checked before it takes the name `out`: the frame count (`frames`, else the count
    the changes give), a clean decode, picture and sound of the same length."""
    from videokit.jobs import fps_of, frame_count, playable
    film, out = pathlib.Path(film), pathlib.Path(out)
    fps = fps or fps_of(film)
    pl = splice_plan(film, changes, fps)
    want = frames if frames is not None else pl["frames"] + sum(frame_count(pathlib.Path(c["file"])) - (c["to"] - c["from"]) for c in changes)
    if sound is None and want != pl["frames"]:
        raise ValueError("the film's length changes, so give the new sound (sound, sound_from)")
    work = out.with_name(out.name + ".parts")
    work.mkdir(parents=True, exist_ok=True)
    enc = _enc_args(film)
    # the pieces are MPEG-TS, which carry their own stream headers, so copied and encoded pieces join cleanly
    cut_at = sorted({x for r in pl["runs"] for x in (r["from"], r["to"])} - {0, pl["frames"]})
    copied = work / "copy.done"
    if not copied.is_file():
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(film), "-map", "0:v:0", "-c", "copy", "-f", "segment",
                        *(["-segment_frames", ",".join(map(str, cut_at))] if cut_at else []), "-segment_format", "mpegts",
                        "-reset_timestamps", "1", str(work / "seg%04d.ts")], check=True, timeout=7200)
        copied.write_text("ok\n")
    bounds = [0] + cut_at + [pl["frames"]]
    pieces = []
    for k, (a, b) in enumerate(zip(bounds, bounds[1:])):
        run = next((r for r in pl["runs"] if r["from"] == a), None)
        seg = work / f"seg{k:04d}.ts"
        if not run:
            pieces.append(seg)
            continue
        new = work / f"new{k:04d}.ts"
        key = json.dumps([run, crf, preset], sort_keys=True, default=str)
        if not (new.is_file() and new.with_suffix(".key").is_file() and new.with_suffix(".key").read_text() == key):
            ins, chain, labels, at, j = ["-i", str(seg)], [], [], 0, 0
            for c in run["changes"]:
                ins += ["-i", str(c["file"])]
                j += 1
                if c["from"] > a + at:
                    chain.append(f"[0:v]trim=start_frame={at}:end_frame={c['from'] - a},setpts=PTS-STARTPTS[o{j}]")
                    labels.append(f"[o{j}]")
                w, h = enc[enc.index("-s") + 1].split("x")
                chain.append(f"[{j}:v]fps={fps},scale={w}:{h},setsar=1,format=yuv420p,setpts=PTS-STARTPTS[n{j}]")
                labels.append(f"[n{j}]")
                at = c["to"] - a
            if b - a > at:
                chain.append(f"[0:v]trim=start_frame={at}:end_frame={b - a},setpts=PTS-STARTPTS[o{j + 1}]")
                labels.append(f"[o{j + 1}]")
            split = [x for x in chain if x.startswith("[0:v]")]
            if len(split) > 1:  # the old stretch feeds more than one piece
                names = [f"[s{i}]" for i in range(len(split))]
                chain = [f"[0:v]split={len(split)}{''.join(names)}"] + [x.replace("[0:v]", names[split.index(x)], 1) if x in split else x
                                                                      for x in chain]
            chain.append(f"{''.join(labels)}concat=n={len(labels)}:v=1:a=0[v]")
            tmp = new.with_name(new.stem + ".part.ts")
            subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *ins, "-filter_complex", ";".join(chain), "-map", "[v]", *enc,
                            "-preset", preset, "-crf", str(crf), "-r", str(fps), "-f", "mpegts", str(tmp)], check=True, timeout=7200)
            tmp.replace(new)
            new.with_suffix(".key").write_text(key)
        pieces.append(new)
    (work / "list.txt").write_text("".join(f"file '{p.name}'\n" for p in pieces))
    pic = work / "picture.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(work / "list.txt"), "-c", "copy",
                    "-r", str(fps), str(pic)], check=True, timeout=7200)
    part = out.with_name(out.stem + ".part" + out.suffix)
    if sound is None:
        snd = ["-i", str(film), "-map", "0:v", "-map", "1:a", "-c:a", "copy"]
    else:
        t = float(sound_from if sound_from is not None else pl["sound_from"] or 0)
        snd = ["-i", str(film), "-i", str(sound), "-filter_complex",
               f"[1:a]aresample=48000,atrim=0:{t:.6f},asetpts=PTS-STARTPTS[a];[2:a]aresample=48000,asetpts=PTS-STARTPTS[b];"
               "[a][b]concat=n=2:v=0:a=1[s]", "-map", "0:v", "-map", "[s]", "-c:a", "aac", "-b:a", "192k"]
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(pic), *snd, "-c:v", "copy", "-shortest", "-movflags", "+faststart",
                    str(part)], check=True, timeout=7200)
    got = frame_count(part)
    bad = [] if got == want else [f"{got} frames, the plan has {want}"]
    dec = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(part), "-f", "null", "-"], capture_output=True, text=True, timeout=7200)
    bad += [f"decode: {x}" for x in dec.stderr.strip().splitlines()[:5]]
    bad += playable(part)
    lengths = {s["codec_type"]: float(s.get("duration") or 0) for s in json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(part)],
        check=True, capture_output=True, text=True).stdout)["streams"]}
    if abs(lengths.get("video", 0) - lengths.get("audio", 0)) > 0.1:
        bad.append(f"picture {lengths.get('video')} s and sound {lengths.get('audio')} s differ")
    if bad:
        raise RuntimeError(f"the spliced film fails its check, kept as {part}: " + "; ".join(bad))
    part.replace(out)
    import shutil
    shutil.rmtree(work, ignore_errors=True)
    return {"film": str(out), "frames": got, "encoded_frames": pl["encoded"], "copied_frames": pl["frames"] - sum(r["to"] - r["from"] for r in pl["runs"]),
            "runs": [[r["from"], r["to"]] for r in pl["runs"]], "sound_from": None if sound is None else float(sound_from if sound_from is not None else pl["sound_from"])}


def main(argv: Optional[Sequence[str]] = None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="python -m videokit.footage", description=__doc__.split("\n")[0])
    p.add_argument("command", choices=["candidates", "read", "spans", "render"])
    p.add_argument("edit", help="the paper edit .json (for candidates: the words.json)")
    p.add_argument("--out", help="the film to write (render)")
    p.add_argument("--height", type=int, default=1080)
    p.add_argument("--preset", default="medium")
    a = p.parse_args(argv)
    if a.command == "candidates":
        print(json.dumps(candidates(words(pathlib.Path(a.edit))), indent=1))
        return 0
    e = json.loads(pathlib.Path(a.edit).read_text(encoding="utf-8"))
    base = pathlib.Path(a.edit).parent
    f = lambda k: (base / e[k]).resolve() if e.get(k) else None  # noqa: E731
    ws = words(f("words"))
    if a.command == "read":
        print(json.dumps(paper_edit(ws, e["cuts"]), indent=1, ensure_ascii=False))
        return 0
    from videokit.jobs import duration
    level = loudness(f("level")) if e.get("level") else None
    pauses = {**PAUSES, **e["pauses"]} if isinstance(e.get("pauses"), dict) else PAUSES if e.get("pauses") else None
    parts = spans(ws, e["cuts"], duration(f("film")), e.get("pause", 0.6), e.get("holds", ()), level, pauses=pauses)
    if level:
        gone = _gone(ws, e["cuts"])
        kept = [(s, t) for i, (_, s, t) in enumerate(ws) if i not in gone]
        removed = [(s, t) for i, (_, s, t) in enumerate(ws) if i in gone]
        rooms = [(t, room_after(w, pauses, 0.55)) for i, (w, _, t) in enumerate(ws) if i not in gone] if pauses else ()
        parts = hold(tighten(parts, level, kept=kept, removed=removed, rooms=rooms), ws, e.get("holds", ()), level)
    parts = drop(parts, e.get("drop", ()))
    if level:
        parts = close_gaps(reach(parts, level, ws), ws)
    if a.command == "spans":
        print(json.dumps({"parts": len(parts), "seconds": round(sum(b - x for x, b in parts), 1), "spans": parts,
                          "picture_lag": e.get("picture_lag", [])}))
        return 0
    render(f("film"), parts, pathlib.Path(a.out), f("voice"), a.height, preset=a.preset, lag=e.get("picture_lag", ()))
    print(json.dumps({"film": a.out, "parts": len(parts), "seconds": round(sum(b - x for x, b in parts), 1)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
