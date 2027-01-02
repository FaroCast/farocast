"""What this computer can run, in one call, and an issue draft for Farocast's own faults.

    python -m machine [--json] [--no-probe]     the machine report (farocast doctor --json | --machine)
    python -m machine report [--title ...]      an issue draft with the report and recent log lines (farocast report)

The report lists the operating system, CPU, memory, free disk, GPUs and their memory, the tools Farocast uses (Python,
Node, ffmpeg, tesseract, Playwright, Docker, git, gh), what is installed, which local model servers answer and the
models they serve, the names of the keys that are set (never a value), and a suggestion for the everyday and strong
model slots that fits the machine. It changes nothing.

The issue draft is written to a file and never sent. Secrets, private addresses, e-mail addresses and the home folder
are removed from it, and the person reads it before they open the issue themselves.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import importlib.metadata
import importlib.util
import json
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
from typing import Any, Dict, List, Optional

import cf_config

REPO = pathlib.Path(__file__).resolve().parents[1]
ISSUES = "https://github.com/FaroCast/farocast/issues/new?template=bug.yml"
UPSTREAM = "FaroCast/farocast"
# What install.sh leaves behind when a part is installed (this edition's layout).
INSTALL = {"python_packages": ".venv/.farocast-ready", "ui_built": "ui/out/index.html",
           "browser_worker": "core/worker/node_modules", "desktop_window": "desktop/node_modules/.bin/electron"}
LOCAL_KINDS = ("ollama", "lmstudio", "llamacpp", "vllm")
DEFAULT_SERVERS = {"ollama": "http://localhost:11434", "lmstudio": "http://localhost:1234/v1",
                   "llamacpp": "http://localhost:8080/v1", "vllm": "http://localhost:8000/v1"}
KNOWN_KEYS = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY", "XAI_API_KEY")
PARTS = ("agents", "chief", "videokit", "video", "library", "clips", "work_queue")
# Size classes of a model for each slot, by the memory there is for models (GB): (up to, everyday, strong).
TIERS = [(5, 3, None), (10, 8, 8), (20, 8, 14), (40, 8, 32), (10_000, 8, 70)]
EXAMPLES = {3: "qwen3:4b or llama3.2:3b", 8: "qwen3:8b or llama3.1:8b", 14: "qwen3:14b", 32: "qwen3:32b", 70: "llama3.3:70b"}


def _run(cmd: List[str], timeout: float = 5) -> Optional[str]:
    """The first line a tool prints, or None when it is not installed or fails."""
    if not shutil.which(cmd[0]):
        return None
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (out.stdout or out.stderr or "").strip()
    line = text.splitlines()[0].split(" Copyright")[0] if text else ""
    return line[:120] if text else ("" if out.returncode == 0 else None)


def _gb(n: float) -> float:
    return round(n / 1024 ** 3, 1)


def os_info() -> Dict[str, Any]:
    name = platform.system()
    pretty = ""
    if name == "Linux":
        try:
            pretty = next((ln.split("=", 1)[1].strip().strip('"') for ln in pathlib.Path("/etc/os-release").read_text().splitlines()
                           if ln.startswith("PRETTY_NAME=")), "")
        except OSError:
            pass
    elif name == "Darwin":
        pretty = "macOS " + (_run(["sw_vers", "-productVersion"]) or "")
    return {"system": name, "release": platform.release(), "machine": platform.machine(), "name": pretty.strip()}


def cpu_info() -> Dict[str, Any]:
    model = ""
    try:
        model = next((ln.split(":", 1)[1].strip() for ln in pathlib.Path("/proc/cpuinfo").read_text().splitlines()
                      if ln.startswith("model name")), "")
    except OSError:
        model = _run(["sysctl", "-n", "machdep.cpu.brand_string"]) or ""
    return {"model": model or platform.processor(), "cores": os.cpu_count()}


def memory_info() -> Dict[str, Optional[float]]:
    try:
        kb = {ln.split(":")[0]: int(ln.split()[1]) for ln in pathlib.Path("/proc/meminfo").read_text().splitlines() if ln.split()[1:2]}
        return {"total": _gb(kb["MemTotal"] * 1024), "available": _gb(kb.get("MemAvailable", 0) * 1024)}
    except (OSError, KeyError, ValueError):
        n = _run(["sysctl", "-n", "hw.memsize"])
        return {"total": _gb(int(n)) if n and n.isdigit() else None, "available": None}


def disk_info(data: pathlib.Path) -> Dict[str, Optional[float]]:
    def free(p: pathlib.Path) -> Optional[float]:
        while not p.exists() and p != p.parent:
            p = p.parent
        try:
            return _gb(shutil.disk_usage(p).free)
        except OSError:
            return None
    return {"code_folder_free": free(REPO), "data_folder_free": free(data)}


def gpu_info() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if shutil.which("nvidia-smi"):
        try:
            r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,driver_version",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
            for line in r.stdout.strip().splitlines():
                name, total, used, driver = [x.strip() for x in line.split(",")[:4]]
                out.append({"name": name, "vram_gb": round(float(total) / 1024, 1), "vram_used_gb": round(float(used) / 1024, 1),
                            "driver": driver})
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    if not out and shutil.which("rocm-smi"):
        out.append({"name": "AMD GPU (rocm-smi found)", "vram_gb": None})
    if not out and platform.system() == "Darwin" and platform.machine() == "arm64":
        out.append({"name": "Apple silicon (the GPU shares system memory)", "vram_gb": None, "unified": True})
    return out


def _playwright_chromium() -> bool:
    roots = [os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or "", str(pathlib.Path.home() / ".cache/ms-playwright"),
             str(pathlib.Path.home() / "Library/Caches/ms-playwright")]
    return any(glob.glob(os.path.join(r, "chromium*")) for r in roots if r)


def tools_info() -> Dict[str, Any]:
    pw = None
    if importlib.util.find_spec("playwright"):
        try:
            pw = importlib.metadata.version("playwright")
        except importlib.metadata.PackageNotFoundError:
            pw = "installed"
    return {"python": platform.python_version(), "python_path": sys.executable, "node": _run(["node", "--version"]),
            "npm": _run(["npm", "--version"]), "ffmpeg": _run(["ffmpeg", "-version"]), "ffprobe": _run(["ffprobe", "-version"]),
            "tesseract": _run(["tesseract", "--version"]), "docker": _run(["docker", "--version"]),
            "git": _run(["git", "--version"]), "gh": _run(["gh", "--version"]),
            "playwright_python": pw, "playwright_chromium": _playwright_chromium()}


def _get(url: str, timeout: float = 2) -> Any:
    with urllib.request.urlopen(urllib.request.Request(url), timeout=timeout) as r:
        return json.loads(r.read())


def model_servers(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Each local model server in the settings (and the usual ports), whether it answers and what it serves."""
    provs = ((cfg.get("llm") or {}).get("providers") or {})
    servers = dict(DEFAULT_SERVERS)
    for name, p in provs.items():
        if name.startswith(LOCAL_KINDS) and isinstance(p, dict) and (p.get("base_url") or "").strip():
            servers[name] = p["base_url"].strip()
    out = []
    for name, base in servers.items():
        base = base.rstrip("/")
        try:
            if name.startswith("ollama"):
                models = [m["name"] for m in _get(re.sub(r"/v1$", "", base) + "/api/tags").get("models", [])]
            else:
                models = [m["id"] for m in _get(base + "/models").get("data", [])]
            out.append({"server": name, "base_url": base, "answers": True, "models": sorted(models)})
        except Exception as exc:  # a server that is off is a normal answer here
            out.append({"server": name, "base_url": base, "answers": False, "models": [], "error": str(exc)[:100]})
    return out


