"""Farocast settings: one loader for every part of the product.

Order (later wins): config/defaults.yaml, your settings file (local_path(): $FAROCAST_CONFIG, else $FAROCAST_HOME/config.yaml,
or config/local.yaml from older installs), then the workspace's
.farocast/workspace.yaml under the `workspace_settings` key. `${NAME}` is filled from the environment.

Keys and tokens live in one file in Farocast's data folder, $FAROCAST_HOME/secrets.env (mode 600, NAME=value lines),
which Studio > Settings > Keys edits. Where a name is found, first match wins: the real environment, then
$FAROCAST_HOME/secrets.env, then the repo-root .env, which is only a read-only fallback from older installs. Keys found
in that old file are moved into secrets.env once (migrate_legacy_env). No value is ever printed or logged here.
"""
from __future__ import annotations

import copy
import os
import pathlib
import re
import tempfile
from typing import Any, Dict, List, Optional

import yaml

REPO = pathlib.Path(__file__).resolve().parents[2]
_VAR = re.compile(r"\$\{([A-Z0-9_]+)\}")


_LINE = re.compile(r"^([A-Z0-9_]+)=(.*)$")
NOT_SECRET = {"FAROCAST_HOME"}  # a path, not a key; it says where secrets.env is, so it never moves into that file
SECRETS_HEADER = (
    "# Farocast keys and tokens for this machine. Never commit or share this file.\n"
    "# One NAME=value line each. Studio > Settings > Keys edits this file for you.\n"
    "# PLAYWRIGHT_MCP_EXTENSION_TOKEN: from the Playwright MCP Bridge extension (core/save_extension_token.sh).\n"
)
LEGACY_NOTE = ("# Keys now live in $FAROCAST_HOME/secrets.env and are edited in Studio > Settings > Keys. "
               "This file is only read as a fallback.")
# Names set in the process environment before any file was loaded, to tell a real environment variable apart from
# one this module copied in from a file.
_PROCESS_ENV = {k for k, v in os.environ.items() if v.strip()}


def legacy_env_path() -> pathlib.Path:
    return REPO / ".env"


def read_env_file(path: pathlib.Path) -> Dict[str, str]:
    """NAME=value lines of one file (empty values included); a missing file is empty."""
    out: Dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return out
    for line in text.splitlines():
        m = _LINE.match(line.strip())
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def cf_home() -> pathlib.Path:
    """Farocast's data folder: $FAROCAST_HOME, else FAROCAST_HOME from the old repo-root .env, else ~/.local/share/farocast."""
    v = os.environ.get("FAROCAST_HOME") or read_env_file(legacy_env_path()).get("FAROCAST_HOME")
    return pathlib.Path(v).expanduser() if v else pathlib.Path.home() / ".local" / "share" / "farocast"


def secrets_path() -> pathlib.Path:
    return cf_home() / "secrets.env"


def in_process_env(name: str) -> bool:
    """True when the name came from the real environment, not from secrets.env or the old .env."""
    return name in _PROCESS_ENV


def _apply(path: pathlib.Path, skip=()) -> None:
    for k, v in read_env_file(path).items():
        if v and k not in skip:
            os.environ.setdefault(k, v)


def load_dotenv(path: Optional[pathlib.Path] = None) -> None:
    """Fill os.environ from the key files; names already set win. With `path`, read only that file."""
    if path is not None:
        _apply(path)
        return
    _apply(secrets_path(), skip=NOT_SECRET)
    _apply(legacy_env_path())


def _write_lines(path: pathlib.Path, lines: List[str]) -> None:
    """Replace a key file atomically: a mode-600 temp file in the same folder, then a rename over the old one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")  # mkstemp makes it mode 600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("".join(f"{l}\n" for l in lines))
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _secrets_lines() -> List[str]:
    p = secrets_path()
    if p.exists():
        return p.read_text(encoding="utf-8").splitlines()
    return SECRETS_HEADER.rstrip("\n").splitlines()


def set_secret(name: str, value: str) -> None:
    """Set one key in $FAROCAST_HOME/secrets.env, keeping every other line, and in this process's environment."""
    kept = [l for l in _secrets_lines() if not re.match(rf"^{name}=", l.strip())]
    _write_lines(secrets_path(), kept + [f"{name}={value}"])
    os.environ[name] = value


def remove_secret(name: str) -> bool:
    """Remove one key from $FAROCAST_HOME/secrets.env and this process's environment. True when the old .env still holds
    it (that file is read-only now, so the key stays in use until it is taken out there by hand)."""
    p = secrets_path()
    if p.exists():
        lines = p.read_text(encoding="utf-8").splitlines()
        kept = [l for l in lines if not re.match(rf"^{name}=", l.strip())]
        if kept != lines:
            _write_lines(p, kept)
    os.environ.pop(name, None)
    return bool(read_env_file(legacy_env_path()).get(name))


