"""First-run wizard API: fresh-install defaults are safe, each step saves, browser mode needs consent.

Runs against a throwaway data folder and settings file. Run: python -m pytest core/tests
"""
from __future__ import annotations

import pathlib
import sys
import tempfile

import yaml

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-setup-test-"))
REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "core"), str(REPO / "shared")]


def _client(monkeypatch):
    monkeypatch.setenv("FAROCAST_HOME", str(_TMP / "home"))
    monkeypatch.setenv("FAROCAST_CONFIG", str(_TMP / "config.yaml"))
    (_TMP / "config.yaml").write_text("{}\n")
    from fastapi.testclient import TestClient
    from studio_api import app as A
    return TestClient(A.app)


def test_fresh_install_is_safe(monkeypatch):
    c = _client(monkeypatch)
    s = c.get("/api/setup/status").json()
    assert s["completed"] is False
    assert not any(p["enabled"] for p in s["platforms"].values())
    assert s["scheduler"]["metrics_refresh_hours"] == 0 and s["scheduler"]["library_audit_hours"] == 0
    assert s["safety"]["require_approval"] is True
    assert s["experimental"] == {"chatgpt_images": False, "google_images": False, "gemini_images": False,
                                 "youtube_studio": False}


def test_sample_workspace_is_copied_and_read(monkeypatch):
    c = _client(monkeypatch)
    dest = _TMP / "sample"
    r = c.post("/api/setup/workspace", json={"path": str(dest), "sample": True, "owner_name": "Alex Writer"})
    assert r.status_code == 200, r.text
    assert r.json()["projects"] >= 2 and (dest / "local-first-writing").is_dir()
    assert c.get("/api/setup/status").json()["owner_name"] == "Alex Writer"


def test_choosing_models_fills_the_slots(monkeypatch):
    c = _client(monkeypatch)
    r = c.post("/api/setup/models", json={"everyday": {"provider": "ollama", "model": "qwen3:8b"}})
    assert r.status_code == 200, r.text
    slots = yaml.safe_load((_TMP / "home" / "models.yaml").read_text())["slots"]
    assert slots["everyday"] == slots["strong"] == {"provider": "ollama", "model": "qwen3:8b"}
    p = c.get("/api/models/privacy").json()
    assert p["jobs"]["short_post"] == {"model": "ollama:qwen3:8b", "where": "local"}


def test_browser_mode_needs_the_warning_accepted(monkeypatch):
    c = _client(monkeypatch)
    r = c.post("/api/setup/platforms", json={"linkedin": {"enabled": True, "method": "browser"}})
    assert r.status_code == 400 and "warning" in r.text
    r = c.post("/api/setup/platforms", json={"linkedin": {"enabled": True, "method": "browser", "accept_risk": True}})
    assert r.status_code == 200, r.text
    saved = yaml.safe_load((_TMP / "config.yaml").read_text())
    assert saved["platforms"]["linkedin"]["method"] == "browser" and saved["safety"]["browser_consent"]["linkedin"]


def test_a_platform_cannot_use_a_method_it_does_not_have(monkeypatch):
    c = _client(monkeypatch)
    r = c.post("/api/setup/platforms", json={"x": {"enabled": True, "method": "api"}})
    assert r.status_code == 400


def test_quiet_hours_are_checked_and_finish_marks_setup_done(monkeypatch):
    c = _client(monkeypatch)
    assert c.post("/api/setup/safety", json={"quiet_start": "25:00", "quiet_end": "07:00"}).status_code == 400
    assert c.post("/api/setup/safety", json={"quiet_start": "22:00", "quiet_end": "07:00", "metrics_hours": 12}).status_code == 200
    assert c.post("/api/setup/finish").json() == {"completed": True}
    assert c.get("/api/setup/status").json()["completed"] is True


def test_quiet_hours_wrap_past_midnight():
    import datetime as dt
    from agent import runner
    cfg = {"safety": {"quiet_hours": {"start": "22:00", "end": "07:00"}}}
    at = lambda h: dt.datetime(2026, 12, 11, h, 30).astimezone()  # noqa: E731
    assert runner.in_quiet_hours(cfg, at(23)) and runner.in_quiet_hours(cfg, at(3))
    assert not runner.in_quiet_hours(cfg, at(12))
    assert not runner.in_quiet_hours({"safety": {}}, at(23))


def test_a_model_server_on_another_computer_is_saved_and_counts_as_local(monkeypatch):
    c = _client(monkeypatch)
    r = c.post("/api/setup/server", json={"provider": "ollama", "base_url": "http://gpu-box.lan:11434/"})
    assert r.status_code == 200 and r.json()["base_url"] == "http://gpu-box.lan:11434"
    r = c.post("/api/setup/server", json={"provider": "vllm", "base_url": "http://100.101.102.103:8000"})
    assert r.json()["base_url"] == "http://100.101.102.103:8000/v1"
    saved = yaml.safe_load((_TMP / "config.yaml").read_text())["llm"]["providers"]
    assert saved["ollama"]["base_url"] == "http://gpu-box.lan:11434"
    from agent import runtime as R
    assert R.where("vllm", R.settings()) == "local"  # a Tailscale address is your own network
    assert c.post("/api/setup/server", json={"provider": "ollama", "base_url": "ftp://x"}).status_code == 400
    assert c.post("/api/setup/server", json={"provider": "ollama", "base_url": "http://u:p@h:1"}).status_code == 400
    assert c.post("/api/setup/server", json={"provider": "openai", "base_url": "http://h:1"}).status_code == 400
