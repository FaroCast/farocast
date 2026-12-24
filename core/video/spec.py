"""The script format, the plan made from it, and the checks on a plan.

A script is Markdown in the video's own folder:

    # Title of the video

    ## Open the project                 a scene, recorded on screen
    [SHOW: the editor, with app.py open]   what the viewer should see (never spoken)
    > Here is the whole app. It is one file.

    ## Clip: intro.mp4                  a finished clip from the same folder, used as it is

Spoken lines start with "> ". Everything else is a note for you.

The plan (plan.yaml) lists every scene as beats. A beat is one to three sentences plus the actions that happen while they
are spoken. `skeleton` copies the narration into beats, so no model ever retypes it, and `check` compares them word for word.
"""
from __future__ import annotations

import difflib
import pathlib
import re
from typing import Any, Dict, List, Optional, Tuple

MAX_WORDS = 45        # about 18 s of speech; longer than this and the picture stands still too long
STILL = 30.0          # seconds of speech without a change on screen before a warning
ACTIONS = {"terminal", "keys", "wait", "wait_for", "show", "editor_open", "editor_select", "editor_cursor",
           "browser_open", "click", "scroll", "image"}
SURFACES = {"terminal", "editor", "browser", "image"}
OPTIONS = {"terminal": {"wait_for", "timeout", "time_lapse", "hold"}, "wait_for": {"timeout", "time_lapse", "hold"}}
SELECT = {"from", "to", "lines"}
TOP = {"title", "parts", "start", "folder", "setup", "scenes", "approved"}
ENDLESS = re.compile(r"(^|[|&;]\s*)watch\s|\blogs\b.*\s(-f|--follow)\b|\btail\b.*\s-[fF]\b|\bhttp\.server\b|\bnpm (run )?(dev|start)\b")
SECRET = re.compile(r"(^|[\s/])\.env(\s|$)|\bid_(rsa|ed25519)\b|\.pem(\s|$)|PRIVATE_KEY\s*=|printenv|\benv\s*$", re.I)
LOCAL = re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?(/|$)")
SKIP = {"node_modules", "__pycache__", ".git", ".venv", "build", "dist"}


# ---------- the script ----------
def parse_script(text: str) -> Dict[str, Any]:
    """{"title", "parts": [{"clip": name} or {"scene", "cues", "paragraphs"}]} in the script's order."""
    title, parts, cur = "", [], None
    for line in text.splitlines():
        if line.startswith("# ") and not title:
            title = line[2:].strip()
        elif line.startswith("## "):
            head = line[3:].strip()
            m = re.match(r"clip:\s*(\S.*)$", head, re.I)
            cur = {"clip": m.group(1)} if m else {"scene": head, "cues": [], "paragraphs": []}
            parts.append(cur)
        elif cur and "scene" in cur:
            m = re.match(r"^\**\[(?:SHOW|SWITCH TO|TYPE)\s*:?\s*(.*?)\]\**\s*$", line.strip(), re.I)
            if m:
                cur["cues"].append(m.group(1))
            elif line.startswith("> "):
                cur["paragraphs"].append(line[2:].strip())
    return {"title": title, "parts": [p for p in parts if "clip" in p or p["paragraphs"]]}


def beats_of(paragraph: str) -> List[str]:
    """Sentences, joined while they stay short. A last sentence of a few words stays with the one before it."""
    out: List[str] = []
    for s in re.split(r"(?<=[.?!])\s+(?=[A-Z0-9`\"'])", paragraph.strip()):
        if out and len(out[-1].split()) < 12 and len((out[-1] + " " + s).split()) <= MAX_WORDS:
            out[-1] += " " + s
        else:
            out.append(s)
    while len(out) > 1 and len(out[-1].split()) < 7:
        last = out.pop()
        out[-1] += " " + last
    return out


def skeleton(text: str) -> Dict[str, Any]:
    """A plan with all the narration and no actions yet."""
    s = parse_script(text)
    plan: Dict[str, Any] = {"title": s["title"], "parts": [], "start": "terminal", "folder": "", "setup": [], "scenes": []}
    for p in s["parts"]:
        if "clip" in p:
            plan["parts"].append(p["clip"])
            continue
        if not plan["parts"] or not plan["parts"][-1].startswith("DEMO"):
            plan["parts"].append(f"DEMO{1 + sum(x.startswith('DEMO') for x in plan['parts'])}")
        plan["scenes"].append({"scene": p["scene"], "part": int(plan["parts"][-1][4:]), "cues": p["cues"],
                               "beats": [{"say": b, "do": []} for para in p["paragraphs"] for b in beats_of(para)]})
    return plan


# ---------- the checks ----------
def action_of(a: Dict[str, Any]) -> str:
    """The action's name, whatever order its keys are written in."""
    if "terminal" in a:
        return "terminal"
    return next((k for k in a if k not in ("timeout", "time_lapse", "hold")), next(iter(a), ""))


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip()


def project_files(folder: pathlib.Path, limit: int = 400) -> Dict[str, pathlib.Path]:
    """{path inside the project folder: file} for the text files a demo may open. Secrets are left out."""
    out: Dict[str, pathlib.Path] = {}
    if not folder.is_dir():
        return out
    for f in sorted(folder.rglob("*")):
        rel = f.relative_to(folder)
        if len(out) >= limit:
            break
        if f.is_file() and not SKIP & set(rel.parts) and not SECRET.search(" " + str(rel)) and f.stat().st_size < 60000:
            out[rel.as_posix()] = f
    return out


