import json
import shutil
import subprocess

import pytest

from videokit import footage as F

WS = [("I", 0.5, 0.6), ("was", 0.6, 0.8), ("born.", 0.8, 1.2), ("Sorry.", 3.0, 3.4), ("I", 3.6, 3.7), ("was", 3.7, 3.9),
      ("born", 3.9, 4.2), ("born", 4.2, 4.5), ("in", 9.0, 9.1), ("Karachi.", 9.1, 9.6)]


def test_retakes_restarts_and_long_pauses_are_found():
    kinds = {(c["kind"], c["at"]) for c in F.candidates(WS)}
    assert ("sorry", 3) in kinds and ("repeat", 6) in kinds and ("pause", 8) in kinds


def test_cuts_never_fall_inside_a_kept_word_and_dead_air_shrinks():
    cuts = [{"from": 0, "to": 3}, {"from": 7, "to": 7}]
    parts = F.spans(WS, cuts, end=12.0, pause=0.6)
    kept = [w for i, w in enumerate(WS) if i not in (0, 1, 2, 3, 7)]
    for _, s, e in kept:  # every kept word lies wholly inside one part
        assert any(a <= s and e <= b for a, b in parts), (s, e, parts)
    for _, s, e in [WS[i] for i in (0, 1, 2, 3)]:  # the cut words are gone
        assert not any(a < (s + e) / 2 < b for a, b in parts)
    assert sum(b - a for a, b in parts) < 3.5  # the 4.5 s pause before "in" is shortened


def test_read_back_shows_how_the_sentence_reads():
    row = F.paper_edit(WS, [{"from": 0, "to": 3, "why": "retake"}])[0]
    assert row["cut"] == "I was born. Sorry." and row["reads"].startswith(" | I was born")


def test_parts_sit_on_frames():
    assert F.on_frames([(0.01, 1.01), (2.0, 2.01)]) == [(0.0, 1.0)]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_render_keeps_picture_and_sound_together(tmp_path):
    film = tmp_path / "in.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=4", "-f", "lavfi",
                    "-i", "sine=f=440:duration=4", "-shortest", "-pix_fmt", "yuv420p", str(film)], check=True)
    out = F.render(film, [(0.0, 1.0), (2.0, 3.0)], tmp_path / "out.mp4", height=240, preset="ultrafast")
    d = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(out)],
                                  check=True, capture_output=True).stdout)
    lengths = {s["codec_type"]: float(s["duration"]) for s in d["streams"]}
    assert abs(lengths["video"] - 2.0) < 0.07 and abs(lengths["audio"] - 2.0) < 0.07


def test_render_loses_no_frame_over_many_parts(tmp_path):
    film = tmp_path / "in.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=30:duration=20", "-f", "lavfi",
                    "-i", "sine=f=440:duration=20", "-shortest", "-pix_fmt", "yuv420p", str(film)], check=True)
    parts = [(round(i * 0.37 * 30) / 30, round((i * 0.37 + 0.2) * 30) / 30) for i in range(50)]
    for lag in ((), [[0, 0.1], [20, 0.4]]):  # with a lagging camera the picture moves, the frame count must not
        out = F.render(film, parts, tmp_path / "out.mp4", height=120, preset="ultrafast", lag=lag)
        n = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries",
                                       "stream=nb_read_frames", "-of", "json", str(out)], check=True, capture_output=True).stdout)
        assert int(n["streams"][0]["nb_read_frames"]) == round(sum(b - a for a, b in parts) * 30)


def test_tighten_drops_dead_air_and_breaths_but_keeps_speech():
    level = [2.0] * 600  # 6 s of room tone
    for x in range(100, 150):
        level[x] = 300.0  # speech 1.0-1.5 s
    for x in range(250, 262):
        level[x] = 60.0   # a breath at 2.5 s
    for x in range(400, 470):
        level[x] = 250.0  # speech 4.0-4.7 s
    parts = F.tighten([(0.5, 5.5)], level)
    assert parts[0] == (0.75, 1.8) and parts[1][0] == 3.75
    assert parts[-1][1] == 5.5  # the room after the last word is kept


