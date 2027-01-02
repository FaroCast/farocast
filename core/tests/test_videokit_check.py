import json
import pathlib
import shutil
import subprocess

import pytest

from videokit import check as C
from videokit import jobs as J

ff = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def _film(path: pathlib.Path, graph: str) -> pathlib.Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-filter_complex", graph, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "30", str(path)],
                   check=True)
    return path


def _colour(c: str, frames: int, label: str) -> str:
    return f"color=c={c}:s=160x90:r=30,trim=end_frame={frames},setpts=PTS-STARTPTS[{label}]"


@ff
def test_a_one_frame_flash_of_any_picture_fails_with_its_strip(tmp_path):
    film = _film(tmp_path / "f.mp4", ";".join([_colour("red", 60, "a"), _colour("white", 1, "b"), _colour("blue", 60, "c"),
                                               "[a][b][c]concat=n=3:v=1:a=0"]))
    rep = C.shots(film, tmp_path / "strips")
    assert not rep["ok"] and rep["frames"] == 121
    ev = rep["events"][0]
    assert (ev["from"], ev["frames"], ev["kind"]) == (60, 1, "flash")
    assert pathlib.Path(ev["strip"]).is_file()
    assert C.shots(film, designed=[[55, 70]])["ok"]          # an effect chosen on purpose passes


@ff
def test_a_dissolve_is_a_fade_not_a_flash(tmp_path):
    graph = ";".join([_colour("black", 60, "a"), _colour("white", 60, "b"), "[a][b]xfade=transition=fade:duration=0.2:offset=1.9"])
    rep = C.shots(_film(tmp_path / "f.mp4", graph))
    assert rep["ok"], rep["problems"]
    assert all(e["kind"] == "fade or wipe" for e in rep["events"])


@ff
def test_a_strip_starts_on_the_frame_asked_for(tmp_path):
    film = _film(tmp_path / "f.mp4", ";".join([_colour("red", 45, "a"), _colour("blue", 45, "b"), "[a][b]concat=n=2:v=1:a=0"]))
    frames = list(C._decode(film, 16, 9, 45, 1, 30.0, "rgb24"))
    r, g, b = frames[0].reshape(-1, 3).mean(0)
    assert b > 200 and r < 60                                 # frame 45 is the first blue one, not the last red one
    assert C.strip(film, 40, 10, tmp_path / "s.jpg").is_file()


SRT = """1
00:00:01,000 --> 00:00:03,000
I was born in a small town.

2
00:00:02,500 --> 00:00:04,000
By the sea.

3
00:00:06,000 --> 00:00:05,000
Then we moved.

5
00:00:07,000 --> 00:00:07,300
This line is far too long to be read in so short a time on screen.
"""


def test_subtitles_find_order_overlap_a_cue_ending_before_it_starts_and_fast_cues():
    p = C.subtitles(SRT)["problems"]
    assert any("cue 2: overlaps cue 1" in x for x in p)
    assert any("cue 3: ends before it starts" in x for x in p)
    assert any("cue 5: numbered out of order" in x for x in p)
    assert any("cue 5: a line of" in x for x in p) and any("cue 5:" in x and "characters a second" in x for x in p)
    assert any("cue 5: shown 0.30 s" in x for x in p)


def test_subtitles_against_the_word_times():
    words = [("I", 1.0, 1.1), ("was", 1.1, 1.3), ("born", 1.3, 1.6), ("in", 1.6, 1.7), ("a", 1.7, 1.8), ("small", 1.8, 2.1),
             ("town.", 2.1, 2.5), ("By", 9.0, 9.2), ("the", 9.2, 9.3), ("sea.", 9.3, 9.8)]
    text = "1\n00:00:01,000 --> 00:00:03,000\nI was born in a small town.\n\n2\n00:00:03,200 --> 00:00:04,500\nBy the sea.\n"
    p = C.subtitles(text, words)["problems"]
    assert p == ["cue 2: only 0% of its words are said while it is shown; timed at the wrong place?"]
    late = "1\n00:00:01,000 --> 00:00:01,900\nI was born in a small town.\n"
    assert any("before its last word is said" in x for x in C.subtitles(late, words)["problems"])


