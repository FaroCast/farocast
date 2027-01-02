"""The speaker's voice model: a registry of its versions, the clean speech that trains it, and correction clips made with it.

Registry (videokit.voice.registry, a JSON file with no audio in it): one entry per model version, with its training data
(manifest paths and SHA-256), language (a code such as en, or mixed, each kept apart), base model, date, where the weights live, and its
scores on a fixed test script (speaker similarity, word error rate, a listening note). A version becomes the current one only
when it scores better than the current one of the same speaker and language.

Correction clips (patch): when a recorded word or short phrase is torn, dropped or corrupted and repair cannot save it, the
same words are said again with the current model, matched to the recording's loudness and room, fitted to the slot, and
checked by Whisper and by speaker similarity. Only the words the speaker said, never new words. Every patch is logged, and
the description then carries the voice note and the synthetic-content flag. Use it only for a voice whose owner agreed."""
from __future__ import annotations

import json
import pathlib
import re
import shlex
import subprocess
from typing import Any, Dict, List, Optional, Sequence

from .jobs import VideoKitError, conf, now, read_json, sha256, write_json

AUDIO = (".wav", ".flac", ".mp3", ".m4a", ".ogg", ".opus")


def _lang_ok(language: str) -> bool:
    return language == "mixed" or bool(re.fullmatch(r"[a-z]{2,3}", language or ""))


def _vc(cfg: Dict[str, Any]) -> Dict[str, Any]:
    return conf(cfg).get("voice") or {}


def _reg_file(cfg: Dict[str, Any]) -> pathlib.Path:
    p = _vc(cfg).get("registry")
    if not p:
        raise VideoKitError("no voice registry is set (videokit.voice.registry)")
    return pathlib.Path(str(p)).expanduser()


def registry(cfg: Dict[str, Any]) -> Dict[str, Any]:
    return read_json(_reg_file(cfg), None) or {"models": []}


def _norm(w: str) -> str:
    return re.sub(r"[^\w']+", "", w.lower())


def manifest(folder: pathlib.Path, out: pathlib.Path, language: str, source: str = "") -> Dict[str, Any]:
    """A list of the audio files of a training set, with size, length and SHA-256 (out, JSON lines). The audio stays where it is."""
    if not _lang_ok(language):
        raise VideoKitError("language is a code such as en or es, or mixed; each is kept apart")
    rows, total = [], 0.0
    for f in sorted(p for p in pathlib.Path(folder).rglob("*") if p.suffix.lower() in AUDIO):
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)],
                           capture_output=True, text=True)
        secs = float(r.stdout.strip() or 0)
        total += secs
        rows.append({"file": str(f), "bytes": f.stat().st_size, "seconds": round(secs, 3), "sha256": sha256(f), "language": language,
                     "source": source})
    out = pathlib.Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return {"manifest": str(out), "sha256": sha256(out), "files": len(rows), "minutes": round(total / 60, 2), "language": language}


def add(cfg: Dict[str, Any], entry: Dict[str, Any]) -> Dict[str, Any]:
    """Register a model version. Needs id, speaker, language, base, where and data (a list of manifests)."""
    need = [k for k in ("id", "speaker", "language", "base", "where", "data") if not entry.get(k)]
    if need:
        raise VideoKitError(f"a model version needs {', '.join(need)}")
    if not _lang_ok(entry["language"]):
        raise VideoKitError("language is a code such as en or es, or mixed")
    reg = registry(cfg)
    if any(m["id"] == entry["id"] for m in reg["models"]):
        raise VideoKitError(f"{entry['id']} is already registered")
    e = {"status": "candidate", "date": now()[:10], "scores": {}, **entry}
    reg["models"].append(e)
    write_json(_reg_file(cfg), reg)
    return e


def _get(reg: Dict[str, Any], mid: str) -> Dict[str, Any]:
    m = next((m for m in reg["models"] if m["id"] == mid), None)
    if m is None:
        raise VideoKitError(f"no model {mid} in the registry")
    return m


def current(cfg: Dict[str, Any], speaker: str, language: str) -> Optional[Dict[str, Any]]:
    return next((m for m in registry(cfg)["models"] if m["speaker"] == speaker and m["language"] == language and m["status"] == "current"), None)


