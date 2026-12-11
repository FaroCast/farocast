"""Model routing: jobs point at slots (everyday, strong, vision, embeddings) that the setup wizard fills.

Checks that nothing is chosen on a fresh install (a clear error, no hidden default), that one choice fills every job,
that a server that cannot be reached is skipped, and that the privacy check tells local from hosted.
Run: python -m pytest core/tests
"""
from __future__ import annotations

import pathlib
import sys
from types import SimpleNamespace

import pytest
import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "core"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "shared"))

from agent import runtime as R  # noqa: E402


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FAROCAST_HOME", str(tmp_path))
    return tmp_path


def _fill(home, everyday, strong=None):
    raw = yaml.safe_load(R.routing_path().read_text())
    raw["slots"]["everyday"] = everyday
    raw["slots"]["strong"] = strong or everyday
    (home / "models.yaml").write_text(yaml.safe_dump(raw))


def test_a_fresh_install_has_no_model_and_says_where_to_choose_one(home):
    cfg = R.settings()
    assert all(v is None for v in R._routing(cfg)["jobs"].values())
    with pytest.raises(R.ModelNotSetUp, match="Settings > Models"):
        R.model_chain("short_post", cfg)


def test_one_choice_fills_every_text_job(home):
    _fill(home, {"provider": "ollama", "model": "qwen3:8b"})
    cfg = R.settings()
    jobs = R._routing(cfg)["jobs"]
    for job, spec in jobs.items():
        if job == "browser_vision":
            assert spec is None  # vision is its own slot
        else:
            assert spec["model"] == "qwen3:8b", job
    # strong and everyday are the same model here, so the chain asks it once
    assert len(R.model_chain("longform_draft", cfg)) == 1


def test_an_unreachable_server_is_skipped(home, monkeypatch):
    _fill(home, {"provider": "ollama", "model": "small"}, {"provider": "lmstudio", "model": "big"})
    cfg = R.settings()
    calls = []

    class Fake:
        def __init__(self, name):
            self.name, self.options = name, {}

        def chat(self, messages, **kw):
            calls.append(self.name)
            return SimpleNamespace(text='{"ok": true}')

    monkeypatch.setattr(R, "_build", lambda spec, cfg: (Fake(f'{spec["provider"]}:{spec["model"]}'),
                                                        f'{spec["provider"]}:{spec["model"]}', spec["provider"]))
    monkeypatch.setattr(R, "reachable", lambda base, cfg=None: base == "ollama")
    out = R.chat_json("weekly_analysis", "s", "u", cfg)  # strong (lmstudio) is off, falls back to everyday
    assert out["ok"] is True and out["_model"] == "ollama:small"
    assert calls == ["ollama:small"]


def test_when_nothing_answers_the_error_says_why(home, monkeypatch):
    _fill(home, {"provider": "ollama", "model": "small"})
    cfg = R.settings()
    monkeypatch.setattr(R, "reachable", lambda base, cfg=None: False)
    with pytest.raises(RuntimeError, match="not reachable"):
        R.chat_text("reply", [{"role": "user", "content": "hi"}], cfg)


@pytest.mark.parametrize("provider,expected", [("ollama", "local"), ("lmstudio", "local"), ("llamacpp", "local"),
                                               ("openai", "remote"), ("anthropic", "remote")])
def test_privacy_check_tells_local_from_hosted(home, provider, expected):
    assert R.where(provider, R.settings()) == expected