def test_screen_text_rules():
    cfg = {"videokit": {"check": {"ocr": {"allow_addresses": ["news.example.tv"], "banned": ["moonshot"], "speaker": ["Sam"]}}}}
    lines = ["www.news.example.tv", "Read more at example.com/page", "A moonshot plan", "As Sam remembers it", "Sam's photo",
             "Illustration of the chat, his own words", "notes.md", "A plain caption"]
    got = C.text_problems(lines, cfg)
    assert not any("news.example" in x for x in got)
    for want in ("example.com/page", "banned \"moonshot\"", "as sam remembers", "sam's", "his own words", "notes.md"):
        assert any(want.lower() in x.lower() for x in got), want
    assert not any("A plain caption" in x for x in got)
    assert not any("third person" in x for x in C.text_problems(["As Sam remembers it"], {}))   # no speaker named, no name rule


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="needs tesseract")
def test_tesseract_reads_an_address_on_a_frame(tmp_path):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (1280, 360), "white")
    ImageDraw.Draw(im).text((40, 120), "Visit www.example.com today", fill="black", font=ImageFont.load_default(size=64))
    im.save(tmp_path / "f.png")
    assert any("example.com" in x for x in C.text_problems(C.read_text(tmp_path / "f.png")))


def test_plan_flags_long_face_stretches_and_fails_short_returns_and_half_frames():
    p = {"fps": 30, "frames": 3000, "inserts": [{"from": 0, "to": 300, "kind": "photo"}, {"from": 330, "to": 600, "kind": "photo"},
                                                {"from": 1500, "to": 1600, "kind": "photo"}, {"from": 700, "to": 760, "kind": "lower third", "overlay": True}]}
    r = C.plan(p)
    assert not r["ok"] and any("comes back for 1.00 s" in x for x in r["problems"])
    assert any("0:00:20.00 to 0:00:50.00: 30 s of the speaker alone" in x for x in r["flags"])
    assert any("0:00:53.33 to 0:01:40.00" in x for x in r["flags"])         # the end counts too, and the overlay covers nothing
    p["inserts"][1]["from"] = 330.5
    assert any("not a whole frame" in x for x in C.plan(p)["problems"])


def test_plan_holds_the_film_excerpt_policy():
    clip = {"from": 0, "to": 90, "kind": "film", "source": "A Film (2006), Studio", "line": "the quoted line", "sound": False}
    assert C.plan({"inserts": [clip], "frames": 90})["ok"]
    for change, word in (({"sound": True}, "own sound"), ({"line": ""}, "as text"), ({"source": ""}, "source"),
                         ({"speed": 1.05}, "sped up"), ({"mirror": True}, "mirrored")):
        r = C.plan({"inserts": [{**clip, **change}], "frames": 90})
        assert not r["ok"] and any(word in x for x in r["problems"]), change
    assert C.plan({"inserts": [{**clip, "sound": True, "exception": "the host's own interview, cleared"}], "frames": 90})["ok"]


def test_whole_frame_helpers():
    assert J.to_frame(1.0333, 30) == 31 and J.to_frame(0.0166, 30) == 0
    assert J.seek(0) == [] and J.seek(45, 30) == ["-ss", "1.483333"]


def test_description_inputs(tmp_path):
    d = tmp_path / "job"
    (d / "edit").mkdir(parents=True)
    J.add_credit(d, {"kind": "photo", "file": "assets/a.jpg", "title": "Harbour", "author": "A. Person", "licence": "CC BY 4.0",
                     "page_url": "https://example.org/a"})
    J.add_credit(d, {"kind": "photo", "file": "assets/b.jpg", "title": "Drawn map", "licence": "ai", "source": "a local model", "ai": True,
                     "note": "made with an image model"})
    J.add_credit(d, {"kind": "photo", "file": "assets/c.jpg", "title": "No owner", "licence": "CC0", "source": "somewhere"})
    rep = J.description_inputs(d, [{"at": 0, "title": "Start"}, {"at": 5, "title": "Too soon"}], voice_note="The voice is synthetic.")
    assert rep["chapters"] == ["0:00 Start", "0:05 Too soon"]
    assert any("A. Person" in x for x in rep["credits"]) and rep["ai"] == ["AI-generated picture: Drawn map (made with an image model)"]
    assert any("at least three" in x for x in rep["problems"]) and any("10 s at least" in x for x in rep["problems"])
    assert any("c.jpg: no owner" in x for x in rep["problems"])
    md = (d / "edit" / "description-inputs.md").read_text()
    assert "## Voice" in md and json.loads((d / "edit" / "description-inputs.json").read_text())["voice"]