def score(cfg: Dict[str, Any], mid: str, similarity: Optional[float] = None, wer: Optional[float] = None, note: str = "",
          script: str = "") -> Dict[str, Any]:
    """Scores on the fixed test script: speaker similarity (higher is better), word error rate in % (lower is better), a note."""
    reg = registry(cfg)
    m = _get(reg, mid)
    s = m.setdefault("scores", {})
    s.update({k: v for k, v in (("similarity", similarity), ("wer", wer), ("note", note), ("script", script)) if v not in (None, "")})
    s["scored"] = now()
    write_json(_reg_file(cfg), reg)
    return m


def better(new: Dict[str, Any], old: Optional[Dict[str, Any]], margin: float = 0.005) -> Dict[str, Any]:
    """New beats old when its error rate (word error rate, or letter error rate where that is what both were scored by) is no
    higher and its similarity no lower, and one of the two is clearly better."""
    ns = new.get("scores") or {}
    err = "wer" if ns.get("wer") is not None else "cer"
    if ns.get("similarity") is None or ns.get(err) is None:
        return {"better": False, "why": "the new version has no similarity or error rate yet"}
    if not old:
        return {"better": True, "why": "there is no current version"}
    os_ = old.get("scores") or {}
    if os_.get("script") and ns.get("script") and os_["script"] != ns["script"]:
        return {"better": False, "why": "the two were scored on different test scripts"}
    ds = ns["similarity"] - float(os_.get("similarity", 0))
    dw = float(os_[err]) - ns[err] if os_.get(err) is not None else 0.0   # the old one has no such score: similarity decides
    ok = ds >= -margin and dw >= 0 and (ds > margin or dw > 0.5)
    return {"better": ok, "why": f"similarity {ds:+.3f}, {err} {-dw:+.1f} points against {old['id']}"}


def promote(cfg: Dict[str, Any], mid: str, force_why: str = "") -> Dict[str, Any]:
    """Make a version the current one of its speaker and language, only when it is better (or with the reason it is not)."""
    reg = registry(cfg)
    m = _get(reg, mid)
    old = next((x for x in reg["models"] if x["speaker"] == m["speaker"] and x["language"] == m["language"] and x["status"] == "current"), None)
    verdict = better(m, old)
    if not verdict["better"] and not force_why.strip():
        raise VideoKitError(f"{mid} is not promoted: {verdict['why']}")
    if old:
        old["status"] = "retired"
    m["status"], m["promoted"] = "current", now()
    m["promoted_why"] = force_why.strip() or verdict["why"]
    write_json(_reg_file(cfg), reg)
    return {"current": mid, "retired": old["id"] if old else None, "why": m["promoted_why"]}


def retrain_due(cfg: Dict[str, Any], speaker: str, language: str, manifests: Sequence[pathlib.Path]) -> Dict[str, Any]:
    """Enough new clean speech to retrain: minutes in the given manifests that the current version was not trained on."""
    cur = current(cfg, speaker, language)
    seen = {d.get("sha256") for d in (cur or {}).get("data", [])}
    new = 0.0
    for mf in manifests:
        mf = pathlib.Path(mf)
        if sha256(mf) in seen:
            continue
        new += sum(json.loads(x).get("seconds", 0) for x in mf.read_text(encoding="utf-8").splitlines() if x.strip()) / 60
    need = float(_vc(cfg).get("retrain_minutes", 30))
    return {"new_minutes": round(new, 1), "need": need, "due": new >= need, "current": (cur or {}).get("id")}


def train_command(cfg: Dict[str, Any], mid: str, language: str, manifests: Sequence[str]) -> str:
    """The training command, filled in from videokit.voice.train_command; it is printed, not run, so it can wait for a free GPU."""
    t = str(_vc(cfg).get("train_command") or "")
    if not t:
        raise VideoKitError("no training command is set (videokit.voice.train_command)")
    return t.format(id=shlex.quote(mid), language=shlex.quote(language), manifests=" ".join(shlex.quote(str(m)) for m in manifests))


# ---------- clean speech from new raw footage ----------

