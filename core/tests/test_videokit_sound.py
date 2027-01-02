import json
import pathlib
import shutil
import subprocess

import numpy as np
import pytest

from videokit import finish as S
from videokit import jobs as J
from videokit import voice as V

ff = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
RATE = 48000


def _wav(path: pathlib.Path, x: np.ndarray, rate: int = RATE) -> pathlib.Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-", "-c:a", "pcm_s16le", str(path)],
                   input=x.astype(np.float32).tobytes(), check=True)
    return path


def _speechy(seconds: float, seed: int = 1) -> np.ndarray:
    """A voice-like test sound: a rising and falling tone with a syllable rhythm over a quiet noise floor."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * RATE)) / RATE
    env = 0.5 + 0.5 * np.sin(2 * np.pi * 3 * t) ** 2
    return (0.3 * env * np.sin(2 * np.pi * (180 + 40 * np.sin(2 * np.pi * 0.5 * t)) * t) + 0.0005 * rng.standard_normal(len(t))).astype(np.float32)


@ff
def test_the_sound_check_finds_each_fault_with_its_time_and_a_clip(tmp_path):
    x = _speechy(6.0)
    x[int(1.0 * RATE):int(1.004 * RATE)] = 0.0                       # a dropout to digital silence inside the sound
    x[int(2.5 * RATE)] = 0.95                                         # a click
    x[int(4.0 * RATE):int(4.05 * RATE)] = np.clip(x[int(4.0 * RATE):int(4.05 * RATE)] * 8, -1, 1)   # clipped
    rep = S.sound_check(_wav(tmp_path / "a.wav", x), tmp_path / "out", cuts=[3.0])
    at = lambda k: [p["at"] for p in rep["problems"] if p["kind"] == k]  # noqa: E731
    assert at("dropout") == [1.0] and 2.5 in at("click") and any(abs(t - 4.0) < 0.06 for t in at("clipping"))
    assert [p for p in rep["problems"] if p["kind"] == "loudness"][0]["fix"].startswith("clean")
    assert all(pathlib.Path(p["clip"]).is_file() for p in rep["problems"] if p["kind"] in ("dropout", "click", "clipping"))
    assert all(p["fix"] for p in rep["problems"])
    clean = S.sound_check(_wav(tmp_path / "b.wav", _speechy(6.0)))
    assert not [p for p in clean["problems"] if p["kind"] in ("dropout", "click", "clipping", "level jump", "hum")]


@ff
def test_hum_noise_and_a_level_jump_at_a_cut(tmp_path):
    t = np.arange(8 * RATE) / RATE
    room = (0.003 * np.sin(2 * np.pi * 50 * t)).astype(np.float32) + 0.0003 * np.random.default_rng(2).standard_normal(len(t)).astype(np.float32)
    x = room.copy()
    x[5 * RATE:] += _speechy(3.0)
    x[int(6.5 * RATE):] *= 4                                           # the level jumps after the cut at 6.5 s
    rep = S.sound_check(_wav(tmp_path / "h.wav", np.clip(x, -1, 1)), cuts=[6.5])
    kinds = [p["kind"] for p in rep["problems"]]
    assert "hum" in kinds and "level jump" in kinds


@ff
def test_repair_mends_short_holes_keeps_the_original_and_names_the_lost_ones(tmp_path):
    x = _speechy(3.0)
    x[int(1.0 * RATE):int(1.003 * RATE)] = 0.0
    x[int(2.0 * RATE):int(2.08 * RATE)] = 0.0                          # 80 ms: lost, for a correction clip
    src = _wav(tmp_path / "in.wav", x)
    before = J.sha256(src)
    with pytest.raises(ValueError):
        S.repair(src, src)
    rep = S.repair(src, tmp_path / "fixed.wav", ("dropouts",))
    assert J.sha256(src) == before and rep["lost_sound_at"] == [2.0]
    after = S.sound_check(tmp_path / "fixed.wav")
    assert [round(p["at"], 1) for p in after["problems"] if p["kind"] == "dropout"] == [2.0]


@ff
def test_music_must_sit_under_the_voice_and_the_mood_comes_from_the_words(tmp_path):
    v = _speechy(20.0)
    loud = _wav(tmp_path / "m1.wav", 0.2 * np.sin(2 * np.pi * 440 * np.arange(20 * RATE) / RATE))
    soft = _wav(tmp_path / "m2.wav", 0.002 * np.sin(2 * np.pi * 440 * np.arange(20 * RATE) / RATE))
    voice = _wav(tmp_path / "v.wav", v)
    bad = S.music_under_speech(voice, loud)
    assert not bad["ok"] and any("without a pause" in p["what"] for p in bad["problems"])
    assert not [p for p in S.music_under_speech(voice, soft)["problems"] if "under the voice" in p["what"]]
    cfg = {"videokit": {"music": {"mood_words": {"tribute": ["died", "memory"], "fun": ["joke"]}, "default_mood": "explain"}}}
    assert S.mood_of("He died in May; in his memory we planted a tree.", cfg) == "tribute"
    assert S.mood_of("A plain walk through the settings.", cfg) == "explain"


def _reg(tmp_path):
    return {"videokit": {"voice": {"registry": str(tmp_path / "reg.json"), "speaker": "Sam", "retrain_minutes": 1,
                                   "train_command": "train --id {id} --lang {language} {manifests}"}}}


def test_the_registry_keeps_languages_apart_and_promotes_only_a_better_version(tmp_path):
    cfg = _reg(tmp_path)
    base = {"speaker": "Sam", "base": "a base model", "where": "/models/v1", "data": [{"manifest": "m1.jsonl", "sha256": "aa"}]}
    with pytest.raises(J.VideoKitError):
        V.add(cfg, {**base, "id": "x", "language": "french"})
    V.add(cfg, {**base, "id": "v1", "language": "en"})
    V.add(cfg, {**base, "id": "u1", "language": "es"})
    with pytest.raises(J.VideoKitError):
        V.promote(cfg, "v1")                                            # no scores yet
    V.score(cfg, "v1", similarity=0.80, wer=4.0, script="test-a")
    V.promote(cfg, "v1")
    V.add(cfg, {**base, "id": "v2", "language": "en", "where": "/models/v2"})
    V.score(cfg, "v2", similarity=0.79, wer=3.0, script="test-a")       # fewer errors but less like the speaker
    with pytest.raises(J.VideoKitError):
        V.promote(cfg, "v2")
    V.score(cfg, "v2", similarity=0.81, wer=3.0)
    assert V.promote(cfg, "v2")["retired"] == "v1"
    assert V.current(cfg, "Sam", "en")["id"] == "v2" and V.current(cfg, "Sam", "es") is None
    assert "--id v3" in V.train_command(cfg, "v3", "en", ["a.jsonl"])


@ff
def test_manifest_gather_and_retrain_due(tmp_path):
    cfg = _reg(tmp_path)
    rec = _wav(tmp_path / "rec.wav", _speechy(30.0))
    words = {"segments": [
        {"speaker": "Sam", "words": [{"w": "one", "s": 1.0, "e": 1.5, "p": 0.95}, {"w": "two", "s": 4.0, "e": 5.0, "p": 0.9}]},
        {"speaker": "Host", "words": [{"w": "hello", "s": 6.0, "e": 7.0, "p": 0.99}, {"w": "there", "s": 9.0, "e": 10.0, "p": 0.99}]},
        {"speaker": "Sam", "words": [{"w": "mumble", "s": 11.0, "e": 12.0, "p": 0.3}, {"w": "words", "s": 14.0, "e": 15.0, "p": 0.4}]},
        {"speaker": "Sam", "words": [{"w": "under", "s": 20.0, "e": 21.0, "p": 0.99}, {"w": "music", "s": 23.0, "e": 24.0, "p": 0.99}]}]}
    (tmp_path / "w.json").write_text(json.dumps(words))
    got = V.gather(rec, tmp_path / "w.json", tmp_path / "set", "en", "Sam", bad=[(19.0, 25.0)])
    assert got["clips"] == 1 and json.loads((tmp_path / "set" / "train.jsonl").read_text())["text"] == "one two"
    m = V.manifest(tmp_path / "set", tmp_path / "set.jsonl", "en", "test")
    assert m["files"] == 1 and len(m["sha256"]) == 64
    V.add(cfg, {"id": "v1", "speaker": "Sam", "language": "en", "base": "b", "where": "w", "data": [{"manifest": "m", "sha256": "x"}], "status": "current"})
    due = V.retrain_due(cfg, "Sam", "en", [tmp_path / "set.jsonl"])
    assert due["current"] == "v1" and due["new_minutes"] < 1 and not due["due"]


@ff
def test_a_correction_clip_says_only_the_words_said_is_fitted_and_logged(tmp_path):
    say = tmp_path / "say.sh"
    say.write_text("#!/bin/sh\nffmpeg -v error -y -f lavfi -i 'sine=f=200:d=1.0' -ar 48000 \"$2\"\n")
    say.chmod(0o755)
    cfg = _reg(tmp_path)
    cfg["videokit"]["voice"].update(say_command=f"{say} {{text}} {{out}}", similarity_command="echo 0.82",
                                    patch_note="A few words were said again with a model of the speaker's voice.")
    cfg["videokit"]["check"] = {"whisper": False}
    V.add(cfg, {"id": "v1", "speaker": "Sam", "language": "en", "base": "b", "where": "/m", "data": [{"manifest": "m", "sha256": "x"}]})
    V.score(cfg, "v1", similarity=0.8, wer=3.0)
    V.promote(cfg, "v1")
    film = _wav(tmp_path / "film.wav", _speechy(5.0))
    (tmp_path / "said.json").write_text(json.dumps({"segments": [{"words": [{"w": "the", "s": 2.0, "e": 2.2}, {"w": "ship", "s": 2.25, "e": 3.0}]}]}))
    with pytest.raises(J.VideoKitError, match="only the words"):
        V.patch(film, 2.0, 3.0, "the boat", tmp_path / "p.wav", cfg, "torn", tmp_path / "said.json")
    with pytest.raises(J.VideoKitError, match="reason"):
        V.patch(film, 2.0, 3.0, "the ship", tmp_path / "p.wav", cfg, "", tmp_path / "said.json")
    d = tmp_path / "job"
    (d / "edit").mkdir(parents=True)
    e = V.patch(film, 2.0, 3.0, "The ship", tmp_path / "p.wav", cfg, "clipped past repair", tmp_path / "said.json", log=d / "edit" / "patches.json")
    assert e["model"] == "v1" and e["similarity"] == 0.82 and abs(V._secs(tmp_path / "p.wav") - 1.0) < 0.05
    assert abs(V._lufs(tmp_path / "p.wav") - V._lufs(film, 1.0, 3.0)) < 1.5
    assert V.patch_note(d / "edit" / "patches.json", cfg)["synthetic"]
    rep = J.description_inputs(d, [], "")
    assert rep["synthetic"] and any("voice note" in p for p in rep["problems"])
    assert J.description_inputs(d, [], "A few words were said again.")["ok"]


@ff
def test_the_noise_floor_counts_on_a_raw_recording_only(tmp_path):
    x = _speechy(4.0) + 0.01 * np.random.default_rng(3).standard_normal(4 * RATE).astype(np.float32)
    f = _wav(tmp_path / "n.wav", x)
    assert "noise" in [p["kind"] for p in S.sound_check(f, raw=True)["problems"]]
    assert "noise" not in [p["kind"] for p in S.sound_check(f)["problems"]]


def test_the_plan_music_comes_from_the_cleared_list_only(tmp_path):
    lib = tmp_path / "library.json"
    lib.write_text(json.dumps({"folder": str(tmp_path), "tracks": {"calm-1": {"file": "a.mp3", "moods": ["explain"]},
                                                                   "bouncy": {"file": "b.mp3", "moods": ["fun"], "comic": True}}}))
    cfg = {"videokit": {"music": {"library": str(lib), "themes": {"standard": {"id": "calm-1"}}}}}
    ok = {"music": [{"theme": "standard", "from": 0}, {"id": "calm-1", "from": 100, "mood": "explain"}, {"id": "bouncy", "from": 900, "mood": "fun"}]}
    assert S.music_plan(ok, cfg)["ok"]
    bad = {"music": [{"id": "found-online", "from": 0}, {"id": "bouncy", "from": 50, "mood": "explain"},
                     {"id": "calm-1", "from": 90}, {"id": "calm-1", "from": 300}, {"theme": "sad", "from": 600}]}
    p = S.music_plan(bad, cfg)["problems"]
    assert len(p) == 4 and any("cleared list" in x for x in p) and any("real joke" in x for x in p) and any("twice in a row" in x for x in p)


@ff
def test_the_chief_checks_sound_and_plans_and_repairs_into_its_own_folder(tmp_path, monkeypatch):
    from chief.tools import Ctx
    from videokit import chief_tools as CT
    monkeypatch.setenv("CF_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    x = _speechy(4.0)
    x[int(2.0 * RATE):int(2.004 * RATE)] = 0.0
    _wav(ws / "talk.wav", x)
    (ws / "plan.json").write_text(json.dumps({"frames": 300, "inserts": [{"from": 0, "to": 30.5, "kind": "photo"}]}))
    c = Ctx(sf=None, cfg={}, root=ws, folder=tmp_path / "home" / "run" / "01")
    s = CT.audio_check(c, CT.SoundArgs(path="talk.wav"))
    assert not s.ok and s.error_code == "sound_problems" and "dropout" in json.dumps(s.result["problems"]) and "fix:" in s.result["summary"]
    r = CT.audio_repair(c, CT.RepairArgs(path="talk.wav", fix=["dropouts"]))
    assert r.ok and r.result["files"][0].startswith(str(c.folder)) and (ws / "talk.wav").is_file()
    p = CT.video_plan_check(c, CT.PlanArgs(plan="plan.json"))
    assert not p.ok and "not a whole frame" in p.result["summary"]
    names = {t.name for t in CT.tools()}
    assert {"video.qa", "video.plan_check", "audio.check", "audio.repair", "music.pick"} <= names


def test_the_stage_skills_load_for_their_requests():
    from chief import planner as P
    P._skill_files.cache_clear()
    top = lambda r: [k["name"] for k in P.skills_for(r, {"chief": {}})]  # noqa: E731
    assert "video-qa" in top("QA the finished film: any flashes in the subtitles?")
    assert "music-and-voice" in top("The sound is distorted and clipped here; repair it or patch it")
    assert "asset-research" in top("Find archive photos and stock pictures for the proof list")
    assert "motion-design" in top("Make the title card, lower third and thumbnail")
    assert "video-planning" in top("Plan the episode: brief, chapters and opener")
    assert "screenplay" in top("Write the screenplay with its hook and narration")
    P._skill_files.cache_clear()
