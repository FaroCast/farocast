"""Shared runtime for local agents: settings, database session, local model calls, browser worker client."""
from __future__ import annotations

import json
import pathlib
import re
import sys
import urllib.request
from typing import Any, Dict, List, Optional

ROOT = pathlib.Path(__file__).resolve().parents[2]
for p in (ROOT / "shared", ROOT / "shared" / "db" / ".."):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import yaml  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

import cf_config  # noqa: E402
from db import ledger  # noqa: E402
from db.agents import AGENT_TABLES  # noqa: E402
from db.chief import CHIEF_TABLES  # noqa: E402
from db.clips import CLIP_TABLES  # noqa: E402
from db.materials import MATERIAL_TABLES  # noqa: E402
from db.workqueue import QUEUE_TABLES  # noqa: E402
from db.writer import WRITER_TABLES  # noqa: E402
from llm_providers import get_provider  # noqa: E402

LEDGER_TABLES = [ledger.ContentStore, ledger.Topic, ledger.ContentItem, ledger.ScheduleEntry, ledger.Publication,
                 ledger.MetricSnapshot, ledger.AuditEvent, ledger.PublishingSettings, ledger.PublishRun, ledger.Comment,
                 ledger.KgNode, ledger.KgEdge, *AGENT_TABLES, *WRITER_TABLES, *CLIP_TABLES, *MATERIAL_TABLES,
                 *CHIEF_TABLES, *QUEUE_TABLES]


def settings() -> Dict[str, Any]:
    return cf_config.load()


_CHECKED: set = set()


def session_factory(cfg: Optional[Dict[str, Any]] = None):
    cfg = cfg or settings()
    url = cfg["database"]["url"]
    if url.startswith("sqlite:///"):
        pathlib.Path(url[len("sqlite:///"):]).parent.mkdir(parents=True, exist_ok=True)
    from db.guests import GUEST_TABLES
    from db.migrate import add_missing_columns
    tables = [t.__table__ for t in [*LEDGER_TABLES, *GUEST_TABLES]]
    engine = create_engine(url, future=True)
    ledger.Base.metadata.create_all(engine, tables=tables)
    if url not in _CHECKED:  # create_all adds missing tables only; a copy of the file is kept before a column is added
        backups = (cfg.get("storage") or {}).get("backups_dir") or str(cf_config.cf_home() / "backups")
        added = add_missing_columns(engine, tables, pathlib.Path(backups).expanduser())
        if added:
            print("database: added " + ", ".join(added), flush=True)
        _CHECKED.add(url)
    return sessionmaker(engine, expire_on_commit=False)


class ModelNotSetUp(RuntimeError):
    """A job's slot has no model yet (first-run wizard or Settings > Models)."""


# Where a provider's server runs: the privacy badge says "stays on this machine" only for these.
LOCAL_PROVIDERS = {"ollama", "lmstudio", "llamacpp", "vllm"}


def routing_path(cfg=None) -> pathlib.Path:
    """The user's routing ($FAROCAST_HOME/models.yaml) when the wizard or Settings wrote one, else the shipped default."""
    cfg = cfg or settings()
    user = cf_config.cf_home() / "models.yaml"
    return user if user.exists() else ROOT / cfg["llm"]["routing_file"]


def user_routing_path() -> pathlib.Path:
    return cf_config.cf_home() / "models.yaml"


def _resolve(spec: Optional[Dict[str, Any]], slots: Dict[str, Any], job: str = "") -> Optional[Dict[str, Any]]:
    """{slot: everyday, options: ...} becomes the slot's {provider, model} with the job's own options on top."""
    if not spec:
        return None
    if "slot" not in spec:
        return spec
    base = slots.get(spec["slot"])
    if not base or not base.get("provider") or not base.get("model"):
        return None
    out = {**base, **{k: v for k, v in spec.items() if k not in ("slot", "fallback")}}
    out["options"] = {**(base.get("options") or {}), **(spec.get("options") or {})}
    out["slot"] = spec["slot"]
    return out