def test_old_runs_go_only_after_the_current_run_passed(tmp_path):
    for n in ("film-run13.mp4", "film-run13.srt", "film-run14.mp4", "film-run15.mp4", "film-run15.srt", "film-run16.mp4", "inputs.json"):
        (tmp_path / n).write_text(n)
    (tmp_path / "film-run12").mkdir()
    (tmp_path / "film-run12" / "x.txt").write_text("x")
    rep = tmp_path / "report.json"
    rep.write_text(json.dumps({"ok": False, "sha256": J.sha256(tmp_path / "film-run15.mp4")}))
    with pytest.raises(J.VideoKitError, match="not passed"):
        J.clear_runs(tmp_path, "film-run15.mp4", rep)
    rep.write_text(json.dumps({"ok": True, "sha256": J.sha256(tmp_path / "film-run14.mp4")}))
    with pytest.raises(J.VideoKitError, match="another file"):
        J.clear_runs(tmp_path, "film-run15.mp4", rep)
    rep.write_text(json.dumps({"ok": True, "sha256": J.sha256(tmp_path / "film-run15.mp4")}))
    dry = J.clear_runs(tmp_path, "film-run15.mp4", rep)
    assert sorted(pathlib.Path(x["path"]).name for x in dry["would_remove"]) == ["film-run12", "film-run13.mp4", "film-run13.srt", "film-run14.mp4"]
    assert (tmp_path / "film-run13.mp4").exists()
    J.clear_runs(tmp_path, "film-run15.mp4", rep, yes=True)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["film-run15.mp4", "film-run15.srt", "film-run16.mp4", "inputs.json", "report.json"]


def test_plan_show_clips_trims_end_boxes_and_the_change_log():
    base = {"frames": 900, "inserts": [{"id": "s1", "from": 0, "to": 300, "kind": "show", "source": "A Show, a channel"}]}
    p = C.plan(base)["problems"]
    assert any("host with the guest" in x for x in p) and any("logo" in x for x in p)
    base["inserts"][0].update(host=True, logo=True, trim=12)
    assert any("trim_why" in x for x in C.plan(base)["problems"])
    base["inserts"][0]["trim_why"] = "the piece opens on an empty ground"
    assert C.plan(base)["ok"]
    box = {"end_screen": {"from": 600, "boxes": [{"x": 100, "y": 100, "w": 400, "h": 225}]}}
    assert C.plan({**base, **box, "hosts": ["youtube"]})["ok"]                    # YouTube draws its own end screen
    assert any("box 1 is empty" in x for x in C.plan({**base, **box, "hosts": ["youtube", "vimeo"]})["problems"])
    bad = {**base, "changes": [{"id": "s1", "field": "time", "why": ""}, {"id": "s1", "field": "file", "old": "a.mp4", "why": "x", "step": "y"}]}
    p = C.plan(bad)["problems"]
    assert any("no step or no reason" in x for x in p) and any("kept for shorts" in x for x in p)


def test_retime_and_replace_write_back_to_the_plan_and_keep_the_old_piece(tmp_path):
    plan = tmp_path / "plan.json"
    (tmp_path / "card.mp4").write_text("old piece")
    plan.write_text(json.dumps({"frames": 900, "inserts": [{"id": "c1", "from": 30, "to": 120, "kind": "motion", "file": "card.mp4"}]}))
    with pytest.raises(J.VideoKitError):
        J.retime(plan, "c1", 30, 150, "", "turns")
    J.retime(plan, "c1", 30, 150, "the card needs room for its title", "turns")
    J.replace(plan, "c1", "card-v2.mp4", "the title was wrong")
    p = json.loads(plan.read_text())
    assert p["inserts"][0] == {"id": "c1", "from": 30, "to": 150, "kind": "motion", "file": "card-v2.mp4"}
    assert [c["field"] for c in p["changes"]] == ["time", "file"] and C.plan(p)["ok"]
    idx = json.loads((tmp_path / "shorts-pieces" / "index.json").read_text())
    assert idx[0]["was"] == "card.mp4" and (tmp_path / "shorts-pieces" / idx[0]["file"]).read_text() == "old piece"