def test_a_held_pause_grows_only_into_silence():
    level = [2.0] * 600
    for x in range(100, 150):
        level[x] = 300.0
    for x in range(400, 470):
        level[x] = 250.0
    ws = [("Djibouti.", 1.0, 1.5), ("Life", 4.0, 4.7)]
    parts = F.tighten([(0.5, 5.5)], level)
    held = F.hold(parts, ws, [{"after": 0, "hold": 1.2}], level)
    assert abs((held[0][1] - 1.5) + 0.25 - 1.2) < 0.02  # 1.2 s from the end of the word to the next part
    level[200] = 400.0  # a sound at 2.0 s: the pause cannot grow past it
    assert F.hold(parts, ws, [{"after": 0, "hold": 1.2}], level)[0][1] <= 2.0


def test_a_quiet_kept_word_is_not_taken_for_a_breath():
    level = [2.0] * 600
    for x in range(100, 150):
        level[x] = 300.0
    for x in range(200, 215):
        level[x] = 60.0  # "time." said softly at 2.0 s
    parts = F.tighten([(0.5, 5.5)], level, kept=[(1.0, 1.5), (1.95, 2.15)])
    assert len(parts) == 1  # nothing else counts once the kept words are known
    assert any(a <= 2.05 <= b for a, b in parts)


def test_a_word_stretched_at_its_end_keeps_its_sound_and_a_retake_scrap_does_not():
    level = [2.0] * 600
    for x in range(100, 140):
        level[x] = 300.0  # "I" really said at 1.0-1.4 s, though the transcript gives it 1.0-3.5
    for x in range(380, 395):
        level[x] = 300.0  # the tail of a removed word at 3.8 s
    for x in range(450, 500):
        level[x] = 300.0  # the next kept word, 4.5-5.0 s
    parts = F.tighten([(0.8, 5.3)], level, kept=[(1.0, 3.5), (4.5, 5.0)], removed=[(3.6, 3.95)])
    assert any(a <= 1.2 <= b for a, b in parts) and not any(a <= 3.85 <= b for a, b in parts)


def test_drop_takes_a_raw_range_out_of_the_parts():
    assert F.drop([(0.0, 5.0), (6.0, 8.0)], [{"from": 2.0, "to": 3.0}, {"from": 7.0, "to": 9.0}]) == [(0.0, 2.0), (3.0, 5.0), (6.0, 7.0)]


def test_shift_moves_only_the_picture_by_whole_frames_and_stops_at_the_end():
    parts = [(1.0, 2.0), (5.0, 6.5), (9.0, 9.9)]
    got = F.shift(parts, [[0, 0.1], [10, 0.3]], fps=30, end=10.0)
    for (a, b), (c, d) in zip(parts, got):
        assert abs((d - c) - (b - a)) < 1e-9  # same length, so picture and sound keep their frame count
        assert abs(round((c - a) * 30) - (c - a) * 30) < 1e-6  # whole frames
    assert abs((got[0][0] - 1.0) - 0.1333) < 0.02 and got[1][0] - 5.0 > got[0][0] - 1.0  # later moment, longer lag
    assert got[2][1] <= 10.0  # capped at the film's end
    assert F.shift(parts, []) == parts


def test_a_sentence_end_keeps_more_room_than_a_word_in_mid_phrase():
    assert F.room_after("me.", F.PAUSES, 0.6) > F.room_after("me,", F.PAUSES, 0.6) > F.room_after("me", F.PAUSES, 0.6)
    assert F.room_after('said."', F.PAUSES, 0.6) == F.PAUSES["stop"] and F.room_after("me.", None, 0.6) == 0.6
    level = [0.0] * 1000  # 10 s at 10 ms: two words, a two-second silence after each
    for a, b in ((100, 150), (350, 400), (600, 650)):
        level[a:b] = [500.0] * (b - a)
    kept = [(1.0, 1.5), (3.5, 4.0), (6.0, 6.5)]
    stop = F.tighten([(0.0, 9.0)], level, kept=kept, rooms=[(1.5, 0.85), (4.0, 0.45)])
    heard = [(stop[0][1] - 1.5) + (3.5 - stop[1][0]), (stop[1][1] - 4.0) + (6.0 - stop[2][0])]  # silence kept either side of each cut
    assert abs(heard[0] - 0.85) < 0.02 and abs(heard[1] - 0.55) < 0.02  # after the full stop; after a plain word lead + tail
