"""Demo videos: the script format, the checks on a plan, the model's repair loop, approval and the timing arithmetic.

Nothing here starts Docker, a model or a voice. Run: python -m pytest core/tests/test_video.py
"""
from __future__ import annotations

import os
import pathlib
import tempfile
import time

import pytest

if "studio_api.app" not in __import__("sys").modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-video-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

from video import build as B  # noqa: E402
from video import spec, voice  # noqa: E402
from video.plan import to_plan  # noqa: E402


@pytest.fixture
def base(tmp_path):
    d = tmp_path / "todo"
    B.sample(d)
    return d


GOOD = {1: [{"beat": 1, "do": [{"action": "editor_open", "value": "todo.py"}], "then": []},
            {"beat": 2, "do": [{"action": "editor_select", "from": "def add(task):", "lines": 4}], "then": []}],
        2: [{"beat": 1, "do": [{"action": "terminal", "value": 'python3 todo.py add "Write the script"'}], "then": []},
            {"beat": 2, "do": [{"action": "terminal", "value": "python3 todo.py show", "wait_for": r"1\. "}], "then": []}]}


def scene_of(user: str) -> int:
    return int(user.split("# Scene ")[1].split(":")[0])


def test_the_narration_is_copied_and_never_sent_back_by_the_model(base):
    r = B.make_plan(base, lambda system, user: {"beats": GOOD[scene_of(user)], "_model": "test"})
    assert r == {"problems": [], "warnings": [], "model": "test"}
    said = " ".join(b["say"] for s in B.read_plan(base)["scenes"] for b in s["beats"])
    assert said == " ".join(x[2:] for x in (base / "script.md").read_text().splitlines() if x.startswith("> "))


def test_the_check_goes_back_to_the_model_with_the_fault(base):
    asked = []

    def ask(system, user):
        asked.append(user)
        k = scene_of(user)
        if k == 1 and len(asked) == 1:
            return {"beats": [{"beat": 1, "do": [{"action": "editor_open", "value": "app.py"}], "then": []}]}
        return {"beats": GOOD[k]}

    assert not B.make_plan(base, ask)["problems"]
    assert "app.py is not a file of the demo project" in asked[1]


@pytest.mark.parametrize("act, why", [
    ({"terminal": "cat .env"}, "secret"), ({"browser_open": "https://example.com"}, "not a page on this computer"),
    ({"editor_select": {"from": "def add(task):"}}, "no file is open"), ({"keys": "Enter"}, "not allowed"),
    ({"terminal": "pytest -q", "wait_for": "pytest"}, "already in the command"), ({"image": "none.png"}, "not in the video's folder"),
    ({"editor_open": "../script.md"}, "not a file of the demo project"), ({"dance": 1}, "unknown action")])
def test_wrong_actions_are_refused(base, act, why):
    B.make_plan(base, None)
    plan = B.read_plan(base)
    plan["scenes"][0]["beats"][0]["do"] = [act]
    fails, _ = spec.check(plan, (base / "script.md").read_text(), base)
    assert any(why in f for f in fails), fails


def test_a_running_command_must_be_stopped(base):
    B.make_plan(base, None)
    plan = B.read_plan(base)
    b = plan["scenes"][1]["beats"]
    b[0]["do"], b[1]["do"] = [{"terminal": "tail -f tasks.txt"}], [{"terminal": "ls"}]
    assert any("still running" in f for f in spec.check(plan, (base / "script.md").read_text(), base)[0])
    b[0]["then"] = [{"keys": "Control+c"}]
    assert not spec.check(plan, (base / "script.md").read_text(), base)[0]


def test_approval_ends_when_the_script_or_the_plan_changes(base):
    B.make_plan(base, lambda s, u: {"beats": GOOD[scene_of(u)]})
    with pytest.raises(B.BuildError, match="not approved"):
        B.build(base, {})
    B.approve(base)
    assert B.approved(base, B.read_plan(base))
    plan = B.read_plan(base)
    plan["scenes"][1]["beats"][0]["do"] = []
    B.write_plan(base, plan)
    assert not B.approved(base, B.read_plan(base))


def test_a_plan_with_problems_cannot_be_approved(base):
    B.make_plan(base, None)
    (base / "script.md").write_text((base / "script.md").read_text().replace("one short Python file", "a Python file"))
    with pytest.raises(B.BuildError, match="differs from the script"):
        B.approve(base)


def test_clips_and_scenes_keep_the_script_order():
    plan = spec.skeleton("# T\n\n## Clip: intro.mp4\n\n## One\n> Words here.\n\n## Two\n> More words.\n\n## Clip: end.mp4\n")
    assert plan["parts"] == ["intro.mp4", "DEMO1", "end.mp4"]
    assert [s["part"] for s in plan["scenes"]] == [1, 1]


