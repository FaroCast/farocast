"""machine_profile: light: local model servers skipped (llm.this_machine false) and one heavy job at a time
(jobs.one_at_a_time). No model is called and no job is run.
Run: python -m pytest core/tests/test_light_profile.py
"""
from __future__ import annotations

import pathlib
import sys
import threading
import time

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[2] / p) for p in ("core", "shared")]

from agent import heavy, runtime  # noqa: E402


def test_on_this_machine_reads_the_address_or_the_location():
    cfg = {"llm": {"providers": {"vllm": {"location": "own_network"}, "ollama": {}}}}
    assert runtime.on_this_machine("ollama", "http://localhost:11434", cfg)
    assert runtime.on_this_machine("ollama", "http://127.0.0.1:11434", cfg)
    assert not runtime.on_this_machine("ollama", "http://gpu-box:11434", cfg)
    assert not runtime.on_this_machine("ollama", "http://100.77.0.1:11434", cfg)
    assert not runtime.on_this_machine("vllm", "http://localhost:8000/v1", cfg)  # a tunnel to another computer, said so
    assert not runtime.on_this_machine("groq", "", cfg)


def test_each_model_skips_this_computer_when_turned_off(monkeypatch):
    chain = [{"provider": "ollama", "model": "small"}, {"provider": "groq", "model": "big"}]
    monkeypatch.setattr(runtime, "model_chain", lambda job, cfg: chain)
    monkeypatch.setattr(runtime, "_build", lambda spec, cfg: (object(), f'{spec["provider"]}:{spec["model"]}',
                                                              "http://localhost:11434" if spec["provider"] == "ollama" else ""))
    monkeypatch.setattr(runtime, "reachable", lambda base, cfg: True)
    for flag, want in ((True, ["ollama:small", "groq:big"]), (False, ["groq:big"])):
        skipped: list = []
        got = [n for _, n in runtime._each_model("draft", {"llm": {"this_machine": flag}}, skipped)]
        assert got == want
        assert bool(skipped) is (not flag)
    assert "light profile" in skipped[0]


def test_gate_runs_heavy_jobs_one_after_another():
    cfg = {"jobs": {"one_at_a_time": True}}
    spans, lines = [], []

    def job(name):
        with heavy.gate(cfg, name, lines.append):
            t0 = time.monotonic()
            time.sleep(0.15)
            spans.append((t0, time.monotonic()))

    ts = [threading.Thread(target=job, args=(f"job {i}",)) for i in range(2)]
    for t in ts:
        t.start()
        time.sleep(0.02)
    for t in ts:
        t.join()
    (a0, a1), (b0, b1) = sorted(spans)
    assert b0 >= a1  # the second started after the first ended
    assert any("waiting for job 0" in line for line in lines)
    assert heavy.holder() is None


def test_gate_off_lets_jobs_overlap():
    cfg = {"jobs": {"one_at_a_time": False}}
    with heavy.gate(cfg, "a"):
        with heavy.gate(cfg, "b"):  # would deadlock if the gate were on
            assert heavy.holder() is None