def check(plan: Dict[str, Any], script: str, base: pathlib.Path) -> Tuple[List[str], List[str]]:
    """(problems, warnings). `base` is the video's folder; the demo project is base/<plan folder>."""
    fails: List[str] = []
    warns: List[str] = []
    for k in set(plan) - TOP:
        fails.append(f"unknown key '{k}' in the plan")
    live = [p for p in parse_script(script)["parts"] if "scene" in p]
    scenes = plan.get("scenes") or []
    if len(live) != len(scenes):
        fails.append(f"the plan has {len(scenes)} scenes, the script has {len(live)}; make the plan again")
    for p in plan.get("parts") or []:
        if not re.fullmatch(r"DEMO\d+", p) and not (base / p).is_file():
            fails.append(f"clip {p} is not in the video's folder")
    folder = (base / (plan.get("folder") or "project")).resolve()
    if base.resolve() not in folder.parents and folder != base.resolve():
        fails.append("folder: the demo project must be inside the video's folder")
        folder = base / "project"
    files = project_files(folder)
    opened: Optional[str] = None
    busy: Optional[str] = None
    surface = plan.get("start", "terminal")
    for k, (sc, ls) in enumerate(zip(scenes, live), 1):
        beats = sc.get("beats") or []
        said, want = norm(" ".join(b["say"] for b in beats)), norm(" ".join(ls["paragraphs"]))
        if said != want:
            a, b = said.split(), want.split()
            i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
            fails.append(f"scene {k}: the narration differs from the script at word {i + 1} ('{' '.join(b[i:i + 6])}')")
        still, since = 0.0, 1
        for j, beat in enumerate(beats, 1):
            for x in set(beat) - {"say", "do", "then", "speak", "allow_error"}:
                fails.append(f"scene {k} beat {j}: unknown key '{x}'")
            if beat.get("do"):
                still, since = 0.0, j
            still += len(beat["say"].split()) / 2.5
            if still > STILL and not busy:
                warns.append(f"scene {k} beat {j}: the picture has not changed for {still:.0f} s, since beat {since}")
                still, since = 0.0, j
            for act in (beat.get("do") or []) + (beat.get("then") or []):
                if not isinstance(act, dict) or not act:
                    fails.append(f"scene {k} beat {j}: an action must be 'name: value', got '{act}'")
                    continue
                name = action_of(act)
                where = f"scene {k} beat {j} {name}"
                if name not in ACTIONS:
                    fails.append(f"{where}: unknown action")
                    continue
                v = act[name]
                for x in set(act) - {name} - OPTIONS.get(name, set()):
                    fails.append(f"{where}: unknown option '{x}'")
                if name == "terminal":
                    if not isinstance(v, str) or not v.strip():
                        fails.append(f"{where}: the command must be text")
                        continue
                    if busy:
                        fails.append(f"{where}: '{busy}' is still running; stop it first with keys: Control+c")
                    if SECRET.search(v):
                        fails.append(f"{where}: '{v[:60]}' could show a secret on screen")
                    if ENDLESS.search(v):
                        busy = v[:50]
                    surface = "terminal"
                if name in ("terminal", "wait_for"):
                    rx = act.get("wait_for") if name == "terminal" else v
                    try:
                        re.compile(str(rx or ""))
                        if name == "terminal" and rx and re.search(str(rx), v):
                            fails.append(f"{where}: wait_for '{rx}' is already in the command, so it would not wait; use a word "
                                         f"that only the output has")
                    except re.error as exc:
                        fails.append(f"{where}: wait_for is not a valid pattern: {exc}")
                if name == "keys":
                    if v not in ("Control+c", "Control+l"):
                        fails.append(f"{where}: {v} is not allowed; use Control+c or Control+l")
                    elif surface != "terminal":
                        fails.append(f"{where}: {v} is for the terminal, but the {surface} is on screen; add show: terminal first")
                    if v == "Control+c":
                        busy = None
                if name == "show":
                    surface = v
                    if v not in SURFACES:
                        fails.append(f"{where}: must be one of {', '.join(sorted(SURFACES))}")
                if name in ("click", "scroll") and surface != "browser":
                    fails.append(f"{where}: works in the browser, but the {surface} is on screen")
                if name == "browser_open":
                    surface = "browser"
                    if not LOCAL.match(str(v)):
                        fails.append(f"{where}: {v} is not a page on this computer")
                if name == "image":
                    surface = "image"
                    if not (base / str(v)).is_file():
                        fails.append(f"{where}: {v} is not in the video's folder")
                if name.startswith("editor_"):
                    surface = "editor"
                if name == "editor_open":
                    opened = None
                    if v in files:
                        opened = files[v].read_text(encoding="utf-8", errors="ignore")
                    else:
                        near = [f for f in files if f.endswith("/" + str(v).split("/")[-1]) or f == str(v).split("/")[-1]]
                        fails.append(f"{where}: {v} is not a file of the demo project"
                                     + (f"; did you mean {' or '.join(near[:3])}?" if near else ""))
                if name in ("editor_select", "editor_cursor"):
                    if not isinstance(v, dict) or "from" not in v or set(v) - SELECT:
                        fails.append(f"{where}: needs from:, with optional to: or lines:")
                        continue
                    if opened is None:
                        fails.append(f"{where}: no file is open in the editor")
                        continue
                    if str(v["from"]) not in opened:
                        near = difflib.get_close_matches(str(v["from"]).strip(), [x.strip() for x in opened.splitlines()], 3, 0.3)
                        fails.append(f"{where}: '{v['from']}' is not in the open file"
                                     + (f"; the closest lines are: {' | '.join(x[:90] for x in near)}" if near else ""))
                    if "to" in v and v["to"] not in [x.rstrip() for x in opened.splitlines()]:
                        fails.append(f"{where}: no line is exactly '{v['to']}'; give lines: the number of lines instead")
    return fails, warns