def gather(recording: pathlib.Path, words_file: pathlib.Path, out: pathlib.Path, language: str, speaker: str = "",
           bad: Sequence[Sequence[float]] = (), shortest: float = 3.0, longest: float = 15.0, prob: float = 0.8) -> Dict[str, Any]:
    """Clips of 3 to 15 s of the speaker alone, from a repaired recording and its word times (Whisper JSON, segments with words
    {w, s, e, p} and an optional segment "speaker"): segments of other speakers, words below `prob`, and the spans in `bad`
    (music, faults the sound check found, retakes) are left out. Writes out/clips/*.wav and out/train.jsonl (audio, text)."""
    if not _lang_ok(language):
        raise VideoKitError("language is a code such as en or es, or mixed")
    d = json.loads(pathlib.Path(words_file).read_text(encoding="utf-8"))
    out = pathlib.Path(out)
    (out / "clips").mkdir(parents=True, exist_ok=True)
    rows, n = [], 0
    hit = lambda a, b: any(a < y and b > x for x, y in bad)  # noqa: E731
    for s in d.get("segments") or []:
        if speaker and s.get("speaker") and s["speaker"] != speaker:
            continue
        ws = [w for w in s.get("words") or [] if w.get("w", "").strip()]
        if not ws:
            continue
        a, b = float(ws[0]["s"]), float(ws[-1]["e"])
        if not (shortest <= b - a <= longest) or hit(a - 0.2, b + 0.2):
            continue
        if sum(float(w.get("p", 1)) for w in ws) / len(ws) < prob:
            continue
        n += 1
        clip = out / "clips" / f"{n:05d}.wav"
        r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{max(0, a - 0.15):.3f}", "-t", f"{b - a + 0.3:.3f}",
                            "-i", str(recording), "-vn", "-ac", "1", "-ar", "48000", str(clip)], capture_output=True)
        if r.returncode:
            continue
        rows.append({"audio": str(clip), "text": " ".join(w["w"].strip() for w in ws), "language": language,
                     "source": str(recording), "start": round(a, 3), "end": round(b, 3)})
    (out / "train.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return {"clips": len(rows), "minutes": round(sum(r["end"] - r["start"] for r in rows) / 60, 2), "list": str(out / "train.jsonl")}


# ---------- correction clips ----------

def _said(words_file: pathlib.Path, start: float, end: float) -> List[str]:
    d = json.loads(pathlib.Path(words_file).read_text(encoding="utf-8"))
    return [w["w"].strip() for s in d.get("segments") or [] for w in s.get("words") or []
            if float(w["s"]) >= start - 0.05 and float(w["e"]) <= end + 0.05]


def _run(template: str, **kw: Any) -> str:
    cmd = template.format(**{k: shlex.quote(str(v)) for k, v in kw.items()})
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=1800)
    if r.returncode:
        raise VideoKitError(f"the command failed: {r.stderr.strip()[-300:]}")
    return r.stdout.strip()


def _lufs(path: pathlib.Path, start: float = 0.0, seconds: float = 0.0) -> float:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *(["-ss", f"{start:.3f}", "-t", f"{seconds:.3f}"] if seconds else []),
                        "-i", str(path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    return float(m[-1]) if m else -23.0


def _secs(path: pathlib.Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def patch(film: pathlib.Path, start: float, end: float, text: str, out: pathlib.Path, cfg: Dict[str, Any], why: str,
          words_file: Optional[pathlib.Path] = None, speaker: str = "", language: str = "en", log: Optional[pathlib.Path] = None,
          room: Optional[pathlib.Path] = None) -> Dict[str, Any]:
    """A correction clip of `text` for the slot start..end of the film's sound, in the current model of the speaker and language.
    With the recording's word times, the text must be exactly the words said in that slot. The clip is fitted to the slot
    (at most 12 % faster or slower), brought to the loudness of the two seconds around it, laid over the room sound, and checked:
    Whisper hears the same words (when faster-whisper is installed) and the similarity command scores it at or above
    videokit.voice.patch_similarity. Logged in `log` (default <film>.patches.json) with where, why and which model."""
    vc = _vc(cfg)
    if not why.strip():
        raise VideoKitError("a correction clip needs the reason the recording could not be repaired")
    if words_file:
        said = _said(words_file, start, end)
        if [_norm(w) for w in text.split()] != [_norm(w) for w in said]:
            raise VideoKitError(f"a correction clip says only the words that were said there: \"{' '.join(said)}\", not \"{text}\"")
    model = current(cfg, speaker or str(vc.get("speaker") or ""), language)
    if not model:
        raise VideoKitError(f"no current voice model for {speaker or vc.get('speaker')} in {language}; register and promote one first")
    say = str(vc.get("say_command") or "")
    if not say:
        raise VideoKitError("no synthesis command is set (videokit.voice.say_command)")
    out = pathlib.Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    raw = out.with_name(out.stem + ".raw.wav")
    _run(say, text=text, out=raw, model=model["where"], id=model["id"], language=language)
    slot, got = end - start, _secs(raw)
    if got <= 0:
        raise VideoKitError("the model gave no sound")
    tempo = got / slot
    problems = []
    if not 0.88 <= tempo <= 1.12:
        problems.append(f"the clip is {got:.2f} s for a slot of {slot:.2f} s; say it again or widen the slot to a pause")
    tempo = min(1.12, max(0.88, tempo))
    target = _lufs(film, max(0.0, start - 1.0), slot + 2.0)
    bed = []
    if room and pathlib.Path(room).is_file():
        bed = ["-stream_loop", "-1", "-i", str(room)]
    fc = f"[0:a]atempo={tempo:.4f},aresample=48000,apad,atrim=0:{slot:.3f},afade=t=in:d=0.01,afade=t=out:st={max(0.0, slot - 0.02):.3f}:d=0.02[v]"
    fc += ";[1:a]atrim=0:{:.3f},volume=-6dB[r];[v][r]amix=inputs=2:normalize=0[m]".format(slot) if bed else ";[v]anull[m]"
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(raw), *bed, "-filter_complex", fc, "-map", "[m]", "-ac", "1",
                        "-ar", "48000", str(out.with_suffix(".fit.wav"))], capture_output=True, text=True)
    if r.returncode:
        raise VideoKitError(f"the clip could not be fitted: {r.stderr[-300:]}")
    gain = target - _lufs(out.with_suffix(".fit.wav"))
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(out.with_suffix(".fit.wav")), "-af", f"volume={gain:.2f}dB",
                    "-ar", "48000", str(out)], check=True, capture_output=True)
    out.with_suffix(".fit.wav").unlink(missing_ok=True)
    heard, sim = None, None
    cc = conf(cfg).get("check") or {}
    wm = None
    if cc.get("whisper", True):
        try:
            from faster_whisper import WhisperModel
            wm = WhisperModel(str(cc.get("whisper_model") or "small"), device="cpu", compute_type="int8")
        except Exception:  # not installed, or the model cannot be loaded: the clip is not heard back
            problems.append("Whisper is not available, so the clip was not heard back; listen before use")
    if wm is not None:
        segs, _ = wm.transcribe(str(out), language=None if language == "mixed" else language)
        heard = " ".join(s.text.strip() for s in segs)
        if [_norm(w) for w in heard.split()] != [_norm(w) for w in text.split()]:
            problems.append(f"Whisper hears \"{heard}\", not \"{text}\"")
    if vc.get("similarity_command"):
        try:
            sim = float(_run(str(vc["similarity_command"]), clip=out, ref=film, start=start, end=end, model=model["where"]).split()[-1])
        except (ValueError, IndexError):
            sim = None
        if sim is None or sim < float(vc.get("patch_similarity", 0.75)):
            problems.append(f"speaker similarity {sim} is under {vc.get('patch_similarity', 0.75)}")
    else:
        problems.append("no similarity command is set, so the clip is not scored against the speaker; listen before use")
    entry = {"film": str(film), "from": round(start, 3), "to": round(end, 3), "text": text, "why": why, "model": model["id"],
             "language": language, "clip": str(out), "sha256": sha256(out), "heard": heard, "similarity": sim, "tempo": round(tempo, 3),
             "gain_db": round(gain, 2), "problems": problems, "ok": not problems, "at": now()}
    log = pathlib.Path(log) if log else pathlib.Path(film).with_suffix(".patches.json")
    rows = read_json(log, []) or []
    rows.append(entry)
    write_json(log, rows)
    raw.unlink(missing_ok=True)
    return entry


def patch_note(log: pathlib.Path, cfg: Dict[str, Any]) -> Dict[str, Any]:
    """What the description and the upload need when a film carries correction clips: the voice note and the synthetic flag."""
    rows = [r for r in (read_json(pathlib.Path(log), []) or []) if r.get("clip")]
    if not rows:
        return {"synthetic": False, "note": ""}
    note = str(_vc(cfg).get("patch_note") or "A few words in this video were said again with a trained model of the speaker's own voice, "
                                              "where the recording was damaged.")
    return {"synthetic": True, "note": note, "patches": len(rows)}