def keys_set() -> List[str]:
    """Names of the keys that have a value, in secrets.env or the environment. Never the values."""
    names = {k for k, v in cf_config.read_env_file(cf_config.secrets_path()).items() if v and k not in cf_config.NOT_SECRET}
    names |= {k for k in KNOWN_KEYS if os.environ.get(k, "").strip()}
    return sorted(names)


def _api_answers(cfg: Dict[str, Any]) -> bool:
    st = cfg.get("studio") or {}
    try:
        _get(f"http://{st.get('api_host', '127.0.0.1')}:{st.get('api_port', 8765)}/api/health", timeout=1)
        return True
    except Exception:
        return False


def version() -> Dict[str, Any]:
    v = (REPO / "VERSION").read_text().strip() if (REPO / "VERSION").exists() else None
    commit = _run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"])
    dirty = _run(["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=no"])
    return {"version": v, "commit": commit, "local_changes": bool(dirty)}


def _size(name: str) -> Optional[float]:
    low = name.lower()
    if "embed" in low:
        return None
    m = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)b\b", low)
    return float(m.group(1)) if m else None


def suggest(rep: Dict[str, Any]) -> Dict[str, Any]:
    """Model slots that fit this machine: a size class for each slot, an installed model that fits, and notes."""
    ram = (rep.get("memory_gb") or {}).get("total") or 0
    gpus = rep.get("gpu") or []
    vram = max([g.get("vram_gb") or 0 for g in gpus] or [0])
    if vram:
        budget, runs_on = vram, "the GPU"
    elif any(g.get("unified") for g in gpus):
        budget, runs_on = round(ram * 0.6, 1), "shared memory (Apple silicon)"
    else:
        budget, runs_on = round(ram * 0.4, 1), "the CPU (slow)"
    _, every, strong = next(t for t in TIERS if budget <= t[0])
    if runs_on.startswith("the CPU") and strong:
        strong = min(strong, 8)  # larger models on a CPU take minutes per answer
    installed = [(m, _size(m)) for s in rep.get("model_servers") or [] if s.get("answers") for m in s.get("models") or []]

    def pick(b: Optional[int]) -> Dict[str, Any]:
        if b is None:
            return {"size": None, "installed": None, "example": None}
        fits = sorted([(sz, m) for m, sz in installed if sz and sz <= b * 1.15], reverse=True)
        return {"size": f"{b}B", "installed": fits[0][1] if fits else None, "example": EXAMPLES[b]}

    keys = [k for k in rep.get("keys_set") or [] if k in KNOWN_KEYS]
    notes = []
    if runs_on.startswith("the CPU"):
        notes.append("No GPU was found, so a local model runs on the CPU and answers slowly. A small everyday model is fine; "
                     "long drafts go faster on a hosted model.")
    if strong is None:
        notes.append("There is little memory for models. Use a small local model for checks, and a hosted model for the "
                     "strong slot if you have a key.")
    answering = [s.get("server", "a model server") for s in rep.get("model_servers") or [] if s.get("answers")]
    if rep.get("probed") and not installed and not keys:
        notes.append((f"{', '.join(answering)} answers but serves no model yet. Pull one (for example ollama pull qwen3:8b)"
                      if answering else "No model server answered and no hosted key is set. Install Ollama "
                      "(https://ollama.com) and pull the example model") + ", or add a hosted key in the setup wizard. "
                     "Posting works without any model.")
    if ram and ram < 8:
        notes.append("Less than 8 GB of memory: set machine_profile: light in the settings.")
    return {"memory_for_models_gb": budget, "runs_on": runs_on, "everyday": pick(every), "strong": pick(strong),
            "hosted_keys": keys, "notes": notes}