def _routing(cfg) -> Dict[str, Any]:
    """The routing file with slots resolved: jobs[job] is {provider, model, fallback: [...]} or None when not set up."""
    path = routing_path(cfg)
    raw = yaml.safe_load(path.read_text()) or {}
    shipped = ROOT / cfg["llm"]["routing_file"]
    if path != shipped and shipped.exists():  # a job added in a newer release runs on its slot until you choose otherwise
        mine = raw.get("jobs") or {}
        raw["jobs"] = {**{j: s for j, s in ((yaml.safe_load(shipped.read_text()) or {}).get("jobs") or {}).items() if j not in mine}, **mine}
    slots = raw.get("slots") or {}
    jobs = {}
    for job, spec in (raw.get("jobs") or {}).items():
        main = _resolve(spec, slots, job)
        fb = spec.get("fallback") if isinstance(spec, dict) else None
        fbs = [x for x in (_resolve(f, slots) for f in (fb if isinstance(fb, list) else [fb] if fb else [])) if x]
        if main is None and fbs:
            main, fbs = fbs[0], fbs[1:]
        jobs[job] = None if main is None else {**{k: v for k, v in main.items()}, **({"fallback": fbs} if fbs else {})}
    out = {**raw, "jobs": jobs, "embeddings": _resolve(raw.get("embeddings"), slots),
           "backup": _resolve(raw.get("backup"), slots)}
    return out


def where(provider: str, cfg=None) -> str:
    """'local' when the provider's server is on this machine or the local network, else 'remote'."""
    import ipaddress
    import urllib.parse
    cfg = cfg or settings()
    base = ((cfg["llm"].get("providers") or {}).get(provider) or {}).get("base_url") or ""
    host = urllib.parse.urlparse(base).hostname or ""
    if not host:
        return "local" if provider in LOCAL_PROVIDERS else "remote"
    if host in ("localhost",) or host.endswith((".local", ".lan", ".home.arpa", ".ts.net")):
        return "local"  # .ts.net: a machine on your own Tailscale network
    try:
        ip = ipaddress.ip_address(host)
        # private ranges, loopback, and 100.64.0.0/10 (shared address space, used by Tailscale) are your network
        return "local" if (ip.is_private or ip.is_loopback or ip in ipaddress.ip_network("100.64.0.0/10")) else "remote"
    except ValueError:
        return "remote"


def _build(spec: Dict[str, Any], cfg):
    prov = (cfg["llm"].get("providers") or {}).get(spec["provider"], {})
    p = get_provider(spec["provider"], model_override=spec["model"], base_url=prov.get("base_url") or None,
                     api_key=prov.get("api_key") or None,
                     timeout=spec.get("timeout_seconds") or cfg["llm"].get("timeout_seconds"))
    p.options = dict(spec.get("options") or {})  # passed to the backend as-is (models.yaml)
    return p, f'{spec["provider"]}:{spec["model"]}', prov.get("base_url") or ""


