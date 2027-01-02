"""The machine report (farocast doctor --json) and the issue draft (farocast report): no network, no values of keys,
nothing sent."""
import json
import subprocess

import pytest

import cf_config
import machine

SECRET = "-".join(["sk", "test", "abcdefghijklmnop1234"])  # built here, so secret scanners see no key


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(cf_config, "cf_home", lambda: tmp_path)
    (tmp_path / "secrets.env").write_text(f"GROQ_API_KEY={SECRET}\nEMPTY_KEY=\n")
    (tmp_path / "api-token").write_text("farocast-api-token-value-xyz\n")
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "api.log").write_text(f"INFO start\nERROR call failed Authorization: Bearer {SECRET} for me@example.com\n")
    (logs / "activity.jsonl").write_text('{"level": "info", "msg": "fine"}\n{"level": "error", "msg": "youtube 401"}\n')
    monkeypatch.setattr(machine.cf_config, "load", lambda expand=True: {
        "workspace": {"root": "/somewhere"}, "platforms": {"bluesky": {"enabled": True, "method": "api"}},
        "chief": {"enabled": True}, "llm": {"providers": {"ollama": {"base_url": "http://localhost:11434"}}}})

    def no_network(*a, **k):
        raise AssertionError("the report called the network")
    monkeypatch.setattr(machine, "_get", no_network)
    return tmp_path


def test_report_without_probe_calls_nothing(home):
    rep = machine.report(probe=False)
    for k in ("os", "cpu", "memory_gb", "disk_gb", "gpu", "tools", "install", "settings", "keys_set", "suggest", "problems"):
        assert k in rep
    assert rep["model_servers"] == [] and rep["api_running"] is None
    assert rep["settings"]["platforms_on"] == ["bluesky (api)"] and rep["settings"]["parts_on"] == ["chief"]
    json.dumps(rep)  # one JSON object for agents


def test_keys_by_name_only(home):
    rep = machine.report(probe=False)
    assert "GROQ_API_KEY" in rep["keys_set"] and "EMPTY_KEY" not in rep["keys_set"]
    assert SECRET not in json.dumps(rep)


def test_servers_answer_or_not(home, monkeypatch):
    def fake(url, timeout=2):
        if "11434" in url:
            return {"models": [{"name": "qwen3:8b"}, {"name": "nomic-embed-text"}]}
        raise OSError("connection refused")
    monkeypatch.setattr(machine, "_get", fake)
    servers = {s["server"]: s for s in machine.model_servers(machine.cf_config.load())}
    assert servers["ollama"]["answers"] and servers["ollama"]["models"] == ["nomic-embed-text", "qwen3:8b"]
    assert servers["vllm"]["answers"] is False


@pytest.mark.parametrize("gpu,ram,every,strong", [
    ([{"name": "big", "vram_gb": 24}], 64, "8B", "32B"),
    ([{"name": "small", "vram_gb": 8}], 16, "8B", "8B"),
    ([], 32, "8B", "8B"),  # on the CPU, no larger than 8B
    ([], 8, "3B", None),
    ([{"name": "Apple", "vram_gb": None, "unified": True}], 32, "8B", "14B"),
])
def test_suggest_fits_the_machine(gpu, ram, every, strong):
    s = machine.suggest({"memory_gb": {"total": ram}, "gpu": gpu, "model_servers": [], "keys_set": [], "probed": False})
    assert s["everyday"]["size"] == every and s["strong"]["size"] == strong


def test_suggest_picks_an_installed_model_that_fits():
    rep = {"memory_gb": {"total": 64}, "gpu": [{"name": "g", "vram_gb": 24}], "keys_set": ["GROQ_API_KEY"], "probed": True,
           "model_servers": [{"answers": True, "models": ["qwen3:8b", "qwen3:30b-a3b", "llama3.3:70b", "nomic-embed-text"]}]}
    s = machine.suggest(rep)
    assert s["everyday"]["installed"] == "qwen3:8b" and s["strong"]["installed"] == "qwen3:30b-a3b"
    assert s["hosted_keys"] == ["GROQ_API_KEY"] and not any("No model server" in n for n in s["notes"])


def test_redact(home):
    gem, tok, bearer = "abc" + "123456789", "zzzz" + "9999yyyy", "abcdefgh" + "12345678"
    text = (f"key {SECRET} and GEMINI_API_KEY={gem} and token: '{tok}' and Bearer {bearer} "
            f"and writer@example.org at http://100.64.1.2:11434 and box.tail1234.ts.net and {machine.pathlib.Path.home()}/x "
            "and 127.0.0.1:8765 and farocast-api-token-value-xyz and tokens: 4000")
    out = machine.redact(text)
    for gone in (SECRET, gem, tok, bearer, "writer@example.org", "100.64.1.2", "tail1234",
                 "farocast-api-token-value-xyz", str(machine.pathlib.Path.home()) + "/"):
        assert gone not in out, gone
    assert "127.0.0.1:8765" in out and "tokens: 4000" in out and "~/x" in out


def test_draft_is_written_redacted_and_never_sent(home, monkeypatch):
    calls = []
    real = subprocess.run

    def watch(cmd, *a, **k):
        calls.append(cmd)
        return real(cmd, *a, **k)
    monkeypatch.setattr(machine.subprocess, "run", watch)
    path = machine.draft(title="Queue fails", what="It failed.", agent="test-agent", fix="Check the token first.",
                         out=str(home / "draft.md"), probe=False)
    body = path.read_text()
    assert "Nothing was sent" in body and "# Queue fails" in body and "A coding agent (test-agent)" in body
    assert "Check the token first." in body and "youtube 401" in body and '"level": "info"' not in body
    assert SECRET not in body and "me@example.com" not in body
    assert oct(path.stat().st_mode)[-3:] == "600"
    assert not any(c and (c[0] == "curl" or (c[0] == "gh" and c[1:2] != ["--version"])) for c in calls)


def test_cli_json(home, capsys):
    assert machine.main(["--json", "--no-probe"]) == 0
    assert json.loads(capsys.readouterr().out)["farocast"]["data_folder"] == str(home)


def test_a_server_without_models_is_named():
    rep = {"memory_gb": {"total": 16}, "gpu": [], "keys_set": [], "probed": True,
           "model_servers": [{"server": "ollama", "answers": True, "models": []}, {"server": "vllm", "answers": False, "models": []}]}
    assert any(n.startswith("ollama answers but serves no model") for n in machine.suggest(rep)["notes"])