@ff
def test_a_piece_must_start_on_its_first_frame_and_end_boxes_must_not_be_empty(tmp_path):
    _film(tmp_path / "piece.mp4", ";".join([_colour("red", 15, "a"), _colour("blue", 45, "b"), "[a][b]concat=n=2:v=1:a=0"]))
    late = _film(tmp_path / "late.mp4", ";".join([_colour("green", 30, "a"), _colour("blue", 60, "b"), "[a][b]concat=n=2:v=1:a=0"]))
    good = _film(tmp_path / "good.mp4", ";".join([_colour("green", 30, "a"), _colour("red", 15, "b"), _colour("blue", 45, "c"),
                                                 "[a][b][c]concat=n=3:v=1:a=0"]))
    p = {"inserts": [{"from": 30, "to": 90, "kind": "motion", "file": "piece.mp4"}]}
    assert C.first_frames(good, p, tmp_path, 30.0) == []
    assert "does not start on its frame 0" in C.first_frames(late, p, tmp_path, 30.0)[0]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=3", "-vf",
                    "drawbox=x=0:y=0:w=160:h=90:color=0x103945:t=fill", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(tmp_path / "end.mp4")], check=True)
    es = {"size": [320, 180], "end_screen": {"from": 0, "boxes": [{"x": 10, "y": 10, "w": 120, "h": 60}, {"x": 180, "y": 100, "w": 120, "h": 60}]}}
    assert C.end_boxes(tmp_path / "end.mp4", es, 30.0) == ["end-screen box 1 is empty on the film; fill it for hosts without end screens"]


@ff
def test_a_cut_in_running_sound_is_found_and_one_at_a_pause_passes(tmp_path):
    film = tmp_path / "talk.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=160x90:r=30:d=4", "-f", "lavfi", "-i",
                    "aevalsrc='if(between(t,1.9,2.0),0,0.5*sin(2*PI*220*t))':s=16000:d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(film)], check=True)
    off = {"videokit": {"check": {"whisper": False}}}
    assert C.cuts_heard(film, [58], 30.0, off)["ok"]                        # 1.93 s, inside the pause
    bad = C.cuts_heard(film, [62], 30.0, off)                               # 2.07 s, in the tone, 70 ms after the pause
    assert not bad["ok"] and "not at the quietest moment" in bad["problems"][0] and bad["whisper"] is False


def test_plan_visual_rules_sources_why_and_word_caps():
    on = {"videokit": {"check": {"visual_rules": True, "text_words": 12, "long_words": 30}}}
    ins = [{"id": "d1", "from": 0, "to": 90, "kind": "definition", "text": "Latency: the delay before a transfer begins", "why": "the latency was too high"},
           {"id": "q1", "from": 90, "to": 210, "kind": "quote", "text": "Give a man a fish", "why": "give a man a fish"}]
    r = C.plan({"frames": 900, "inserts": ins}, on)
    assert not r["ok"] and sum("names its source" in x for x in r["problems"]) == 2
    ins[0]["source"], ins[1]["source"] = "Cambridge Dictionary", "Proverb"
    assert C.plan({"frames": 900, "inserts": ins}, on)["ok"]
    box = {"id": "t1", "from": 300, "to": 390, "kind": "text", "text": " ".join(["word"] * 14)}
    r = C.plan({"frames": 900, "inserts": ins + [box]}, on)
    assert r["ok"]                                                                 # flags only: they ask for a better picture
    assert any("14 words on screen (at most 12)" in f for f in r["flags"])
    assert any("plain text box" in f for f in r["flags"]) and any("(why): t1" in f for f in r["flags"])
    long_def = {**ins[0], "text": " ".join(["w"] * 31)}
    assert any("at most 30" in f for f in C.plan({"frames": 900, "inserts": [long_def]}, on)["flags"])
    off = {"videokit": {"check": {"visual_rules": False}}}
    assert C.plan({"frames": 900, "inserts": [{**ins[0], "source": ""}, box]}, off)["ok"]
    assert not C.plan({"frames": 900, "inserts": [{**ins[0], "source": ""}, box]}, off)["flags"]
