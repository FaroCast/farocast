"""Model presets and the "where does my text go" badge (Settings > Models). No model server, no network: a preset
only fills the routing, and the badge is read from the provider's address.

Run: python -m pytest core/tests/test_model_presets.py
"""
from __future__ import annotations

import pathlib
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from fastapi.testclient import TestClient  # noqa: E402

import cf_config  # noqa: E402
from studio_api import app as A  # noqa: E402
from studio_api import model_presets as P  # noqa: E402

client = TestClient(A.app)


def _cfg(**providers):
    return {"llm": {"providers": providers}, "choices": {"provider": {"openai": "OpenAI", "ollama": "Ollama"}}}


def test_badge_reads_the_address():
    c = _cfg(ollama={"base_url": "http://localhost:11434"}, vllm={"base_url": "http://192.168.1.20:8000/v1"},
             gpubox={"base_url": "http://gpubox:8000/v1"}, overlay={"base_url": "http://100.64.1.2:11434"},
             openai={"base_url": "https://api.openai.com/v1"}, anthropic={"base_url": ""},
             proxy={"base_url": "https://llm.example.com/v1", "location": "own_network"})
    assert P.where_data_goes("ollama", c) == {"kind": "this_machine", "label": "stays on this machine"}
    assert P.where_data_goes("vllm", c)["kind"] == "own_network"
    assert P.where_data_goes("gpubox", c)["label"] == "stays on your own network (gpubox)"
    assert P.where_data_goes("overlay", c)["kind"] == "own_network"
    assert P.where_data_goes("openai", c) == {"kind": "hosted", "label": "sent to OpenAI"}
    assert P.where_data_goes("anthropic", c)["kind"] == "hosted"  # no address: the vendor's own API
    assert P.where_data_goes("proxy", c)["kind"] == "own_network"  # your own word wins


def test_preset_fills_slots_and_keeps_jobs_and_opt_outs():
    routing = {"slots": {"everyday": None, "strong": None, "embeddings": {"provider": "ollama", "model": "e"}},
               "jobs": {"a": {"slot": "everyday"}, "b": {"provider": "vllm", "model": "m", "no_backup": True}},
               "backup": {"provider": "ollama", "model": "x"}}
    preset = {"slots": {"everyday": {"provider": "groq", "model": "g"}}, "jobs": {"b": {"provider": "openai", "model": "o"}}}
    r = P.apply_preset(preset, routing)
    assert r["slots"]["everyday"] == {"provider": "groq", "model": "g"}
    assert r["slots"]["strong"] == {"provider": "groq", "model": "g"}  # strong copies everyday when not given
    assert r["slots"]["embeddings"] == {"provider": "ollama", "model": "e"}  # untouched
    assert r["jobs"]["a"] == {"slot": "everyday"}
    assert r["jobs"]["b"] == {"provider": "openai", "model": "o", "no_backup": True}
    assert "backup" not in r  # the preset names none, so yours stays
    assert P.apply_preset({**preset, "backup": None}, routing)["backup"] is None


def test_presets_ship_in_defaults_and_the_api_lists_them():
    raw = yaml.safe_load((ROOT / "config" / "defaults.yaml").read_text())
    assert {"local_small", "local_large", "api_budget", "api_best"} <= set(raw["model_presets"])
    r = client.get("/api/models/presets")
    assert r.status_code == 200, r.text
    body = r.json()
    ids = [p["id"] for p in body["presets"]]
    assert ids[:4] == ["local_small", "local_large", "api_budget", "api_best"]
    small = body["presets"][0]
    assert small["routing"]["slots"]["everyday"]["provider"] == "ollama"
    assert all(w["kind"] == "this_machine" for w in small["where"] if w["provider"] == "ollama")
    best = next(p for p in body["presets"] if p["id"] == "api_best")
    assert any(w["provider"] == "anthropic" and w["label"] == "sent to Anthropic" for w in best["where"])
    assert "ollama" in body["where"]


def test_save_keeps_a_copy_and_removes_a_cleared_backup(monkeypatch):
    home = pathlib.Path(tempfile.mkdtemp(prefix="farocast-presets-test-"))
    monkeypatch.setattr(cf_config, "cf_home", lambda: home)
    first = client.put("/api/models", json={"models": {"backup": {"provider": "ollama", "model": "x"}}})
    assert first.status_code == 200, first.text
    assert yaml.safe_load((home / "models.yaml").read_text())["backup"] == {"provider": "ollama", "model": "x"}
    r = client.put("/api/models", json={"models": {"slots": {"everyday": {"provider": "groq", "model": "g"}}, "backup": None}})
    assert r.status_code == 200, r.text
    saved = yaml.safe_load((home / "models.yaml").read_text())
    assert "backup" not in saved and saved["slots"]["everyday"] == {"provider": "groq", "model": "g"}
    assert list(home.glob("models.yaml.bak-*"))
    bad = client.put("/api/models", json={"models": {"backup": {"provider": "ollama"}}})
    assert bad.status_code == 400