def problems(rep: Dict[str, Any]) -> List[str]:
    t, out = rep["tools"], []
    node = t.get("node") or ""
    if not node:
        out.append("Node is not installed (Node 18 or newer builds the interface once: https://nodejs.org).")
    elif re.match(r"v(\d+)", node) and int(re.match(r"v(\d+)", node).group(1)) < 18:
        out.append(f"Node {node} is too old; Farocast needs Node 18 or newer.")
    if sys.version_info < (3, 10):
        out.append(f"Python {t['python']} is too old; Farocast needs Python 3.10 or newer.")
    if not t.get("ffmpeg"):
        out.append("ffmpeg is missing. The video producer, the clip tools and the sound checks need it.")
    if not t.get("tesseract"):
        out.append("tesseract is missing. Only the on-screen text check of videos (--ocr) needs it.")
    if not t.get("playwright_chromium"):
        out.append("Playwright's Chromium is missing. Only the video producer's renders need it "
                   "(pip install playwright, then python -m playwright install chromium).")
    for part, ok in rep["install"].items():
        if not ok and part in ("python_packages", "ui_built"):
            out.append(f"Not installed yet: {part.replace('_', ' ')}. Run ./install.sh.")
    for where, free in (rep.get("disk_gb") or {}).items():
        if free is not None and free < 10:
            out.append(f"Only {free} GB free for the {where.split('_')[0]} folder. Local models and videos need more.")
    return out


