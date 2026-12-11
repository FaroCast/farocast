"""Settings helpers for Studio: keys kept in Farocast's own key file, $FAROCAST_HOME/secrets.env (masked, revealed on
request, editable), the models each configured server offers, and the choices shown in Settings drop-downs. Studio
listens on 127.0.0.1 only. The repo-root .env of older installs is read as a fallback and never written, except for
the one-time move of its keys into secrets.env (cf_config.migrate_legacy_env).
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.request
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import cf_config

router = APIRouter()
log = logging.getLogger("farocast.studio.keys")
_NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,80}$")
_REF = re.compile(r"\$\{([A-Z0-9_]+)\}")
NOT_SECRET = cf_config.NOT_SECRET
_migrated = False


def _migrate_once() -> None:
    """Move keys from the old .env into secrets.env the first time it is needed; logs names and counts only."""
    global _migrated
    if _migrated:
        return
    _migrated = True
    try:
        r = cf_config.migrate_legacy_env()
    except Exception as exc:  # never stop the API over this; the old file keeps working as a fallback
        log.warning("could not move keys from the old .env into %s: %s", cf_config.secrets_path(), type(exc).__name__)
        return
    if r["moved"] or r["dropped_duplicates"]:
        log.warning("moved %d key(s) from the old .env into %s: %s", len(r["moved"]), cf_config.secrets_path(),
                    ", ".join(r["moved"] + r["dropped_duplicates"]))
    elif r["skipped"]:
        log.warning("keys stay in the old .env for now: %s", r["skipped"])


_migrate_once()  # on API startup


def _stored_in(name: str, secrets: Dict[str, str], legacy: Dict[str, str]) -> str | None:
    """Where the value in use comes from, in load order: environment, secrets (secrets.env), legacy_env (old .env)."""
    if cf_config.in_process_env(name) and os.environ.get(name):
        return "environment"
    if secrets.get(name):
        return "secrets"
    if legacy.get(name):
        return "legacy_env"
    return None


def _referenced() -> Dict[str, List[str]]:
    """Every ${NAME} in the settings and where it is used."""
    found: Dict[str, List[str]] = {}

    def walk(node: Any, path: str):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(node, list):
            for v in node:
                walk(v, path)
        elif isinstance(node, str):
            for n in _REF.findall(node):
                found.setdefault(n, []).append(path)
    walk(cf_config.load_raw(), "")
    return found


def _mask(v: str) -> str:
    return "" if not v else ("*" * 8 + v[-4:] if len(v) > 12 else "*" * 8)


def _value(name: str, secrets: Dict[str, str], legacy: Dict[str, str]) -> str:
    return os.environ.get(name) or secrets.get(name) or legacy.get(name) or ""


@router.get("/api/secrets")
def secrets_list():
    _migrate_once()
    raw = cf_config.load_raw()
    labels: Dict[str, str] = raw.get("secrets") or {}
    used = _referenced()
    secrets = cf_config.read_env_file(cf_config.secrets_path())
    legacy = cf_config.read_env_file(cf_config.legacy_env_path())
    names = [n for n in dict.fromkeys([*labels, *used, *secrets, *legacy]) if n not in NOT_SECRET]
    out = []
    for n in names:
        v = _value(n, secrets, legacy)
        out.append({"name": n, "label": labels.get(n) or n.replace("_", " ").title(), "used_in": used.get(n, []),
                    "set": bool(v), "masked": _mask(v), "stored_in": _stored_in(n, secrets, legacy)})
    return out


@router.get("/api/secrets/{name}")
def secret_reveal(name: str):
    if not _NAME.match(name) or name in NOT_SECRET:
        raise HTTPException(400, "not a key name")
    secrets = cf_config.read_env_file(cf_config.secrets_path())
    return {"name": name, "value": _value(name, secrets, cf_config.read_env_file(cf_config.legacy_env_path()))}


class SecretValue(BaseModel):
    value: str


@router.put("/api/secrets/{name}")
def secret_set(name: str, body: SecretValue):
    if not _NAME.match(name) or name in NOT_SECRET:
        raise HTTPException(400, "names use capital letters, digits and underscores, such as GROQ_API_KEY")
    v = body.value.strip()
    if not v or "\n" in v or len(v) > 4000:
        raise HTTPException(400, "paste the key on one line")
    cf_config.set_secret(name, v)
    note = "The browser worker picks it up when it next connects (Agents > restart, or restart Studio)." \
        if name == "PLAYWRIGHT_MCP_EXTENSION_TOKEN" else "Used from the next task."
    return {"name": name, "set": True, "masked": _mask(v), "stored_in": "secrets", "note": note}


@router.delete("/api/secrets/{name}")
def secret_clear(name: str):
    if not _NAME.match(name) or name in NOT_SECRET:
        raise HTTPException(400, "not a key name")
    still_legacy = cf_config.remove_secret(name)
    if still_legacy:
        return {"name": name, "set": True, "stored_in": "legacy_env",
                "note": f"Removed from Farocast's key file, but {cf_config.legacy_env_path()} (the old .env) still "
                        f"holds {name}, so it is still used. Delete that line there to remove it completely."}
    return {"name": name, "set": False, "stored_in": None, "note": ""}


@router.get("/api/settings/choices")
def choices():
    raw = cf_config.load_raw()
    return {"choices": raw.get("choices") or {}}


@router.get("/api/models/available")
def models_available():
    """Ask every configured server which models it has (short timeout); unreachable servers say why."""
    c = cf_config.load()
    out: Dict[str, Any] = {}
    for name, p in ((c.get("llm") or {}).get("providers") or {}).items():
        base = (p.get("base_url") or "").rstrip("/")
        if not base:
            out[name] = {"models": [], "error": "no address set"}
            continue
        key = p.get("api_key") or ""
        try:
            if name == "ollama":
                url = re.sub(r"/v1$", "", base) + "/api/tags"
                pick = lambda d: [m["name"] for m in d.get("models", [])]
            else:
                url = base + "/models"
                pick = lambda d: [m["id"] for m in d.get("data", [])]
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"} if key else {})
            with urllib.request.urlopen(req, timeout=4) as r:
                out[name] = {"models": sorted(pick(json.loads(r.read())))[:400], "error": None}
        except Exception as exc:  # unreachable or no key: show the reason, keep the rest
            out[name] = {"models": [], "error": str(exc)[:120]}
    return out
