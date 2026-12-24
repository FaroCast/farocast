"""Ask a model which actions go with each beat, scene by scene, and send back what the check finds.

The model's instructions are prompt.md. It answers with actions only; the narration stays where the script put it. A small
local model is enough: in tests of the method this is built on (December 2026), 8B to 14B models planned 8 of 9 videos that
passed every check. Some weak choices pass the checks too, so a person still reads the plan.
"""
from __future__ import annotations

import pathlib
import re
from typing import Any, Callable, Dict, List, Optional

from video.spec import ENDLESS, action_of, check, project_files

PROMPT = pathlib.Path(__file__).with_name("prompt.md")


def to_plan(a: Dict[str, Any]) -> Dict[str, Any]:
    """The model's flat action ({"action": ..., "value": ...}) in the plan's form. Empty options are dropped."""
    name, v = str(a.get("action", "")), a.get("value", "")
    if name in ("editor_select", "editor_cursor"):
        sel = {k: a[k] for k in ("from", "to", "lines") if a.get(k)}
        sel.setdefault("from", v)
        if sel.get("lines") and sel.get("to"):
            del sel["to"]
        return {name: sel}
    if name == "wait":
        v = float(re.sub(r"[^\d.]", "", str(v)) or 1)
    if name == "scroll":
        v = int(re.sub(r"[^\d-]", "", str(v)) or 400)
    out: Dict[str, Any] = {name: v}
    if name == "terminal" and a.get("wait_for"):
        out["wait_for"] = a["wait_for"]
    if a.get("timeout") and (name == "wait_for" or out.get("wait_for")):
        out["timeout"] = int(a["timeout"])
    return out


def state_before(plan: Dict[str, Any], k: int) -> Dict[str, str]:
    """Where the screen stands when scene k (from 0) starts, after the actions chosen so far."""
    s = {"surface": plan.get("start", "terminal"), "folder": "~/project", "open file": "none", "running": "nothing"}
    for sc in plan["scenes"][:k]:
        for b in sc["beats"]:
            for act in (b.get("do") or []) + (b.get("then") or []):
                name = action_of(act)
                v = act[name]
                if name == "terminal":
                    s["surface"] = "terminal"
                    if re.match(r"cd\s+\S+$", v):
                        s["folder"] = v.split()[1]
                    if ENDLESS.search(v):
                        s["running"] = v
                elif name == "keys" and v == "Control+c":
                    s["running"] = "nothing"
                elif name == "editor_open":
                    s["surface"], s["open file"] = "editor", v
                elif name == "show":
                    s["surface"] = v
                elif name in ("browser_open", "image"):
                    s["surface"] = name.split("_")[0]
    return s


def question(plan: Dict[str, Any], k: int, files: Dict[str, pathlib.Path], notes: str, pictures: List[str],
             seen: Optional[List[str]] = None) -> str:
    """Everything the model gets about one scene: where the screen is, the cues, the notes, the files it may need."""
    sc, st = plan["scenes"][k], state_before(plan, k)
    talk = " ".join(list(sc.get("cues") or []) + [b["say"] for b in sc["beats"]])
    shown = sorted((f for f in files if f.split("/")[-1] in talk or f == st["open file"]), key=len)[:4]
    if seen is not None:
        seen.extend(shown)
    out = [f"# Scene {k + 1}: {sc['scene']}", "## Start state", *(f"- {a}: {b}" for a, b in st.items()), "",
           "## Cues from the script", *(sc.get("cues") or ["(none)"]), "", "## Project notes", notes or "(none)", "",
           "## Files in the project folder", *(list(files) or ["(none)"]), "", "## Pictures", *(pictures or ["(none)"])]
    for f in shown:
        out += ["", f"### Content of {f}", "```", files[f].read_text(encoding="utf-8", errors="ignore")[:9000].rstrip(), "```"]
    out += ["", "## Beats", *(f"{i}. ({len(b['say'].split()) / 2.5:.0f} s) {b['say']}" for i, b in enumerate(sc["beats"], 1)), "",
            f"Return JSON with exactly {len(sc['beats'])} beats, numbered 1 to {len(sc['beats'])}."]
    return "\n".join(out)


def fill(plan: Dict[str, Any], script: str, base: pathlib.Path, ask: Callable[[str, str], Dict[str, Any]], notes: str = "",
         rounds: int = 3) -> Dict[str, Any]:
    """Fill in the actions. `ask(system, user)` returns the model's JSON as a dict. Returns {"problems", "warnings", "model"}."""
    rules = PROMPT.read_text(encoding="utf-8").split("\n", 1)[1].strip()
    files = project_files(base / (plan.get("folder") or "project"))
    pictures = sorted(f.name for f in base.iterdir() if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))
    model = ""
    for k, sc in enumerate(plan["scenes"]):
        seen: List[str] = []
        user = question(plan, k, files, notes, pictures, seen)
        for r in range(rounds + 1):
            try:
                answer = ask(rules, user)
                model = answer.get("_model", model)
                got = {int(b["beat"]): b for b in answer["beats"]}
                for i, b in enumerate(sc["beats"], 1):
                    b["do"] = [to_plan(x) for x in got.get(i, {}).get("do") or []]
                    b["then"] = [to_plan(x) for x in got.get(i, {}).get("then") or []]
                fails, warns = check(plan, script, base)
                mine = [x for x in fails + warns if re.match(rf"scene {k + 1}\b", x)]
            except (KeyError, TypeError, ValueError) as exc:
                mine = [f"the answer did not have the asked form: {exc!r}"]
            if not mine or r == rounds:
                break
            new = [a["editor_open"] for b in sc["beats"] for a in b.get("do") or [] if a.get("editor_open") in files
                   and a["editor_open"] not in seen]
            seen += new
            more = "".join(f"\n\n### Content of {f}, which you had not seen\n```\n"
                           f"{files[f].read_text(encoding='utf-8', errors='ignore')[:5000].rstrip()}\n```" for f in new)
            user = (question(plan, k, files, notes, pictures) + "\n\n## Your last answer\n" + _flat(sc) + "\n\n## The check found problems\n"
                    + "\n".join("FAIL " + x for x in mine) + more
                    + "\n\nReturn the whole scene again as JSON. Change only the beats named above.")
    for sc in plan["scenes"]:
        for b in sc["beats"]:
            if not b.get("then"):
                b.pop("then", None)
    fails, warns = check(plan, script, base)
    return {"problems": fails, "warnings": warns, "model": model}


def _flat(sc: Dict[str, Any]) -> str:
    import json
    return json.dumps([{"beat": i, "do": b.get("do") or [], "then": b.get("then") or []} for i, b in enumerate(sc["beats"], 1)])