def report(probe: bool = True) -> Dict[str, Any]:
    """The machine report. With probe=False no model server or Studio API is called (no network at all)."""
    try:
        cfg = cf_config.load(expand=False)
    except Exception:
        cfg = {}
    data = cf_config.cf_home()
    rep: Dict[str, Any] = {
        "farocast": version() | {"code_folder": str(REPO), "data_folder": str(data)},
        "os": os_info(), "cpu": cpu_info(), "memory_gb": memory_info(), "disk_gb": disk_info(data), "gpu": gpu_info(),
        "tools": tools_info(),
        "install": {k: (REPO / v).exists() for k, v in INSTALL.items()},
        "settings": {"workspace_set": bool((cfg.get("workspace") or {}).get("root")),
                     "machine_profile": cfg.get("machine_profile"),
                     "platforms_on": sorted(f"{p} ({pc.get('method', 'manual')})" for p, pc in (cfg.get("platforms") or {}).items()
                                            if isinstance(pc, dict) and pc.get("enabled")),
                     "parts_on": [p for p in PARTS if (cfg.get(p) or {}).get("enabled")]},
        "model_servers": model_servers(cfg) if probe else [],
        "keys_set": keys_set(),
        "api_running": _api_answers(cfg) if probe else None,
        "probed": probe,
    }
    rep["suggest"] = suggest(rep)
    rep["problems"] = problems(rep)
    return rep


def text(rep: Dict[str, Any]) -> str:
    f, s = rep["farocast"], rep["suggest"]
    gpu = "; ".join(f"{g['name']}" + (f", {g['vram_gb']} GB" if g.get("vram_gb") else "") for g in rep["gpu"]) or "none found"
    lines = [f"Farocast {f['version'] or ''} (commit {f['commit'] or '?'}{', local changes' if f['local_changes'] else ''})".replace("  ", " "),
             f"  system:  {rep['os']['name'] or rep['os']['system']} {rep['os']['machine']}",
             f"  cpu:     {rep['cpu']['model']} ({rep['cpu']['cores']} threads)",
             f"  memory:  {rep['memory_gb']['total']} GB, {rep['memory_gb']['available']} GB available",
             f"  disk:    {rep['disk_gb']['code_folder_free']} GB free for the code, {rep['disk_gb']['data_folder_free']} GB for the data",
             f"  gpu:     {gpu}", "", "Tools"]
    for k, v in rep["tools"].items():
        if k != "python_path":
            lines.append(f"  {k:19} {v if v not in (None, False) else 'missing'}")
    lines += ["", "Model servers"]
    for m in rep["model_servers"] or [{"server": "(not checked, --no-probe)", "answers": None}]:
        state = "answers" if m["answers"] else ("not running" if m["answers"] is False else "")
        lines.append(f"  {m['server']:10} {state}" + (f": {', '.join(m['models'][:8])}" if m.get("models") else ""))
    lines.append(f"  keys set (names only): {', '.join(rep['keys_set']) or 'none'}")
    lines += ["", f"Suggested model slots (memory for models: {s['memory_for_models_gb']} GB on {s['runs_on']})"]
    for slot in ("everyday", "strong"):
        x = s[slot]
        lines.append(f"  {slot:9} " + (f"{x['size']} class, e.g. {x['example']}" + (f"; installed: {x['installed']}" if x["installed"] else "")
                                      if x["size"] else "a hosted model"))
    lines += [f"  note: {n}" for n in s["notes"]]
    if rep["problems"]:
        lines += ["", "To look at"] + [f"  - {p}" for p in rep["problems"]]
    return "\n".join(lines)


