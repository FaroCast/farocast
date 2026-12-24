"""Model presets (Settings > Models): one click fills the model slots, and every model shows where the text goes.

The presets live in config/defaults.yaml (`model_presets:`), so you can change them or add your own in your settings
file. A preset only fills the form: nothing is saved until Save, which goes through PUT /api/models and keeps a copy
of the previous routing file. A preset sets the everyday and strong slots (and the embeddings slot when it names one),
may give single jobs a model of their own, and may set or remove the shared backup model.

Where text goes is read from the provider's address alone, without any network call:
- this_machine: localhost or a loopback address
- own_network: a private or shared-space address (100.64.0.0/10, used by overlay networks such as Tailscale), a
  machine name without a dot, or a private suffix (.local, .lan, .internal, .home.arpa, .ts.net)
- hosted: anything else, and a provider with no address (the vendor's own API)
`llm.providers.<name>.location` (this_machine, own_network or hosted) overrides it, for a proxy say.
"""
from __future__ import annotations

import copy
import ipaddress
import urllib.parse
from typing import Any, Dict, List, Optional

import yaml
from fastapi import APIRouter

router = APIRouter()

_PRIVATE_SUFFIXES = (".local", ".lan", ".internal", ".home", ".home.arpa", ".ts.net", ".localdomain")
_SHARED_SPACE = ipaddress.ip_network("100.64.0.0/10")
SLOT_NAMES = ("everyday", "strong", "embeddings")


def _label(provider: str, cfg: Dict[str, Any]) -> str:
    return ((cfg.get("choices") or {}).get("provider") or {}).get(provider) or provider


def where_data_goes(provider: str, cfg: Dict[str, Any]) -> Dict[str, str]:
    """{kind, label} for a provider: this_machine, own_network or hosted."""
    pc = ((cfg.get("llm") or {}).get("providers") or {}).get(provider) or {}
    kind = pc.get("location")
    host = urllib.parse.urlsplit(str(pc.get("base_url") or "")).hostname or ""
    if kind not in ("this_machine", "own_network", "hosted"):
        kind = "hosted"
        if host:
            try:
                ip = ipaddress.ip_address(host)
                kind = ("this_machine" if ip.is_loopback else
                        "own_network" if (ip.is_private or ip in _SHARED_SPACE) else "hosted")
            except ValueError:
                if host == "localhost":
                    kind = "this_machine"
                elif "." not in host or host.endswith(_PRIVATE_SUFFIXES):
                    kind = "own_network"
    if kind == "this_machine":
        return {"kind": kind, "label": "stays on this machine"}
    if kind == "own_network":
        return {"kind": kind, "label": f"stays on your own network{f' ({host})' if host else ''}"}
    return {"kind": "hosted", "label": f"sent to {_label(provider, cfg)}"}


def _spec(s: Any) -> Optional[Dict[str, Any]]:
    return copy.deepcopy(s) if isinstance(s, dict) and s.get("provider") and s.get("model") else None


def apply_preset(preset: Dict[str, Any], routing: Dict[str, Any]) -> Dict[str, Any]:
    """The routing a preset gives, as a patch for PUT /api/models: its slots, the current jobs with the preset's own
    per-job models swapped in (a job the preset does not name keeps what it had), and the backup only when the preset
    names one (null removes it)."""
    slots = dict(routing.get("slots") or {})
    for k in SLOT_NAMES:
        s = _spec((preset.get("slots") or {}).get(k))
        if s:
            slots[k] = s
    if slots.get("everyday") and not slots.get("strong"):
        slots["strong"] = copy.deepcopy(slots["everyday"])
    jobs: Dict[str, Any] = {}
    for job, current in (routing.get("jobs") or {}).items():
        own = _spec((preset.get("jobs") or {}).get(job))
        if own:
            if isinstance(current, dict) and current.get("no_backup"):
                own["no_backup"] = True
            jobs[job] = own
        else:
            jobs[job] = copy.deepcopy(current)
    out: Dict[str, Any] = {"slots": slots, "jobs": jobs}
    if "backup" in preset:
        out["backup"] = _spec(preset.get("backup"))
    return out


def providers_in(routing: Dict[str, Any]) -> List[str]:
    """Every provider a routing names (slots, jobs, fallbacks, backup), first seen first."""
    seen: List[str] = []

    def add(x: Any) -> None:
        if isinstance(x, dict) and x.get("provider") and x["provider"] not in seen:
            seen.append(x["provider"])

    for s in (routing.get("slots") or {}).values():
        add(s)
    for s in (routing.get("jobs") or {}).values():
        if not isinstance(s, dict):
            continue
        add(s)
        fb = s.get("fallback")
        for x in (fb if isinstance(fb, list) else [fb] if fb else []):
            add(x)
    add(routing.get("backup"))
    return seen


@router.get("/api/models/presets")
def presets():
    """The presets with the routing each would give, and where text goes for every provider named anywhere."""
    from agent.runtime import routing_path
    from studio_api import app as A
    c = A.cfg()
    routing = yaml.safe_load(routing_path(c).read_text()) or {}
    out = []
    for pid, p in (c.get("model_presets") or {}).items():
        if not isinstance(p, dict):
            continue
        r = apply_preset(p, routing)
        named = providers_in({"slots": r["slots"], "jobs": {k: v for k, v in r["jobs"].items() if "provider" in v},
                              "backup": r.get("backup", routing.get("backup"))})
        out.append({"id": pid, "label": p.get("label") or pid, "note": p.get("note") or "", "routing": r,
                    "where": [{"provider": x, "name": _label(x, c), **where_data_goes(x, c)} for x in named]})
    names = list(dict.fromkeys([*((c.get("llm") or {}).get("providers") or {}), *providers_in(routing)]))
    return {"presets": out, "where": {x: {"name": _label(x, c), **where_data_goes(x, c)} for x in names},
            "backup": routing.get("backup")}
