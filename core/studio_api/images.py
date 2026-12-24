"""Images (Studio > Images): generate pictures, search openly licensed ones, and file every image into a project.

Generation is a background job (POST /api/images/generate returns a job id, GET /api/images/jobs/{id} reports it).
Results wait in a cache folder under $FAROCAST_HOME until they are saved. Every save names its destination explicitly:
a project folder for one platform (<project>/<platform>/images/<project>-NN.<ext>), the project's shared folder
(<project>/shared-assets/images/), or the unfiled collection under $FAROCAST_HOME. A provenance file <image>.json is
written next to each saved image and the save is recorded in the audit log. Every provider, model, size, folder and
search source is a setting (`images:` in config/defaults.yaml); keys come from the key file through ${NAME} and are
never printed or logged here.
"""
from __future__ import annotations

import base64
import datetime as dt
import fnmatch
import hashlib
import io
import ipaddress
import json
import logging
import os
import pathlib
import re
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

router = APIRouter()
log = logging.getLogger("farocast.studio.images")

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
_FORMAT_EXT = {"PNG": ".png", "JPEG": ".jpg", "GIF": ".gif", "WEBP": ".webp"}
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")
_JOB_ID = re.compile(r"^[a-f0-9]{32}$")
_FOLDER = re.compile(r"^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)?$")
_MODEL = re.compile(r"^[A-Za-z0-9._:/-]{1,200}$")
KINDS = ("generated", "found", "uploaded", "other")

_JOBS: Dict[str, Dict[str, Any]] = {}
_LOCK = threading.Lock()


def _app():
    from studio_api import app as A  # late import: app imports this module
    return A


def _files():
    from studio_api import files as F
    return F


def _ic(c: Dict[str, Any]) -> Dict[str, Any]:
    ic = c.get("images")
    if not ic:
        raise HTTPException(500, "the images settings block is missing from config/defaults.yaml")
    return ic


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _dir_setting(c: Dict[str, Any], key: str) -> pathlib.Path:
    v = _ic(c).get(key)
    if not v:
        raise HTTPException(500, f"images.{key} is not set")
    return pathlib.Path(v).expanduser()


def unfiled_dir(c: Dict[str, Any]) -> pathlib.Path:
    return _dir_setting(c, "unfiled_dir")


def cache_dir(c: Dict[str, Any]) -> pathlib.Path:
    return _dir_setting(c, "cache_dir")


# ---------- HTTP (one helper, so tests can replace it and nothing reaches the network) ----------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # redirects are followed by _http itself, after a host check
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _http(method: str, url: str, headers: Optional[Dict[str, str]] = None, body: Optional[bytes] = None,
          timeout: float = 60, max_bytes: Optional[int] = None) -> Tuple[int, Dict[str, str], bytes]:
    """One HTTP request; returns (status, headers, body). Does not follow redirects (see _download)."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            data = r.read(max_bytes + 1) if max_bytes else r.read()
            return r.status, {k.lower(): v for k, v in r.headers.items()}, data
    except urllib.error.HTTPError as e:
        data = e.read(200_000) if e.fp else b""
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, data


def _json_call(method: str, url: str, headers: Dict[str, str], payload: Optional[Dict[str, Any]] = None,
               timeout: float = 60) -> Tuple[int, Dict[str, Any]]:
    h = {"accept": "application/json", **headers}
    body = None
    if payload is not None:
        h["content-type"] = "application/json"
        body = json.dumps(payload).encode()
    status, _hd, data = _http(method, url, h, body, timeout)
    try:
        out = json.loads(data.decode("utf-8") or "{}")
    except ValueError:
        out = {"raw": data[:300].decode("utf-8", "replace")}
    return status, out if isinstance(out, dict) else {"items": out}


def _api_error(where: str, status: int, body: Dict[str, Any]) -> str:
    detail = body.get("detail") or body.get("error") or body.get("title") or body.get("raw") or ""
    if isinstance(detail, dict):
        detail = detail.get("message") or json.dumps(detail)[:200]
    return f"{where} answered {status}: {str(detail)[:300]}"


def _public_url_ok(url: str) -> bool:
    """True when the URL is http(s) and its host is a public address (never this machine or the local network)."""
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return True


def _download(url: str, c: Dict[str, Any], headers: Optional[Dict[str, str]] = None) -> bytes:
    """An image from the web or a data: URL, with a size cap; redirects are followed only to public hosts."""
    ic = _ic(c)
    limit = int(ic.get("max_bytes", 25_000_000))
    if url.startswith("data:"):
        m = re.match(r"^data:image/[a-z0-9.+-]+;base64,(.*)$", url, re.S | re.I)
        if not m:
            raise ValueError("only base64 image data URLs can be saved")
        data = base64.b64decode(m.group(1))
        if len(data) > limit:
            raise ValueError("that image is larger than images.max_bytes")
        return data
    h = {"user-agent": ic.get("user_agent", "Farocast-Studio"), "accept": "image/*", **(headers or {})}
    for _hop in range(4):
        if not _public_url_ok(url):
            raise ValueError("that address is not a public web address")
        status, hd, data = _http("GET", url, h, None, float(ic.get("timeout_seconds", 120)), limit)
        if status in (301, 302, 303, 307, 308) and hd.get("location"):
            url = urllib.parse.urljoin(url, hd["location"])
            continue
        if status != 200:
            raise ValueError(f"the image address answered {status}")
        if len(data) > limit:
            raise ValueError("that image is larger than images.max_bytes")
        return data
    raise ValueError("too many redirects")


# ---------- image bytes ----------

def _inspect(data: bytes) -> Dict[str, Any]:
    """Format, size and extension of image bytes; refuses anything that is not a PNG, JPEG, GIF or WebP."""
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
    except Exception:
        raise ValueError("that file is not an image Studio can read")
    if fmt not in _FORMAT_EXT:
        raise ValueError(f"{fmt} images are not supported; use PNG, JPEG, GIF or WebP")
    return {"ext": _FORMAT_EXT[fmt], "width": w, "height": h, "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


def slugify(text: str, words: int = 6) -> str:
    parts = re.findall(r"[a-z0-9]+", (text or "").lower())[:words]
    return "-".join(parts)[:60].strip("-") or "image"


def _write_numbered(folder: pathlib.Path, stem: str, ext: str, data: bytes, width: int) -> pathlib.Path:
    """Writes data as <stem>-NN<ext> with the next free number in that folder (never overwrites)."""
    folder.mkdir(parents=True, exist_ok=True)
    pat = re.compile(rf"^{re.escape(stem)}-(\d+)\.[A-Za-z0-9]+$")
    used = [int(m.group(1)) for p in folder.iterdir() if (m := pat.match(p.name))]
    n = max(used, default=0) + 1
    while True:
        target = folder / f"{stem}-{n:0{width}d}{ext}"
        try:
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)  # reserve the name
        except FileExistsError:
            n += 1
            continue
        os.close(fd)
        break
    tmp = folder / f".{target.name}.cf-tmp"
    try:
        tmp.write_bytes(data)
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        raise
    return target


def _write_sidecar(img: pathlib.Path, prov: Dict[str, Any]) -> pathlib.Path:
    side = img.with_name(img.name + ".json")
    tmp = img.with_name(f".{side.name}.cf-tmp")
    tmp.write_text(json.dumps(prov, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, side)
    return side


def _read_sidecar(img: pathlib.Path) -> Optional[Dict[str, Any]]:
    side = img.with_name(img.name + ".json")
    try:
        d = json.loads(side.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _audit(action: str, entity: str, after: Dict[str, Any]) -> None:
    A = _app()
    with A.db() as s:
        s.add(A.ledger.AuditEvent(actor="studio:images", action=action, entity_type="image", entity_id=entity[:100],
                                  after=after))
        s.commit()


# ---------- projects and destinations ----------

def _projects(c: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every project folder (sub-projects too): slug, title, folder relative to the workspace and its parent."""
    from studio_api import library as Lb
    root = _files()._root(c)
    try:
        titles = {k: v.get("title") for k, v in _files().projects().items()}
    except Exception:  # titles are a nicety; the folders are what matter
        titles = {}
    out = []
    for d, parent in Lb.project_dirs(c):
        out.append({"slug": d.name, "title": titles.get(d.name) or d.name.replace("-", " "),
                    "dir": str(d.resolve().relative_to(root)), "parent": parent})
    return out