def test_only_silent_waits_are_played_fast():
    segs = B.segments(0, 60, [(0, 10), (40, 45)], [(5, 40)])
    assert segs == [(0, 10.5, 1.0), (10.5, 39.5, 14.5), (39.5, 60, 1.0)]
    assert B.remap(40, segs) == pytest.approx(13.0)          # the voice moves with the picture


def test_a_model_answer_becomes_a_plan_action():
    assert to_plan({"action": "editor_select", "from": "a", "to": "b", "lines": 2}) == {"editor_select": {"from": "a", "lines": 2}}
    assert to_plan({"action": "terminal", "value": "ls", "wait_for": ""}) == {"terminal": "ls"}


def test_your_own_recordings_are_asked_for_by_name(base):
    B.make_plan(base, None)
    with pytest.raises(voice.VoiceError, match="voice/01.wav is missing"):
        voice.voice_plan(B.read_plan(base), base, base / ".build" / "voice", {"engine": "recorded"})


def test_words_the_voice_gets_wrong_can_be_respelled():
    assert voice.spoken("The `JSON` file", {"JSON": "Jason"}) == "The Jason file"


def test_acronyms_are_spelled_word_by_word_and_never_inside_a_word():
    assert voice.spoken("Connect with SSH, then run uname. Two SSDs.") == "Connect with S S H, then run you name. Two S S Ds."
    assert voice.spoken("SHIP the PIPE") == "SHIP the PIPE"                              # IP and PID stay inside longer words
    assert voice.spoken("Ls is the same.") == "L S is the same."
    assert voice.spoken("Use SSH", {"SSH": "secure shell"}) == "Use secure shell"        # your own list wins
    assert voice.spoken("Use SSH", shipped=False) == "Use SSH"
    assert voice.spoken("run kubectl get pods", {"kubectl get": "cube control get"}) == "run cube control get pods"


def test_the_check_warns_about_undecided_terms_and_a_before_letters():
    w = voice.pronounce_warnings("Plug in a USB stick and open FOOBAR.")
    assert any("'a USB'" in x for x in w) and any("'FOOBAR'" in x for x in w)
    assert voice.pronounce_warnings("Set the mode called A H C I, then use SSH.") == []
    assert voice.pronounce_warnings("Open FOOBAR.", {"FOOBAR": "foo bar"}) == []


def test_the_api_lists_plans_and_guards_the_folder(monkeypatch):
    from fastapi.testclient import TestClient
    from studio_api import app as A
    from studio_api import video as api
    root = A.workspace_root()
    (root / "topic").mkdir(parents=True, exist_ok=True)
    c = TestClient(A.app)
    assert c.get("/api/videos").status_code == 409                                    # off until video.enabled
    on = {**A.cfg(), "video": {**A.cfg()["video"], "enabled": True}}
    monkeypatch.setattr(A, "cfg", lambda: on)
    name = f"Demo {time.time_ns()}"
    made = c.post("/api/videos", json={"project": "topic", "name": name}).json()
    assert made["stage"] == "script"
    monkeypatch.setattr(api, "chat_json", lambda job, s, u, **k: {"beats": GOOD[scene_of(u)]})
    c.post("/api/videos/plan", json={"path": made["path"]})
    for _ in range(50):
        if not c.get("/api/videos").json()["now"]["path"]:
            break
        time.sleep(0.05)
    got = c.get("/api/videos/one", params={"path": made["path"]}).json()
    assert got["stage"] == "plan" and not got["problems"]
    assert c.post("/api/videos/build", json={"path": made["path"]}).status_code == 400      # not approved yet
    assert c.post("/api/videos/approve", json={"path": made["path"]}).json()["stage"] == "approved"
    assert c.get("/api/videos/one", params={"path": "../.."}).status_code == 404
    assert c.post("/api/videos", json={"project": "../..", "name": "x"}).status_code == 400


def test_letter_error_ignores_the_checkers_own_spelling():
    from video.voice import letter_error
    for said, heard in [("It is organised.", "It is organized."), ("Open notes.txt now.", "Open notes dot text now."),
                        ("Same kernel.", "Same colonel."), ("uname minus r", "uname-r"), ("sudo apt", "pseudo apt"),
                        ("Press Ctrl C.", "Press control C."), ("No. 5", "no, 5")]:
        assert letter_error(said, heard) == 0.0, (said, heard)


def test_letter_error_still_counts_a_real_slip():
    from video.voice import letter_error
    assert letter_error("It outlives the shell.", "It outlets the shell.") > 0.03
    assert letter_error("A trail of logs.", "A trade of logs.") > 0.03


def test_heard_list_takes_your_own_on_top():
    from video.voice import heard_list
    assert heard_list({"Nome": "GNOME desktop"})["nome"] == "GNOME desktop"
    assert heard_list(shipped=False) == {}


def test_second_round_command_readings_are_shipped():
    from video.voice import spoken
    assert spoken("Run chmod and dpkg, then ssh-keygen.") == "Run C H mod and D P K G, then S S H key gen."
    assert spoken("ARP") == "A R P"
