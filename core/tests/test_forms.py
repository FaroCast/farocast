"""Form tasks in Studio: the templates hold placeholders only, a template-only task (Patreon) never reaches the browser,
and a run hands the worker the task, the typed values and a screenshot folder. The worker is a stand-in.

Run: python -m pytest core/tests/test_forms.py
"""
from __future__ import annotations

import os
import pathlib
import re
import sys
import tempfile

import yaml

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-forms-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from fastapi.testclient import TestClient  # noqa: E402

from agent import runner, runtime  # noqa: E402
from studio_api import app as A  # noqa: E402
from studio_api import forms as F  # noqa: E402

client = TestClient(A.app)


def _stand_in(monkeypatch, result=None):
    calls = []

    def worker(task, args, cfg=None, timeout=600):
        calls.append((task, args))
        return {"ok": True, "result": result or {"url": "https://example.org/f", "screenshot": f"{args['shots']}/form.png",
                                                 "filled": [], "refused": [], "final_buttons": ["Save"]}, "log": ["done"]}
    monkeypatch.setattr(runtime, "worker", worker)
    monkeypatch.setattr(runner, "worker_tasks", lambda cfg: ["forms.fill", "forms.open_pages"])
    _on(monkeypatch)
    return calls


def _on(monkeypatch, on=True):
    base = A.cfg
    monkeypatch.setattr(A, "cfg", lambda: {**base(), "forms": {**(base().get("forms") or {}), "enabled": on}})


def test_form_tasks_are_off_until_turned_on(monkeypatch):
    calls = _stand_in(monkeypatch)
    _on(monkeypatch, False)
    r = client.post("/api/forms/run", json={"id": "template:signup-pages"})
    assert r.status_code == 409 and "forms.enabled" in r.json()["detail"] and calls == []


def test_templates_are_placeholders_only():
    files = sorted(F.TEMPLATES.glob("*.yaml"))
    assert {f.stem for f in files} >= {"tiktok-developer-app", "linkedin-experience", "patreon-setup-kit", "signup-pages"}
    for f in files:
        spec = yaml.safe_load(f.read_text())
        assert spec["task"] in F.TASKS, f
        text = f.read_text().lower()
        assert not re.search(r"[\w.-]+@[\w-]+\.\w+", text), f"{f.name} holds an address"
        for v in re.findall(r'value: "([^"]*)"', f.read_text()):
            assert F.PLACEHOLDER.fullmatch(v), f"{f.name}: {v} is not a placeholder"


def test_list_shows_templates_and_their_placeholders():
    r = client.get("/api/forms").json()
    tiktok = next(t for t in r["tasks"] if t["id"] == "template:tiktok-developer-app")
    assert "app_name" in tiktok["placeholders"] and tiktok["task"] == "forms.fill"
    assert next(t for t in r["tasks"] if t["id"] == "template:patreon-setup-kit")["template_only"] is True


def test_patreon_template_never_reaches_the_browser(monkeypatch):
    calls = _stand_in(monkeypatch)
    r = client.post("/api/forms/run", json={"id": "template:patreon-setup-kit", "values": {"page_name": "x"}})
    assert r.status_code == 409 and calls == []


def test_run_passes_values_and_a_screenshot_folder(monkeypatch):
    calls = _stand_in(monkeypatch)
    r = client.post("/api/forms/run", json={"id": "template:linkedin-experience", "values": {"job_title": "Engineer", "company": ""}})
    assert r.status_code == 200, r.text
    task, args = calls[0]
    assert task == "forms.fill" and args["values"] == {"job_title": "Engineer"}
    assert "linkedin.com" in args["url"] and args["fields"][0]["label"] == "Title"
    assert pathlib.Path(args["shots"]).parent.name == "forms"
    assert r.json()["pages"][0]["image"].startswith("/api/runs/forms/screenshot?path=")


def test_unknown_or_escaping_ids_are_refused(monkeypatch):
    calls = _stand_in(monkeypatch)
    for bad in ("template:../../config/local", "elsewhere:x", "template:nope"):
        assert client.post("/api/forms/run", json={"id": bad}).status_code == 404
    assert calls == []


def test_worker_without_form_tasks_says_restart(monkeypatch):
    _stand_in(monkeypatch)
    monkeypatch.setattr(runner, "worker_tasks", lambda cfg: ["x.post"])
    r = client.post("/api/forms/run", json={"id": "template:signup-pages"})
    assert r.status_code == 503 and "restart" in r.json()["detail"]