def _platform_folders(c: Dict[str, Any], pdir: pathlib.Path) -> List[Dict[str, Any]]:
    """Platform folders a project has (or would get when created), for the destination picker."""
    lay = c.get("layout") or {}
    maps: Dict[str, str] = lay.get("platform_folders") or {}
    new = list((lay.get("new_project") or {}).get("platforms") or [])
    known = list(dict.fromkeys([*new, *(c.get("platforms") or {}), *maps.keys()]))
    folder = _ic(c).get("folder", "images")
    out = []
    for name in known:
        if not _FOLDER.match(name):
            continue
        exists = (pdir / name).is_dir()
        if not exists and name not in new:
            continue  # other names (x, linkedin/newsletter ...) only where that folder already exists
        out.append({"folder": name, "platform": maps.get(name, name), "exists": exists,
                    "images": (pdir / name / folder).is_dir()})
    out.sort(key=lambda x: (not x["exists"], x["folder"]))
    return out


class Dest(BaseModel):
    kind: str  # project | shared | unfiled
    project: Optional[str] = None
    platform: Optional[str] = None  # the platform folder inside the project, e.g. medium or linkedin/newsletter


def _resolve_dest(c: Dict[str, Any], dest: Dest) -> Dict[str, Any]:
    """Folder, file-name stem and plain description of a destination; refuses anything outside the workspace."""
    ic = _ic(c)
    if dest.kind == "unfiled":
        d = unfiled_dir(c)
        return {"dir": d, "stem": None, "label": "the unfiled collection", "workspace": False, "project": None,
                "platform": "unfiled"}
    if dest.kind not in ("project", "shared"):
        raise HTTPException(400, "destination kind must be project, shared or unfiled")
    if not dest.project:
        raise HTTPException(400, "choose a project")
    proj = next((p for p in _projects(c) if p["slug"] == dest.project), None)
    if not proj:
        raise HTTPException(404, f"no project folder named {dest.project}")
    F = _files()
    if dest.kind == "shared":
        rel = f'{proj["dir"]}/{ic.get("shared_dir", "shared-assets/images")}'
        platform, label = "shared", f'{proj["title"]}, shared assets'
    else:
        if not dest.platform or not _FOLDER.match(dest.platform):
            raise HTTPException(400, "choose a platform folder")
        offered = {p["folder"] for p in _platform_folders(c, F._root(c) / proj["dir"])}
        if dest.platform not in offered:
            raise HTTPException(400, f"{dest.platform} is not a platform folder of {proj['slug']}")
        rel = f'{proj["dir"]}/{dest.platform}/{ic.get("folder", "images")}'
        platform, label = dest.platform, f'{proj["title"]}, {dest.platform} images'
    d = F._safe(rel, c, must_exist=False)  # the same checks as the Files view: inside the workspace, not hidden
    return {"dir": d, "stem": proj["slug"], "label": label, "workspace": True, "project": proj["slug"],
            "platform": platform}


def _save_bytes(c: Dict[str, Any], dest: Dest, data: bytes, prov: Dict[str, Any], hint: str = "") -> Dict[str, Any]:
    """Validate, write <stem>-NN.<ext> and its provenance file, record the save; returns where it went."""
    try:
        meta = _inspect(data)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    r = _resolve_dest(c, dest)
    stem = r["stem"] or slugify(hint)
    width = int(_ic(c).get("number_width", 2))
    target = _write_numbered(r["dir"], stem, meta["ext"], data, width)
    prov = {**prov, "file": target.name, "saved": _now(), "width": meta["width"], "height": meta["height"],
            "bytes": meta["bytes"], "sha256": meta["sha256"],
            "destination": {"kind": dest.kind, "project": r["project"], "platform": r["platform"]}}
    side = _write_sidecar(target, prov)
    if r["workspace"]:
        path = str(target.relative_to(_files()._root(c)))
        out = {"path": path, "where": "workspace", "src": _raw_url(path), "thumb": _raw_url(path, True)}
    else:
        out = {"path": str(target), "where": "unfiled", "name": target.name, "src": _unfiled_url(target.name),
               "thumb": _unfiled_url(target.name, True)}
    out.update({"label": r["label"], "sidecar": side.name, "kind": prov.get("kind"), "project": r["project"],
                "platform": r["platform"]})
    _audit("image_saved", target.name, {"path": out["path"], "kind": prov.get("kind"), "destination": r["label"],
                                        "sidecar": side.name})
    return out


def _raw_url(path: str, thumb: bool = False) -> str:
    return f"/api/files/raw?path={urllib.parse.quote(path)}" + ("&thumb=true" if thumb else "")


def _unfiled_url(name: str, thumb: bool = False) -> str:
    return f"/api/images/unfiled/{urllib.parse.quote(name)}" + ("?thumb=true" if thumb else "")


@router.get("/api/images/destinations")
def destinations():
    """Projects and their platform folders, for the destination picker."""
    A = _app()
    c = A.cfg()
    ic = _ic(c)
    root = _files()._root(c)
    projects = []
    for p in _projects(c):
        projects.append({**p, "platforms": _platform_folders(c, root / p["dir"]),
                         "shared": f'{p["dir"]}/{ic.get("shared_dir", "shared-assets/images")}'})
    projects.sort(key=lambda p: (p["title"] or p["slug"]).lower())
    return {"projects": projects, "folder": ic.get("folder", "images"), "shared_dir": ic.get("shared_dir"),
            "unfiled_dir": str(unfiled_dir(c)), "number_width": int(ic.get("number_width", 2))}


# ---------- generation ----------

def _provider_cfg(c: Dict[str, Any], name: str) -> Dict[str, Any]:
    pc = (_ic(c).get("providers") or {}).get(name)
    if not pc:
        raise HTTPException(400, f"unknown image provider {name}")
    if not pc.get("enabled", True):
        raise HTTPException(400, f"{pc.get('label', name)} is turned off in Settings")
    return pc


def _shell_key(c: Dict[str, Any], name: str) -> Optional[str]:
    """The key's variable name when its value comes only from the shell environment (for example an export in
    ~/.bashrc) and not from Farocast's own key file. A paid call is refused then, unless images.allow_shell_keys
    is true: a token left in the shell can belong to someone else's account."""
    if _ic(c).get("allow_shell_keys"):
        return None
    return _shell_var(c, name)


def _shell_var(c: Dict[str, Any], name: str) -> Optional[str]:
    """The key's variable name when its value comes only from the shell, whether or not that is allowed."""
    from cf_config import in_process_env, load_raw, read_env_file, secrets_path
    raw = (((load_raw() or {}).get("images") or {}).get("providers") or {}).get(name) or {}
    ref = re.search(r"\$\{([A-Z0-9_]+)\}", str(raw.get("api_key", "")))
    if not ref:
        return None
    var = ref.group(1)
    if in_process_env(var) and not read_env_file(secrets_path()).get(var):
        return var
    return None


def _is_browser(pc: Dict[str, Any]) -> bool:
    """A provider run by the browser worker in your own Chrome (ChatGPT, Gemini) rather than an API with a key."""
    return bool(pc.get("task"))