def migrate_legacy_env() -> Dict[str, Any]:
    """Move keys from the old repo-root .env into $FAROCAST_HOME/secrets.env, once; safe to call again.

    Keys secrets.env lacks are added to it first; then the old .env is rewritten without every key line that
    secrets.env now holds (no copy of a key is kept twice), and with a comment saying where keys live. FAROCAST_HOME and
    empty lines stay. Nothing happens when the old file cannot be rewritten (a read-only mount, for example), so a
    key is never left in two places. Returns names and counts only, never values.
    """
    legacy, target = legacy_env_path(), secrets_path()
    old = read_env_file(legacy)
    movable = {k: v for k, v in old.items() if v and k not in NOT_SECRET}
    if not movable:
        return {"moved": [], "dropped_duplicates": [], "skipped": None}
    if not (os.access(legacy, os.W_OK) and os.access(legacy.parent, os.W_OK)):
        return {"moved": [], "dropped_duplicates": [], "skipped": f"{legacy} is not writable here"}
    have = read_env_file(target)
    moved = [k for k in movable if not have.get(k)]
    if moved:
        lines = [l for l in _secrets_lines() if not any(re.match(rf"^{k}=", l.strip()) for k in moved)]
        _write_lines(target, lines + [f"{k}={movable[k]}" for k in moved])
    gone = set(movable)
    kept = [l for l in legacy.read_text(encoding="utf-8").splitlines()
            if not ((m := _LINE.match(l.strip())) and m.group(1) in gone)]
    if LEGACY_NOTE not in kept:
        kept.append(LEGACY_NOTE)
    _write_lines(legacy, kept)
    return {"moved": moved, "dropped_duplicates": sorted(gone - set(moved)), "skipped": None}


def deep_merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _expand(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _expand(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_expand(v) for v in node]
    if isinstance(node, str):
        return _VAR.sub(lambda m: os.environ.get(m.group(1), ""), node)
    return node


def local_path() -> pathlib.Path:
    """Your own settings: $FAROCAST_CONFIG, else config/local.yaml in the code folder when one exists (older
    installs), else config.yaml in the data folder, so the code folder stays clean and can be updated with git pull."""
    if os.environ.get("FAROCAST_CONFIG"):
        return pathlib.Path(os.environ["FAROCAST_CONFIG"]).expanduser()
    legacy = REPO / "config" / "local.yaml"
    return legacy if legacy.exists() else cf_home() / "config.yaml"


# Settings are read on almost every API request. The pure-Python YAML parser needs about 90 ms for the three files,
# so each file is parsed once (with libyaml when it is installed) and parsed again only when it changes on disk
# (modification time, size or inode). Callers get a fresh copy, so changing the result never touches the cache.
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_YAML_CACHE: Dict[str, Any] = {}


def read_yaml(path: pathlib.Path) -> Any:
    """yaml.safe_load of a settings file, cached until the file changes; a copy each time."""
    st = path.stat()
    key = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _YAML_CACHE.get(str(path))
    if not hit or hit[0] != key:
        hit = (key, yaml.load(path.read_text(), Loader=_YAML_LOADER))
        _YAML_CACHE[str(path)] = hit
    return copy.deepcopy(hit[1])


def load_raw() -> Dict[str, Any]:
    """Merged settings with ${VARS} left unexpanded (what Settings shows and edits).

    machine_profile (defaults.yaml): the values under machine_profiles.<name> sit between the defaults and
    config/local.yaml, so a profile changes every default it names and a value set in local.yaml still wins."""
    cfg = read_yaml(REPO / "config" / "defaults.yaml") or {}
    lp = local_path()
    local = (read_yaml(lp) or {}) if lp.exists() else {}
    name = local.get("machine_profile", cfg.get("machine_profile")) or "standard"
    over = (cfg.get("machine_profiles") or {}).get(name)
    if isinstance(over, dict):
        cfg = deep_merge(cfg, over)
    return deep_merge(cfg, local) if local else cfg


def load(expand: bool = True) -> Dict[str, Any]:
    load_dotenv()
    os.environ.setdefault("FAROCAST_HOME", str(cf_home()))
    cfg = load_raw()
    root = (cfg.get("workspace") or {}).get("root")
    if root:
        ws = pathlib.Path(os.path.expanduser(root)) / cfg["workspace"].get("config_dir", ".farocast") / "workspace.yaml"
        if ws.exists():
            cfg["workspace_settings"] = read_yaml(ws) or {}
    return _expand(cfg) if expand else cfg


def save_local(changes: Dict[str, Any]) -> pathlib.Path:
    """Merge `changes` into your settings file (local_path()) atomically, keeping a timestamped backup of the old file."""
    lp = local_path()
    current = yaml.safe_load(lp.read_text()) if lp.exists() else {}
    merged = deep_merge(current or {}, changes)
    for name, value in _walk_items(changes):
        if isinstance(value, str) and value and re.search(r"(api_key|token|secret|password)$", name, re.I) \
                and not _VAR.fullmatch(value):
            raise ValueError(f"{name}: keys go in Studio > Settings > Keys ($FAROCAST_HOME/secrets.env); write ${{NAME}} here instead")
    lp.parent.mkdir(parents=True, exist_ok=True)
    if lp.exists():
        import datetime
        bak = lp.with_suffix(f".yaml.bak-{datetime.datetime.now():%Y%m%d-%H%M%S}")
        bak.write_text(lp.read_text())
    fd, tmp = tempfile.mkstemp(dir=lp.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as fh:
        yaml.safe_dump(merged, fh, sort_keys=False, allow_unicode=True)
    os.replace(tmp, lp)
    return lp


def _walk_items(node: Any, name: str = ""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk_items(v, str(k))
    elif isinstance(node, list):
        for v in node:
            yield from _walk_items(v, name)
    else:
        yield name, node


def get(cfg: Dict[str, Any], dotted: str, default: Any = None) -> Any:
    cur: Any = cfg
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur
