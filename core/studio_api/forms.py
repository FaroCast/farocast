"""Form tasks: saved browser tasks that fill a web form, or open sign-up and key pages, and leave the final press to
the owner (browser worker tasks forms.fill and forms.open_pages, core/worker/tasks/forms.mjs).

Templates ship in shared/form-tasks; the owner's own tasks are YAML files in forms.tasks_dir (default: form-tasks in
the Farocast data folder). Studio lists both and runs one with the placeholder values typed in. A task marked
template_only is never run from here. The worker refuses secrets on its own; nothing here types or stores any.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re
from typing import Any, Dict
from urllib.parse import quote

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()
TEMPLATES = pathlib.Path(__file__).resolve().parents[2] / "shared" / "form-tasks"
TASKS = {"forms.fill", "forms.open_pages"}
PLACEHOLDER = re.compile(r"\{\{\s*([\w.-]+)\s*\}\}")


def _mine(c) -> pathlib.Path:
    import cf_config
    d = ((c.get("forms") or {}).get("tasks_dir") or "").strip()
    return pathlib.Path(d).expanduser() if d else cf_config.cf_home() / "form-tasks"


def _folders(c) -> Dict[str, pathlib.Path]:
    return {"template": TEMPLATES, "mine": _mine(c)}


def _view(source: str, f: pathlib.Path) -> Dict[str, Any]:
    spec = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    return {"id": f"{source}:{f.stem}", "source": source, "name": spec.get("name") or f.stem, "task": spec.get("task"),
            "note": spec.get("note") or "", "template_only": bool(spec.get("template_only")),
            "placeholders": sorted(set(PLACEHOLDER.findall(yaml.safe_dump(spec)))), "spec": spec}


@router.get("/api/forms")
def list_forms():
    """Every form task (templates and the owner's own), its placeholders, and the default values from the settings."""
    from studio_api import app as A
    c = A.cfg()
    out = []
    for source, folder in _folders(c).items():
        if folder.is_dir():
            out += [_view(source, f) for f in sorted(folder.glob("*.yaml"))]
    values = {k: v for k, v in ((c.get("forms") or {}).get("values") or {}).items() if v}
    return {"tasks": out, "values": values, "folder": str(_mine(c))}


class RunBody(BaseModel):
    id: str
    values: Dict[str, str] = {}


def _load(c, task_id: str) -> Dict[str, Any]:
    source, _, stem = task_id.partition(":")
    folder = _folders(c).get(source)
    if not folder or not re.fullmatch(r"[\w-]+", stem or "") or not (folder / f"{stem}.yaml").is_file():
        raise HTTPException(404, "no such form task")
    return _view(source, folder / f"{stem}.yaml")


@router.post("/api/forms/run")
def run_form(body: RunBody):
    """Run one form task in the browser worker. Returns what was filled, refused and skipped, the buttons left for the
    owner and the screenshots. Nothing is ever submitted."""
    from agent import runner
    from agent.runtime import worker
    from studio_api import app as A
    A.require("forms", "Form tasks")
    c = A.cfg()
    t = _load(c, body.id)
    if t["template_only"]:
        raise HTTPException(409, "This form task is a template only. Copy it into your form-tasks folder and remove template_only to run it.")
    if t["task"] not in TASKS:
        raise HTTPException(400, f"unknown form task type {t['task']}")
    if t["task"] not in runner.worker_tasks(c):
        raise HTTPException(503, "The browser worker does not know form tasks yet: restart it once (farocast restart) to load them.")
    shots = runner.runs_dir(c) / "forms" / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    args = {k: v for k, v in t["spec"].items() if k not in ("name", "note", "task")}
    args["values"] = {**(args.get("values") or {}), **{k: v for k, v in body.values.items() if v}}
    args["shots"] = str(shots)
    try:
        res = worker(t["task"], args, c)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"The browser worker is not answering: {exc}")
    if not res.get("ok"):
        raise HTTPException(502, (res.get("error") or "the form task failed")[:500])
    r = res.get("result") or {}
    pages = r.get("pages") or [r]
    for p in pages:
        if p.get("screenshot"):
            p["image"] = f"/api/runs/forms/screenshot?path={quote(p['screenshot'])}"
    return {"task": t["task"], "name": t["name"], "pages": pages, "log": res.get("log") or []}
