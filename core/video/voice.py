"""Speak each beat. Three ways, chosen in Settings (video.voice.engine):

- `piper`     a free voice that runs on this computer (https://github.com/OHF-Voice/piper1-gpl). Install it with
              `pip install piper-tts` and name a voice, such as en_US-lessac-medium. Nothing leaves the computer.
- `command`   any program you like, such as your own cloned voice: video.voice.command with {text} (a text file) and {wav}.
              Clone only your own voice, or one whose owner agreed in writing.
- `recorded`  you read it yourself: one file per beat, voice/01.wav, voice/02.wav and so on, in the video's folder.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import shlex
import shutil
import re
import subprocess
import sys
from typing import Any, Dict, List

import yaml


class VoiceError(RuntimeError):
    """The voice could not be made; the message says what to do."""


def seconds(path: pathlib.Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    if r.returncode or not r.stdout.strip():
        raise VoiceError(f"{path.name} is not a sound file that ffmpeg can read")
    return float(r.stdout)


_LIST = pathlib.Path(__file__).with_name("pronounce.yaml")
_SPLIT = re.compile(r"^([(\"'\u201c]*)(.*?)((?:'s)?[.,?!;:)\"'\u201d]*)$")
CAPS = re.compile(r"^(?=.*[A-Z].*[A-Z])[A-Za-z0-9.]+$")          # two capitals or more: an acronym or a CamelCase name


def say_list(say_as: Dict[str, str] | None = None, shipped: bool = True) -> Dict[str, str]:
    """pronounce.yaml (SSH as "S S H", uname as "you name") with your own video.voice.say_as on top."""
    base: Dict[str, str] = {}
    if shipped:
        y = yaml.safe_load(_LIST.read_text(encoding="utf-8")) or {}
        for sec in ("words", "mixed", "spell"):
            base.update({str(k): str(v) for k, v in (y.get(sec) or {}).items()})
    return {**base, **{str(k): str(v) for k, v in (say_as or {}).items()}}


def _lookup(core: str, table: Dict[str, str]) -> str | None:
    if core in table:
        return table[core]
    if core.endswith("s") and re.fullmatch(r"[A-Z](?: [A-Z])+", table.get(core[:-1], "")):
        return table[core[:-1]] + "s"                                  # SSDs: S S Ds
    if core[:1].isupper() and core.lower() in table:
        return table[core.lower()]                                     # a command at the start of a sentence: Ls
    return None


def spoken(text: str, say_as: Dict[str, str] | None = None, shipped: bool = True) -> str:
    """The narration as the voice should read it: no Markdown, and each word as the list says, word by word, never inside a longer word."""
    t = text.replace("`", "").replace("**", "").replace("*", "")
    table = say_list(say_as, shipped)
    for k in sorted((k for k in table if " " in k), key=len, reverse=True):    # a phrase of your own, such as "kubectl get"
        t = re.sub(rf"(?<!\w){re.escape(k)}(?!\w)", table[k], t)
    out = []
    for tok in t.split():
        a, core, z = _SPLIT.match(tok).groups()
        how = _lookup(core, table)
        out.append(tok if how is None else a + how + z)
    return " ".join(out)


def pronounce_warnings(text: str, say_as: Dict[str, str] | None = None, shipped: bool = True) -> List[str]:
    """Capitalised terms that are in no list (decide once how each is said), and "a" right before spelled letters."""
    table, toks, out = say_list(say_as, shipped), text.replace("`", "").split(), []
    for i, tok in enumerate(toks):
        core = _SPLIT.match(tok).group(2)
        if CAPS.match(core) and _lookup(core, table) is None and not re.fullmatch(r"[IVX]+", core):
            out.append(f"'{core}' is in no pronunciation list: add it to video.voice.say_as, spelled (S S H) or as it sounds")
        art = core == "a" or (core == "A" and (i == 0 or re.search(r"[.?!:]$", toks[i - 1])))
        if art and i + 1 < len(toks):
            nxt = _SPLIT.match(toks[i + 1]).group(2)
            how = _lookup(nxt, table) or ""
            if re.match(r"[A-Z](?: |$)", how):
                out.append(f"'a {nxt}': a voice runs 'a' into spelled letters ('a T T Y' came out as 'ATTY'); write 'the' or 'one', or reword")
    return out


def heard_list(heard: Dict[str, str] | None = None, shipped: bool = True) -> Dict[str, str]:
    """The `heard` part of pronounce.yaml (Whisper writes "colonel" for kernel, "to" for two) with your own video.voice.heard on top."""
    base: Dict[str, str] = {}
    if shipped:
        y = yaml.safe_load(_LIST.read_text(encoding="utf-8")) or {}
        base = {str(k).lower(): str(v) for k, v in (y.get("heard") or {}).items()}
    return {**base, **{str(k).lower(): str(v) for k, v in (heard or {}).items()}}


def _same(t: str, table: Dict[str, str]) -> str:
    """Spelling that a speech checker changes but the voice does not: British -ise/-yse, file names, "No." and the heard list."""
    t = re.sub(r"(\w)\.(txt|deb|log|sh|conf|yaml|py|rpm|gz|tar|sql)\b", r"\1 dot \2", t)          # notes.txt where the voice said "notes dot text"
    t = re.sub(r"\s?-(?=[a-zA-Z]\b)", " minus ", t)                                           # uname-r where the script says "uname minus r"
    t = re.sub(r"\b[Nn]o\.", "no,", t)
    t = re.sub(r"[A-Za-z']+", lambda m: table.get(m.group().lower(), m.group()), t)
    t = re.sub(r"\b(\w+)ys(e|ed|es|ing)\b", r"\1yz\2", t)                                     # analyse, analyze
    t = re.sub(r"\b(\w{3,})is(e|ed|es|ing|ation)\b", r"\1iz\2", t)                            # organised, organized
    t = t.lower().replace("okay", "ok")
    return re.sub(r"[^a-z0-9]", "", t)


def _edits(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


def letter_error(said: str, heard: str, table: Dict[str, str] | None = None) -> float:
    """Share of letters wrong between what the voice was given and what a speech checker wrote down (0.0 = the same).
    Both sides go through the same mapping, so a checker's own spelling is not counted as a slip of the voice.
    Above about 0.03 a take is worth making again."""
    table = heard_list() if table is None else table
    a, b = _same(said, table), _same(heard, table)
    return round(_edits(a, b) / max(len(a), 1), 3)


def speak(text: str, wav: pathlib.Path, cfg: Dict[str, Any]) -> None:
    engine = cfg.get("engine") or "piper"
    src = wav.with_suffix(".txt")
    src.write_text(text, encoding="utf-8")
    raw = wav.with_suffix(".raw.wav")
    if engine == "piper":
        voice = cfg.get("piper_voice") or "en_US-lessac-medium"
        data = pathlib.Path(cfg.get("piper_dir") or "~/.local/share/piper-voices").expanduser()
        cmd = [sys.executable, "-m", "piper", "-m", voice, "--data-dir", str(data), "-f", str(raw), "-i", str(src)]
    elif engine == "command":
        if "{wav}" not in (cfg.get("command") or ""):
            raise VoiceError("video.voice.command needs {text} and {wav}, for example: myvoice --in {text} --out {wav}")
        cmd = [p.replace("{text}", str(src)).replace("{wav}", str(raw)) for p in shlex.split(cfg["command"])]
    else:
        raise VoiceError(f"unknown voice engine '{engine}'; use piper, command or recorded")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode or not raw.exists():
        why = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["no sound was written"]
        hint = f" Install it with: {sys.executable} -m pip install piper-tts, then {sys.executable} -m piper.download_voices {cfg.get('piper_voice') or 'en_US-lessac-medium'} --data-dir {cfg.get('piper_dir') or '~/.local/share/piper-voices'}" if engine == "piper" else ""
        raise VoiceError(f"the voice did not work: {why[0]}.{hint}")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-ar", "48000", "-ac", "1", str(wav)], check=True)
    raw.unlink()


def voice_plan(plan: Dict[str, Any], base: pathlib.Path, out: pathlib.Path, cfg: Dict[str, Any], log=print) -> List[Dict[str, Any]]:
    """One WAV per beat in out/, and out/beats.json. A beat whose words and voice did not change keeps its file."""
    out.mkdir(parents=True, exist_ok=True)
    old = {}
    if (out / "beats.json").exists():
        old = {b["key"]: b for b in json.loads((out / "beats.json").read_text())}
    beats: List[Dict[str, Any]] = []
    for i, sc in enumerate(plan["scenes"], 1):
        for j, b in enumerate(sc["beats"], 1):
            k = len(beats) + 1
            text = spoken(b["say"], cfg.get("say_as"), cfg.get("pronounce", True))
            if (cfg.get("engine") or "piper") == "recorded":
                src = base / "voice" / f"{k:02d}.wav"
                if not src.exists():
                    raise VoiceError(f"voice/{k:02d}.wav is missing. Record yourself reading: {b['say'][:120]}")
                key = hashlib.sha256(src.read_bytes()).hexdigest()[:16]
            else:
                key = hashlib.sha256(json.dumps([text, cfg], sort_keys=True).encode()).hexdigest()[:16]
            wav = out / f"{key}.wav"
            if key not in old or not wav.exists():
                if cfg.get("engine") == "recorded":
                    shutil.copy(src, wav)
                else:
                    log(f"voice {k}: {text[:70]}")
                    speak(text, wav, cfg)
            beats.append({"k": k, "scene": i, "beat": j, "key": key, "wav": wav.name, "dur": round(seconds(wav), 3)})
    (out / "beats.json").write_text(json.dumps(beats, indent=1))
    return beats