def _ready(c: Dict[str, Any], name: str, pc: Dict[str, Any], worker_tasks: Optional[List[str]],
           raw: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    if not pc.get("enabled", True):
        return False, "Turned off in Settings"
    if _is_browser(pc):
        if worker_tasks is None:
            return False, "The browser worker is not running"
        if pc.get("task") not in worker_tasks:
            return False, f"The browser worker has no {pc.get('task')} task yet; restart it"
        return True, ""
    if not pc.get("api_key"):
        ref = re.search(r"\$\{([A-Z0-9_]+)\}", str(((raw or {}).get(name) or {}).get("api_key", "")))
        return False, f"No key yet: add {ref.group(1) if ref else 'the key'} in Settings > Keys"
    shell = _shell_key(c, name)
    if shell:
        return False, f"{shell} comes from your shell, not from Settings > Keys. Save a key there, or allow keys from your shell"
    return True, ""


def _worker_tasks(c: Dict[str, Any]) -> Optional[List[str]]:
    from agent import runner
    tasks = runner.worker_tasks(c)
    return tasks or None


@router.get("/api/images/providers")
def providers():
    """Image providers with their models and whether each is ready, sizes, and the web search sources."""
    import cf_config
    A = _app()
    c = A.cfg()
    ic = _ic(c)
    raw = (cf_config.load_raw().get("images") or {}).get("providers") or {}  # ${NAME} unexpanded: key names only
    tasks = _worker_tasks(c)
    out = []
    for name, pc in (ic.get("providers") or {}).items():
        ok, why = _ready(c, name, pc, tasks, raw)
        out.append({"id": name, "label": pc.get("label", name), "ready": ok, "why": why,
                    "models": pc.get("models") or ([pc["default_model"]] if pc.get("default_model") else []),
                    "default_model": pc.get("default_model"), "max_count": int(pc.get("max_count", 4)),
                    "browser": _is_browser(pc), "note": pc.get("note"), "experimental": bool(pc.get("experimental_flag")),
                    "shell_key": None if _is_browser(pc) or not pc.get("api_key") else _shell_var(c, name)})
    src = (ic.get("search") or {}).get("sources") or {}
    sources = [{"id": k, "label": v.get("label", k), "browser": bool(v.get("task")),
                "ready": (not v.get("task")) or (tasks is not None and v.get("task") in tasks),
                "note": v.get("note"), "default": k in ((ic.get("search") or {}).get("default_sources") or [])}
               for k, v in src.items() if v.get("enabled", True)]
    sizes = [{"id": k, "label": v.get("label", k)} for k, v in (ic.get("sizes") or {}).items()]
    return {"providers": out, "allow_shell_keys": bool(ic.get("allow_shell_keys")), "default_provider": ic.get("default_provider"), "sizes": sizes,
            "default_size": ic.get("default_size"), "sources": sources}


class GenerateReq(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    provider: Optional[str] = None
    model: Optional[str] = None
    size: Optional[str] = None
    count: int = Field(1, ge=1, le=8)


def _size(c: Dict[str, Any], size: Optional[str]) -> Dict[str, Any]:
    ic = _ic(c)
    sizes = ic.get("sizes") or {}
    key = size or ic.get("default_size") or next(iter(sizes), None)
    if key not in sizes:
        raise HTTPException(400, f"unknown size {size}; choose one of {', '.join(sizes)}")
    return {"id": key, **sizes[key]}


def _auth(pc: Dict[str, Any]) -> Dict[str, str]:
    return {"authorization": f"Bearer {pc.get('api_key', '')}"}


def gen_replicate(c, pc, prompt, model, size, count) -> List[Dict[str, Any]]:
    base = pc.get("base_url", "https://api.replicate.com/v1").rstrip("/")
    timeout = float(_ic(c).get("timeout_seconds", 120))
    inp = {"prompt": prompt, "aspect_ratio": size.get("aspect", "1:1"), "num_outputs": count,
           "output_format": pc.get("output_format", "png"), **(pc.get("input") or {})}
    status, body = _json_call("POST", f"{base}/models/{model}/predictions",
                              {**_auth(pc), "prefer": f"wait={int(pc.get('wait_seconds', 60))}"}, {"input": inp}, timeout)
    if status >= 400:
        raise RuntimeError(_api_error("Replicate", status, body))
    import time
    deadline = time.time() + timeout
    while body.get("status") not in ("succeeded", "failed", "canceled"):
        if time.time() > deadline:
            raise RuntimeError("Replicate did not finish in time; try again or raise images.timeout_seconds")
        time.sleep(float(pc.get("poll_seconds", 2)))
        get = (body.get("urls") or {}).get("get") or f"{base}/predictions/{body.get('id')}"
        status, body = _json_call("GET", get, _auth(pc), None, timeout)
        if status >= 400:
            raise RuntimeError(_api_error("Replicate", status, body))
    if body.get("status") != "succeeded":
        raise RuntimeError(f"Replicate {body.get('status')}: {str(body.get('error') or '')[:300]}")
    outs = body.get("output") or []
    outs = [outs] if isinstance(outs, str) else outs
    res = []
    for u in outs[:count]:
        host = urllib.parse.urlsplit(u).hostname or ""
        hdr = _auth(pc) if host.endswith("api.replicate.com") else None  # file links on the API need the key
        res.append({"data": _download(u, c, hdr), "remote_id": body.get("id")})
    if not res:
        raise RuntimeError("Replicate finished without an image")
    return res


def gen_openai(c, pc, prompt, model, size, count) -> List[Dict[str, Any]]:
    base = pc.get("base_url", "https://api.openai.com/v1").rstrip("/")
    payload = {"model": model, "prompt": prompt, "n": count, "size": size.get("openai", "1024x1024"),
               **({"quality": pc["quality"]} if pc.get("quality") else {})}
    status, body = _json_call("POST", f"{base}/images/generations", _auth(pc), payload,
                              float(_ic(c).get("timeout_seconds", 120)))
    if status >= 400:
        raise RuntimeError(_api_error("OpenAI", status, body))
    res = []
    for d in body.get("data") or []:
        if d.get("b64_json"):
            res.append({"data": base64.b64decode(d["b64_json"]), "revised_prompt": d.get("revised_prompt")})
        elif d.get("url"):
            res.append({"data": _download(d["url"], c), "revised_prompt": d.get("revised_prompt")})
    if not res:
        raise RuntimeError("OpenAI answered without an image")
    return res


def gen_openrouter(c, pc, prompt, model, size, count) -> List[Dict[str, Any]]:
    base = pc.get("base_url", "https://openrouter.ai/api/v1").rstrip("/")
    res = []
    for _ in range(count):  # one picture per call; these models answer with a single image
        payload = {"model": model, "messages": [{"role": "user", "content": prompt}], "modalities": ["image", "text"],
                   "image_config": {"aspect_ratio": size.get("aspect", "1:1")}}
        status, body = _json_call("POST", f"{base}/chat/completions", _auth(pc), payload,
                                  float(_ic(c).get("timeout_seconds", 120)))
        if status >= 400 or body.get("error"):
            raise RuntimeError(_api_error("OpenRouter", status, body.get("error") if isinstance(body.get("error"), dict) else body))
        msg = ((body.get("choices") or [{}])[0].get("message") or {})
        for im in msg.get("images") or []:
            url = (im.get("image_url") or {}).get("url") if isinstance(im, dict) else None
            if url:
                res.append({"data": _download(url, c), "note": (msg.get("content") or "")[:300] or None})
    if not res:
        raise RuntimeError("OpenRouter answered without an image; pick a model that can output images")
    return res


def gen_chrome(c, pc, prompt, model, size, count, job_dir: pathlib.Path) -> List[Dict[str, Any]]:
    """ChatGPT or Gemini in your own logged-in Chrome, through the browser worker (the provider's task). Experimental
    and off by default (experimental.chatgpt_images, experimental.gemini_images): it automates a site whose terms may
    not allow it."""
    from agent.runtime import worker
    label = pc.get("label", "The browser task")
    flag = pc.get("experimental_flag") or "chatgpt_images"
    if not (c.get("experimental") or {}).get(flag):
        raise RuntimeError(f"{label} is an experimental feature and is off. Turn it on in Settings > Safety and schedule "
                           f"(experimental.{flag}) if you accept the risk, or use an image API instead.")
    text = pc.get("prompt_template", "{prompt}").format(prompt=prompt, aspect=size.get("aspect", "1:1"),
                                                        size=size.get("label", ""))
    tmp = job_dir / "browser"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        r = worker(pc.get("task", "chatgpt.image"), {"prompt": text, "out_dir": str(tmp)}, c,
                   timeout=int(pc.get("wait_seconds", 240)) + 120)
    except Exception as exc:
        raise RuntimeError(f"The browser worker is not answering: {exc}")
    if not r.get("ok"):
        raise RuntimeError(str(r.get("error") or f"the {label} task failed")[:500])
    res = []
    for f in (r.get("result") or {}).get("files") or []:
        p = pathlib.Path(f.get("path", "")).resolve()
        if tmp.resolve() not in p.parents or not p.is_file():
            continue
        res.append({"data": p.read_bytes(), "note": f.get("how"), "chat_url": (r.get("result") or {}).get("chat_url")})
        p.unlink(missing_ok=True)
    if not res:
        raise RuntimeError(f"{label} did not return an image")
    return res


GENERATORS = {"replicate": gen_replicate, "openai": gen_openai, "openrouter": gen_openrouter}


def _job_view(j: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in j.items() if not k.startswith("_")}


def _save_job(c: Dict[str, Any], j: Dict[str, Any]) -> None:
    d = cache_dir(c) / j["id"]
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / ".job.json.tmp"
    tmp.write_text(json.dumps(_job_view(j), indent=2), encoding="utf-8")
    os.replace(tmp, d / "job.json")


def _run_job(job_id: str) -> None:
    A = _app()
    c = A.cfg()
    with _LOCK:
        j = _JOBS[job_id]
        j["status"] = "running"
        j["started"] = _now()
    jd = cache_dir(c) / job_id
    jd.mkdir(parents=True, exist_ok=True)
    try:
        pc = _provider_cfg(c, j["provider"])
        size = _size(c, j["size"])
        if _is_browser(pc):
            got = gen_chrome(c, pc, j["prompt"], j["model"], size, j["count"], jd)
        else:
            fn = GENERATORS.get(j["provider"])
            if not fn:
                raise RuntimeError(f"no generator for provider {j['provider']}")
            if not pc.get("api_key"):
                raise RuntimeError(f"{pc.get('label', j['provider'])} has no key yet; add it in Settings > Keys")
            got = fn(c, pc, j["prompt"], j["model"], size, j["count"])
        results = []
        for i, g in enumerate(got, 1):
            meta = _inspect(g["data"])
            name = f"{i:02d}{meta['ext']}"
            (jd / name).write_bytes(g["data"])
            results.append({"name": name, "index": i, "width": meta["width"], "height": meta["height"],
                            "bytes": meta["bytes"], "src": f"/api/images/cache/{job_id}/{name}",
                            "note": g.get("note") or g.get("revised_prompt"), "remote_id": g.get("remote_id"),
                            "chat_url": g.get("chat_url")})
        with _LOCK:
            j.update(status="done", results=results, finished=_now())
    except Exception as exc:  # the job records its own failure; the API keeps running
        log.warning("image job %s failed: %s", job_id, type(exc).__name__)
        with _LOCK:
            j.update(status="failed", error=str(exc)[:600], finished=_now())
    finally:
        try:
            _save_job(c, j)
        except OSError:
            pass


@router.post("/api/images/generate")
def generate(b: GenerateReq):
    A = _app()
    c = A.cfg()
    ic = _ic(c)
    provider = b.provider or ic.get("default_provider")
    pc = _provider_cfg(c, provider)
    model = b.model or pc.get("default_model") or ""
    browser = _is_browser(pc)
    if not browser and not _MODEL.match(model):
        raise HTTPException(400, "choose a model")
    if not browser and not pc.get("api_key"):
        raise HTTPException(400, f"{pc.get('label', provider)} has no key yet; add it in Settings > Keys")
    if not browser and _shell_key(c, provider):
        raise HTTPException(400, f"{_shell_key(c, provider)} comes from your shell, not from Settings > Keys; save your own key there to use it")
    size = _size(c, b.size)
    count = min(b.count, int(pc.get("max_count", 4)))
    job_id = uuid.uuid4().hex
    j = {"id": job_id, "status": "queued", "provider": provider, "provider_label": pc.get("label", provider),
         "model": model if not browser else (model or pc.get("label", provider)), "size": size["id"], "count": count,
         "prompt": b.prompt.strip(), "created": _now(), "results": [], "error": None}
    with _LOCK:
        _JOBS[job_id] = j
    threading.Thread(target=_run_job, args=(job_id,), name=f"image-{job_id[:8]}", daemon=True).start()
    return {"job": job_id, "status": "queued"}


def _load_job(c: Dict[str, Any], job_id: str) -> Dict[str, Any]:
    if not _JOB_ID.match(job_id):
        raise HTTPException(400, "not a job id")
    with _LOCK:
        if job_id in _JOBS:
            return _job_view(_JOBS[job_id])
    f = cache_dir(c) / job_id / "job.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    raise HTTPException(404, "no such image job")


@router.get("/api/images/jobs/{job_id}")
def job(job_id: str):
    return _load_job(_app().cfg(), job_id)


@router.get("/api/images/jobs")
def jobs(limit: int = 20):
    """Recent generation jobs, newest first (this session's, then the ones kept on disk)."""
    A = _app()
    c = A.cfg()
    seen: Dict[str, Dict[str, Any]] = {}
    with _LOCK:
        for k, v in _JOBS.items():
            seen[k] = _job_view(v)
    d = cache_dir(c)
    if d.exists():
        for f in d.glob("*/job.json"):
            if f.parent.name not in seen:
                try:
                    seen[f.parent.name] = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
    return sorted(seen.values(), key=lambda x: x.get("created") or "", reverse=True)[:max(1, min(limit, 100))]


def _thumb(f: pathlib.Path, c: Dict[str, Any]) -> pathlib.Path:
    fc = c.get("files") or {}
    tdir = pathlib.Path(fc.get("thumbs_dir") or cache_dir(c).parent / "thumbs").expanduser()
    t = tdir / (hashlib.sha1(str(f).encode()).hexdigest() + ".jpg")
    if not t.exists() or t.stat().st_mtime < f.stat().st_mtime:
        from PIL import Image
        t.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(f) as im:
            im.thumbnail((int(fc.get("thumb_px", 480)),) * 2)
            im.convert("RGB").save(t, quality=82)
    return t


def _serve(base: pathlib.Path, name: str, thumb: bool, c: Dict[str, Any]):
    if not _NAME.match(name) or pathlib.Path(name).suffix.lower() not in IMAGE_EXT:
        raise HTTPException(400, "not an image name")
    f = (base / name).resolve()
    if base.resolve() not in f.parents or not f.is_file():
        raise HTTPException(404, "not found")
    if thumb and f.suffix.lower() != ".gif":
        return FileResponse(_thumb(f, c))
    return FileResponse(f)


@router.get("/api/images/cache/{job_id}/{name}")
def cache_file(job_id: str, name: str, thumb: bool = False):
    c = _app().cfg()
    if not _JOB_ID.match(job_id):
        raise HTTPException(400, "not a job id")
    return _serve(cache_dir(c) / job_id, name, thumb, c)


@router.get("/api/images/unfiled/{name}")
def unfiled_file(name: str, thumb: bool = False):
    c = _app().cfg()
    return _serve(unfiled_dir(c), name, thumb, c)


# ---------- web search ----------

def _strip_html(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    t = re.sub(r"<[^>]+>", "", str(s))
    t = re.sub(r"\s+", " ", t).strip()
    import html
    return html.unescape(t)[:300] or None


def search_openverse(c, sc, q, n, page) -> List[Dict[str, Any]]:
    base = sc.get("base_url", "https://api.openverse.org/v1").rstrip("/")
    qs = urllib.parse.urlencode({"q": q, "page_size": n, "page": page, **(sc.get("params") or {})})
    status, body = _json_call("GET", f"{base}/images/?{qs}", {"user-agent": _ic(c).get("user_agent", "Farocast-Studio")},
                              None, float(sc.get("timeout_seconds", 20)))
    if status >= 400:
        raise RuntimeError(_api_error("Openverse", status, body))
    out = []
    for r in body.get("results") or []:
        lic = r.get("license")
        lic_name = (f"CC {lic.upper()} {r.get('license_version') or ''}".strip() if lic and lic not in ("cc0", "pdm")
                    else {"cc0": "CC0 (public domain)", "pdm": "Public domain mark"}.get(lic or "", lic))
        out.append({"id": f"openverse:{r.get('id')}", "source": "openverse", "source_label": sc.get("label", "Openverse"),
                    "title": r.get("title") or None, "image_url": r.get("url"), "thumb_url": r.get("thumbnail") or r.get("url"),
                    "page_url": r.get("foreign_landing_url"), "author": r.get("creator"), "author_url": r.get("creator_url"),
                    "licence": lic_name, "licence_url": r.get("license_url"), "licence_known": bool(lic),
                    "provider": r.get("provider"), "width": r.get("width"), "height": r.get("height"),
                    "attribution": r.get("attribution")})
    return out


def search_wikimedia(c, sc, q, n, page) -> List[Dict[str, Any]]:
    base = sc.get("base_url", "https://commons.wikimedia.org/w/api.php")
    params = {"action": "query", "format": "json", "generator": "search", "gsrsearch": f"{q} filetype:bitmap",
              "gsrnamespace": 6, "gsrlimit": n, "gsroffset": (page - 1) * n, "prop": "imageinfo",
              "iiprop": "url|size|mime|extmetadata", "iiurlwidth": int(sc.get("thumb_px", 480))}
    status, body = _json_call("GET", f"{base}?{urllib.parse.urlencode(params)}",
                              {"user-agent": _ic(c).get("user_agent", "Farocast-Studio")}, None,
                              float(sc.get("timeout_seconds", 20)))
    if status >= 400:
        raise RuntimeError(_api_error("Wikimedia Commons", status, body))
    pages = sorted(((body.get("query") or {}).get("pages") or {}).values(), key=lambda p: p.get("index", 0))
    out = []
    for p in pages:
        ii = (p.get("imageinfo") or [{}])[0]
        if not ii.get("url"):
            continue
        em = ii.get("extmetadata") or {}
        val = lambda k: (em.get(k) or {}).get("value")  # noqa: E731
        lic = val("LicenseShortName")
        title = _strip_html(val("ObjectName")) or re.sub(r"^File:|\.[A-Za-z0-9]+$", "", p.get("title") or "")
        out.append({"id": f"wikimedia:{p.get('pageid')}", "source": "wikimedia",
                    "source_label": sc.get("label", "Wikimedia Commons"), "title": title or None,
                    "image_url": ii.get("url"), "thumb_url": ii.get("thumburl") or ii.get("url"),
                    "page_url": ii.get("descriptionurl"), "author": _strip_html(val("Artist")), "author_url": None,
                    "licence": lic, "licence_url": val("LicenseUrl"), "licence_known": bool(lic),
                    "provider": "wikimedia", "width": ii.get("width"), "height": ii.get("height"),
                    "attribution": _strip_html(val("Attribution")) or None})
    return out


def search_google(c, sc, q, n, page) -> List[Dict[str, Any]]:
    """Google Images in the owner's own Chrome, through the browser worker (task google.images). Thumbnails and
    the pages they come from; the licence is never known, so every result says so. Experimental and off by default
    (experimental.google_images)."""
    from agent.runtime import worker
    if not (c.get("experimental") or {}).get("google_images"):
        raise RuntimeError("Google Images search through the browser is an experimental feature and is off. Turn it on "
                           "in Settings > Safety and schedule (experimental) if you accept the risk; Openverse search works without it.")
    url = sc.get("url", "https://www.google.com/search?udm=2&q={q}").replace("{q}", urllib.parse.quote_plus(q))
    try:
        r = worker(sc.get("task", "google.images"), {"url": url, "limit": n}, c, timeout=int(sc.get("timeout_seconds", 120)))
    except Exception as exc:
        raise RuntimeError(f"The browser worker is not answering: {exc}")
    if not r.get("ok"):
        raise RuntimeError(str(r.get("error") or "the Google Images task failed")[:400])
    note = sc.get("note", "Licence unknown, check before use")
    out = []
    for i, it in enumerate((r.get("result") or {}).get("items") or []):
        thumb = it.get("thumb_url")
        if not thumb:
            continue
        out.append({"id": f"google:{i}:{hashlib.sha1((it.get('page_url') or thumb).encode()).hexdigest()[:10]}",
                    "source": "google", "source_label": sc.get("label", "Google Images"), "title": it.get("title"),
                    "image_url": it.get("image_url"), "thumb_url": thumb, "page_url": it.get("page_url"),
                    "author": None, "author_url": None, "licence": None, "licence_url": None, "licence_known": False,
                    "note": note, "provider": it.get("domain"), "width": it.get("width"), "height": it.get("height"), "attribution": None})
    return out


SEARCHERS = {"openverse": search_openverse, "wikimedia": search_wikimedia, "google": search_google}


@router.get("/api/images/search")
def search(q: str, sources: Optional[str] = None, page: int = 1, per_source: Optional[int] = None):
    """Search the chosen sources at once; a source that fails reports its error without hiding the others."""
    A = _app()
    c = A.cfg()
    sconf = _ic(c).get("search") or {}
    q = q.strip()
    if not q:
        raise HTTPException(400, "type what to look for")
    names = [s for s in (sources.split(",") if sources else sconf.get("default_sources") or []) if s]
    known = sconf.get("sources") or {}
    bad = [s for s in names if s not in known or s not in SEARCHERS or not known[s].get("enabled", True)]
    if bad:
        raise HTTPException(400, f"unknown or turned off search source: {', '.join(bad)}")
    n = max(1, min(int(per_source or sconf.get("per_source", 20)), 50))
    page = max(1, min(page, 50))
    results: Dict[str, List[Dict[str, Any]]] = {}
    errors: Dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=max(1, len(names))) as ex:
        futs = {s: ex.submit(SEARCHERS[s], c, known[s], q, n, page) for s in names}
        for s, f in futs.items():
            try:
                results[s] = f.result()
            except Exception as exc:
                errors[s] = str(exc)[:400]
    items = [it for s in names for it in results.get(s, [])]
    return {"q": q, "page": page, "items": items, "errors": errors,
            "counts": {s: len(results.get(s, [])) for s in names}}


# ---------- saving ----------

class FoundImage(BaseModel):
    source: str
    image_url: Optional[str] = None
    thumb_url: Optional[str] = None
    page_url: Optional[str] = None
    title: Optional[str] = None
    author: Optional[str] = None
    author_url: Optional[str] = None
    licence: Optional[str] = None
    licence_url: Optional[str] = None
    licence_known: bool = False
    attribution: Optional[str] = None


class SaveReq(BaseModel):
    dest: Dest
    job: Optional[str] = None  # a generated result: job id and result name
    name: Optional[str] = None
    found: Optional[FoundImage] = None  # or a web search result


@router.post("/api/images/save")
def save(b: SaveReq):
    """Save one generated or found image to the chosen destination, with its provenance file."""
    A = _app()
    c = A.cfg()
    if b.job:
        j = _load_job(c, b.job)
        r = next((x for x in j.get("results") or [] if x.get("name") == b.name), None)
        if not r or not _NAME.match(b.name or ""):
            raise HTTPException(404, "that result is not in the job")
        f = cache_dir(c) / b.job / r["name"]
        if not f.is_file():
            raise HTTPException(404, "that result is no longer in the cache; generate it again")
        prov = {"kind": "generated", "prompt": j.get("prompt"), "provider": j.get("provider"),
                "provider_label": j.get("provider_label"), "model": j.get("model"), "size": j.get("size"),
                "created": j.get("finished") or j.get("created"), "job": j.get("id"), "remote_id": r.get("remote_id"),
                "chat_url": r.get("chat_url"), "note": r.get("note")}
        return _save_bytes(c, b.dest, f.read_bytes(), {k: v for k, v in prov.items() if v is not None}, j.get("prompt") or "")
    if b.found:
        fi = b.found
        sources = (_ic(c).get("search") or {}).get("sources") or {}
        if fi.source not in sources:
            raise HTTPException(400, f"unknown search source {fi.source}")
        data, used = None, None
        errors = []
        for u in [x for x in (fi.image_url, fi.thumb_url) if x]:
            try:
                data, used = _download(u, c), u
                break
            except ValueError as exc:
                errors.append(str(exc))
        if data is None:
            raise HTTPException(502, "could not fetch that image: " + ("; ".join(errors) or "no image address"))
        prov = {"kind": "found", "source": fi.source, "source_label": sources[fi.source].get("label", fi.source),
                "title": fi.title, "page_url": fi.page_url, "image_url": used, "full_size": used == fi.image_url,
                "author": fi.author, "author_url": fi.author_url, "licence": fi.licence or "unknown",
                "licence_url": fi.licence_url, "licence_known": fi.licence_known, "attribution": fi.attribution,
                "retrieved": _now()}
        if not fi.licence_known:
            prov["note"] = sources[fi.source].get("note", "Licence unknown, check before use")
        return _save_bytes(c, b.dest, data, {k: v for k, v in prov.items() if v is not None}, fi.title or "")
    raise HTTPException(400, "say which image to save: a generated result (job and name) or a search result")


@router.post("/api/images/upload")
async def upload(files: List[UploadFile] = File(...), dest_kind: str = Form(...), project: Optional[str] = Form(None),
                 platform: Optional[str] = Form(None)):
    """Images dropped or chosen in Studio, saved to the destination the picker chose (never a default folder)."""
    A = _app()
    c = A.cfg()
    dest = Dest(kind=dest_kind, project=project or None, platform=platform or None)
    _resolve_dest(c, dest)  # refuse a bad destination before reading any file
    limit = int(_ic(c).get("max_bytes", 25_000_000))
    saved, failed = [], []
    for up in files:
        name = pathlib.Path(up.filename or "file").name
        data = await up.read(limit + 1)
        if len(data) > limit:
            failed.append({"name": name, "error": "larger than images.max_bytes"})
            continue
        try:
            saved.append(_save_bytes(c, dest, data, {"kind": "uploaded", "original_name": name, "created": _now()},
                                     pathlib.Path(name).stem))
        except HTTPException as exc:
            failed.append({"name": name, "error": exc.detail})
    if not saved and failed:
        raise HTTPException(400, "; ".join(f'{f["name"]}: {f["error"]}' for f in failed))
    return {"saved": saved, "failed": failed}


class FileReq(BaseModel):
    name: str  # an image in the unfiled collection
    dest: Dest


@router.post("/api/images/file")
def file_unfiled(b: FileReq):
    """Move an image from the unfiled collection into a project folder; its provenance file goes with it."""
    A = _app()
    c = A.cfg()
    if b.dest.kind == "unfiled":
        raise HTTPException(400, "choose a project folder")
    if not _NAME.match(b.name) or pathlib.Path(b.name).suffix.lower() not in IMAGE_EXT:
        raise HTTPException(400, "not an image name")
    ud = unfiled_dir(c)
    src = (ud / b.name).resolve()
    if ud.resolve() not in src.parents or not src.is_file():
        raise HTTPException(404, "no such image in the unfiled collection")
    prov = _read_sidecar(src) or {"kind": "other"}
    prov = {k: v for k, v in prov.items() if k not in ("file", "saved", "destination", "width", "height", "bytes", "sha256")}
    prov["filed_from"] = b.name
    out = _save_bytes(c, b.dest, src.read_bytes(), prov, pathlib.Path(b.name).stem)
    src.unlink()
    src.with_name(src.name + ".json").unlink(missing_ok=True)
    return out


# ---------- the collection ----------

def _collect(c: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every image in the workspace and in the unfiled collection, with project, platform folder and source kind."""
    F = _files()
    root = F._root(c)
    ic = _ic(c)
    folder = ic.get("folder", "images")
    shared = ic.get("shared_dir", "shared-assets/images")
    maps: Dict[str, str] = (c.get("layout") or {}).get("platform_folders") or {}
    projs = sorted(_projects(c), key=lambda p: -len(p["dir"]))
    titles = {p["slug"]: p["title"] for p in projs}
    skip = list(ic.get("collection_skip") or [".*"])  # hidden folders (.git, .claude worktrees ...) are not content
    found = []
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if not F._hidden(d, c) and not any(fnmatch.fnmatch(d, pat) for pat in skip)]
        names = set(fn)
        for n in fn:
            if pathlib.Path(n).suffix.lower() not in IMAGE_EXT or n.startswith("."):
                continue
            p = pathlib.Path(dp) / n
            try:
                st = p.stat()
            except OSError:
                continue
            rel = str(p.relative_to(root))
            proj = next((x for x in projs if rel.startswith(x["dir"] + "/")), None)
            inner = rel[len(proj["dir"]) + 1:] if proj else rel
            parent = inner.rsplit("/", 1)[0] if "/" in inner else ""
            if parent == shared or parent.startswith("shared-assets"):
                plat = "shared"
            elif parent.endswith("/" + folder):
                plat = parent[: -len(folder) - 1]
            else:
                plat = parent.split("/")[0] if parent else "top folder"
            prov = _read_sidecar(p) if (n + ".json") in names else None
            kind = (prov or {}).get("kind")
            found.append({"path": rel, "name": n, "where": "workspace", "project": proj["slug"] if proj else None,
                          "project_title": titles.get(proj["slug"]) if proj else None, "folder": plat,
                          "platform": maps.get(plat, plat), "kind": kind if kind in KINDS else "other",
                          "bytes": st.st_size, "mtime": st.st_mtime, "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                          "src": _raw_url(rel), "thumb": _raw_url(rel, True), "provenance": prov})
    ud = unfiled_dir(c)
    if ud.is_dir():
        names = {x.name for x in ud.iterdir()}
        for p in ud.iterdir():
            if p.suffix.lower() not in IMAGE_EXT or not p.is_file() or p.name.startswith("."):
                continue
            st = p.stat()
            prov = _read_sidecar(p) if (p.name + ".json") in names else None
            kind = (prov or {}).get("kind")
            found.append({"path": str(p), "name": p.name, "where": "unfiled", "project": None, "project_title": None,
                          "folder": "unfiled", "platform": "unfiled", "kind": kind if kind in KINDS else "other",
                          "bytes": st.st_size, "mtime": st.st_mtime, "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                          "src": _unfiled_url(p.name), "thumb": _unfiled_url(p.name, True), "provenance": prov})
    found.sort(key=lambda x: x["mtime"], reverse=True)
    return found


def _split(v: Optional[str]) -> List[str]:
    return [x for x in (v or "").split(",") if x]


# Project filter keys for images that belong to no project: the unfiled collection, and workspace folders that are
# not projects (such as 00-misc).
_PKEY_LABEL = {"unfiled": "Unfiled collection", "_none": "Outside any project"}


def _pkey(x: Dict[str, Any]) -> str:
    return x["project"] or ("unfiled" if x["where"] == "unfiled" else "_none")


@router.get("/api/images/collection")
def collection(project: Optional[str] = None, platform: Optional[str] = None, source: Optional[str] = None,
               q: Optional[str] = None, offset: int = 0, limit: int = 60):
    """Every image, newest first. Filters take comma-separated values: project (slug, "unfiled" or "_none"), platform
    (the folder: medium, shared, unfiled ...) and source (generated, found, uploaded, other). Facet counts cover the
    whole collection, so the filter panel can show how many images each choice holds."""
    A = _app()
    c = A.cfg()
    allx = _collect(c)
    projs, plats, srcs = set(_split(project)), set(_split(platform)), set(_split(source))
    words = [w for w in (q or "").lower().split() if w]

    def keep(x):
        pk = _pkey(x)
        return ((not projs or pk in projs) and (not plats or x["folder"] in plats) and (not srcs or x["kind"] in srcs)
                and all(w in x["path"].lower() for w in words))
    items = [x for x in allx if keep(x)]
    facets: Dict[str, Dict[str, Dict[str, Any]]] = {"project": {}, "platform": {}, "source": {}}
    for x in allx:
        pk = _pkey(x)
        e = facets["project"].setdefault(pk, {"label": x["project_title"] or _PKEY_LABEL.get(pk, pk), "count": 0})
        e["count"] += 1
        facets["platform"].setdefault(x["folder"], {"label": x["folder"], "platform": x["platform"], "count": 0})["count"] += 1
        facets["source"].setdefault(x["kind"], {"label": x["kind"], "count": 0})["count"] += 1
    offset = max(0, offset)
    limit = max(1, min(limit, 200))
    return {"total": len(items), "all": len(allx), "items": items[offset:offset + limit], "facets": facets,
            "unfiled_dir": str(unfiled_dir(c))}