def model_chain(job: str, cfg: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """The job's model, then its fallbacks (models.yaml), each model once."""
    cfg = cfg or settings()
    routing = _routing(cfg)
    spec = routing["jobs"].get(job)
    if not spec:
        raise ModelNotSetUp(f"No model is set up for {job.replace('_', ' ')} yet. Choose one in Settings > Models "
                            "(or run the setup wizard again).")
    fb = spec.get("fallback")
    chain = [spec] + (fb if isinstance(fb, list) else [fb] if fb else [])
    backup = routing.get("backup")
    if backup and not spec.get("no_backup"):
        chain.append(backup)
    seen, out = set(), []
    for c in chain:  # strong and everyday are often the same model: ask it once
        key = (c.get("provider"), c.get("model"))
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


_REACH: Dict[str, Any] = {}


def reachable(base_url: str, cfg=None) -> bool:
    """Can the server be reached at all? Cached briefly, so a box that is off costs seconds once, not a timeout per call."""
    import socket
    import time
    import urllib.parse
    u = urllib.parse.urlparse(base_url or "")
    if not u.hostname:
        return True  # a hosted API: let the call itself decide
    cfg = cfg or settings()
    hold = float(cfg["llm"].get("reach_cache_seconds", 30))
    hit = _REACH.get(base_url)
    if hit and time.time() - hit[1] < hold:
        return hit[0]
    try:
        socket.create_connection((u.hostname, u.port or (443 if u.scheme == "https" else 80)),
                                 timeout=float(cfg["llm"].get("connect_timeout_seconds", 2))).close()
        ok = True
    except OSError:
        ok = False
    _REACH[base_url] = (ok, time.time())
    return ok


def model_for(job: str, cfg: Optional[Dict[str, Any]] = None, fallback: bool = False):
    """Provider for a job from the routing file, with endpoints and keys from settings."""
    cfg = cfg or settings()
    chain = model_chain(job, cfg)
    p, name, _ = _build(chain[1] if fallback and len(chain) > 1 else chain[0], cfg)
    return p, name


def on_this_machine(provider: Optional[str], base_url: str, cfg) -> bool:
    """True for a model server on this computer: llm.providers.<name>.location this_machine, or a loopback address."""
    import ipaddress
    import urllib.parse
    loc = (((cfg.get("llm") or {}).get("providers") or {}).get(provider or "") or {}).get("location")
    if loc:
        return loc == "this_machine"
    host = urllib.parse.urlsplit(base_url or "").hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _each_model(job: str, cfg, skipped: list):
    """Yield (provider, name) along the chain, skipping servers that cannot be reached; `skipped` says why."""
    cfg = cfg or settings()
    for spec in model_chain(job, cfg):
        try:
            p, name, base = _build(spec, cfg)
        except Exception as exc:  # a missing key for one provider must not stop the chain
            skipped.append(f"{spec.get('provider')}: {exc}")
            continue
        if (cfg.get("llm") or {}).get("this_machine", True) is False and on_this_machine(spec.get("provider"), base, cfg):
            skipped.append(f"{name}: runs on this computer, and llm.this_machine is off (light profile)")
            continue
        if not reachable(base, cfg):
            skipped.append(f"{name}: server not reachable")
            continue
        yield p, name


def chat_json(job: str, system: str, user: str, cfg=None, max_tokens: int = 1500) -> Dict[str, Any]:
    """Ask the job's model for a JSON object; goes down the chain if a model fails or returns no JSON."""
    last, skipped = None, []
    for p, name in _each_model(job, cfg, skipped):
        try:
            r = p.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                       max_tokens=max_tokens, temperature=0, extra_body=getattr(p, "options", None))
            m = re.search(r"\{.*\}", r.text, re.S)
            if m:
                out = json.loads(m.group(0))
                out["_model"] = name
                return out
            last = ValueError(f"{name} returned no JSON: {r.text[:200]!r}" if (r.text or "").strip() else
                              f"{name} returned an empty answer (a thinking model may have used up the {max_tokens} answer tokens)")
        except Exception as exc:  # try the next model, then give up with the last error
            last = exc
    raise RuntimeError(f"model call failed for job {job}: {last or '; '.join(skipped) or 'no model configured'}")


def chat_text(job: str, messages: list, cfg=None, max_tokens: int = 2000, temperature: float = 0.7) -> Dict[str, Any]:
    """A plain conversation turn with the job's model, down the chain on failure. Returns {text, model}."""
    last, skipped = None, []
    for p, name in _each_model(job, cfg, skipped):
        try:
            r = p.chat(messages, max_tokens=max_tokens, temperature=temperature, extra_body=getattr(p, "options", None))
            if r.text and r.text.strip():
                return {"text": r.text.strip(), "model": name}
            last = ValueError(f"{name} returned nothing")
        except Exception as exc:
            last = exc
    raise RuntimeError(f"model call failed for job {job}: {last or '; '.join(skipped) or 'no model configured'}")


def worker(task: str, args: Dict[str, Any], cfg=None, timeout: int = 600) -> Dict[str, Any]:
    cfg = cfg or settings()
    url = f'http://{cfg["browser"]["worker_host"]}:{cfg["browser"]["worker_port"]}/run'
    req = urllib.request.Request(url, data=json.dumps({"task": task, "args": args}).encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())