# ---------- removing secrets and private details ----------

_PATTERNS = [
    (re.compile(r"#farocast-token=[^\s\"'&]+"), "#farocast-token=[redacted]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [redacted]"),
    (re.compile(r"(?i)\b([\w-]*(?:api[_-]?key|token|secret|password|passwd|cookie|credential))\b(\"?'?\s*[:=]\s*\"?'?)([^\s\"',&}]+)"),
     r"\1\2[redacted]"),
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|xox[abprs]-[\w-]{10,}|AIza[\w-]{30,}|"
                r"gsk_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,})"), "[redacted]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"\b(?!127\.0\.0\.1\b)(?:\d{1,3}\.){3}\d{1,3}\b"), "[ip]"),
    (re.compile(r"\b[\w-]+(?:\.[\w-]+)*\.(?:ts\.net|lan|local|home\.arpa|internal)\b"), "[private-host]"),
]


def _secret_values() -> List[str]:
    vals = [v for k, v in cf_config.read_env_file(cf_config.secrets_path()).items() if k not in cf_config.NOT_SECRET]
    vals += [v for k, v in os.environ.items() if re.search(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|COOKIE|CREDENTIAL", k)]
    tok = cf_config.cf_home() / "api-token"
    if tok.exists():
        vals.append(tok.read_text().strip())
    return sorted({v.strip() for v in vals if len(v.strip()) >= 6}, key=len, reverse=True)


def redact(s: str) -> str:
    """The text with secret values, key-shaped strings, e-mail addresses, private addresses and the home folder removed."""
    for v in _secret_values():
        s = s.replace(v, "[redacted]")
    for pat, rep in _PATTERNS:
        s = pat.sub(rep, s)
    home = str(pathlib.Path.home())
    return s.replace(home, "~") if len(home) > 1 else s


def _tail(path: pathlib.Path, n: int, only_problems: bool = False) -> List[str]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    if only_problems:
        lines = [ln for ln in lines if re.search(r'"level"\s*:\s*"(warn|warning|error)"', ln)]
    return [ln if len(ln) <= 400 else ln[:400] + " ..." for ln in lines[-n:]]


def log_lines(n: int = 40) -> str:
    logs = cf_config.cf_home() / "logs"
    parts = []
    api = logs / "api.log"
    if not api.exists():
        found = sorted(logs.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        api = found[0] if found else api
    for path, only in ((api, False), (logs / "activity.jsonl", True)):
        got = _tail(path, n, only)
        if got:
            parts.append(f"--- {path.name}, last {len(got)} lines" + (" at warn or error" if only else "") + "\n" + "\n".join(got))
    return "\n\n".join(parts) or "(no log lines found)"


def draft(title: str = "", what: str = "", steps: str = "", fix: str = "", agent: str = "", lines: int = 40,
          diff: bool = False, out: Optional[str] = None, probe: bool = True) -> pathlib.Path:
    """Write an issue draft and return its path. Nothing is sent anywhere."""
    rep = report(probe=probe)
    f, o = rep["farocast"], rep["os"]
    keep = {k: rep[k] for k in ("os", "cpu", "memory_gb", "gpu", "tools", "install", "settings", "keys_set", "api_running", "problems")}
    keep["tools"] = {k: v for k, v in keep["tools"].items() if k != "python_path"}
    keep["model_servers"] = [{"server": m["server"], "answers": m["answers"], "models": len(m["models"])} for m in rep["model_servers"]]
    who = (f"A coding agent ({agent}) working for its user. The user read this draft before it was sent."
           if agent else "A person.")
    patch = ""
    if diff:
        r = subprocess.run(["git", "-C", str(REPO), "diff"], capture_output=True, text=True)
        body = "\n".join(r.stdout.splitlines()[:400]) or "(no changes in tracked files)"
        patch = f"\n\n```diff\n{body}\n```"
    doc = f"""<!-- Draft written by `farocast report`. Nothing was sent. Read every line, remove anything private, then open
the issue at {ISSUES} (paste each part into its field) or run:
gh issue create --repo {UPSTREAM} --title "<title>" --body-file <this file> -->

# {title or 'Title: what fails, in a few words'}

### What happened, and what did you expect?

{what or '(what you did, what happened and what you expected)'}

### Steps to reproduce

{steps or '1. '}

### Who found it

{who}

### Farocast version and operating system

farocast {f['version'] or '(no VERSION file)'}, commit {f['commit'] or '?'}{' with local changes' if f['local_changes'] else ''}; {o['name'] or o['system']} {o['machine']}; Python {rep['tools']['python']}

### Machine report (`farocast doctor --json`, shortened)

```json
{json.dumps(keep, indent=1)}
```

### Relevant log lines

```text
{log_lines(lines)}
```

### Proposed fix

{fix or 'None yet.'}{patch}
"""
    doc = redact(doc)
    dest = pathlib.Path(out).expanduser() if out else cf_config.cf_home() / "reports" / f"issue-{dt.datetime.now():%Y%m%d-%H%M%S}.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    tmp.write_text(doc, encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(dest)
    return dest


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["report"]:
        p = argparse.ArgumentParser(prog="farocast report", description="Write an issue draft for Farocast. Nothing is sent.")
        p.add_argument("--title", default="")
        p.add_argument("--what", default="", help="what happened and what was expected")
        p.add_argument("--steps", default="", help="the steps that show the fault")
        p.add_argument("--fix", default="", help="the fix, when it is known")
        p.add_argument("--diff", action="store_true", help="add `git diff` of this checkout (the fix) to the draft")
        p.add_argument("--agent", default="", help="the coding agent's name, when an agent found it")
        p.add_argument("--lines", type=int, default=40, help="log lines to include (default 40)")
        p.add_argument("--out", help="where to write the draft (default: <data folder>/reports/)")
        p.add_argument("--no-probe", action="store_true", help="do not call the model servers or the Studio API")
        o = p.parse_args(argv[1:])
        path = draft(o.title, o.what, o.steps, o.fix, o.agent, o.lines, o.diff, o.out, probe=not o.no_probe)
        print(f"Issue draft written: {path}")
        print("Nothing was sent. Read it and remove anything private first. Then open it yourself:")
        print(f"  {ISSUES}")
        print(f"  or: gh issue create --repo {UPSTREAM} --title \"<title>\" --body-file {path}")
        return 0
    p = argparse.ArgumentParser(prog="farocast doctor", description="What this computer can run. Changes nothing.")
    p.add_argument("--json", action="store_true", help="one JSON object, for scripts and coding agents")
    p.add_argument("--machine", action="store_true", help="the report as text (the default)")
    p.add_argument("--no-probe", action="store_true", help="do not call the model servers or the Studio API")
    o = p.parse_args(argv)
    rep = report(probe=not o.no_probe)
    print(json.dumps(rep, indent=1) if o.json else text(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
