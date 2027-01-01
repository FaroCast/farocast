"""The video producer's tools (core/videokit): finding a lesson, the screenplay, subtitles, the cut and the work queue."""
import importlib.util
import pathlib
import shutil

import pytest
from PIL import Image

from videokit import brief as B
from videokit import edit as E
from videokit import jobs as J

LESSON = """video: 0-02-download-and-check
label: "Learn Linux   |   0.2 Download Ubuntu and check it"
start: title
slides:
  title: {kind: title, part: "PART 0   LESSON 2", title: "Download Ubuntu and check it", line: "Which file to take"}
  print: {kind: key, text: "A hash is the fingerprint of a file", mark: "the fingerprint"}
  end: {kind: key, text: "First check", small: "Next lesson: a boot drive with Ventoy"}
scenes:
- scene: Which file
  beats:
  - say: "Before we can install Linux, we need the right file."
  - say: "We use a fingerprint. We call this number a hash."
    do: [{slide: print}]
  - say: "First check, then write it to the stick."
"""


def _cfg(tmp_path, **vk):
    return {"workspace": {"root": str(tmp_path / "ws")}, "videokit": {"jobs_dir": str(tmp_path / "jobs"), "brand": {}, "fps": 10,
                                                                     "find_globs": ["lessons/*.yaml"], "music": {"library": ""}, **vk}}


def _lesson(tmp_path) -> pathlib.Path:
    p = tmp_path / "ws" / "lessons" / "0-02-download-and-check.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(LESSON, encoding="utf-8")
    return p


def test_find_a_lesson_by_number_and_by_words(tmp_path):
    cfg = _cfg(tmp_path)
    _lesson(tmp_path)
    got = B.find(cfg, "make the cover and B-roll for lesson 0.2")
    assert got["title"] == "Download Ubuntu and check it" and got["rows"] == 3 and got["job"] == "0-02-download-and-check"
    assert "fingerprint" in got["queries"]
    assert B.find(cfg, "download ubuntu")["file"].endswith("0-02-download-and-check.yaml")
    with pytest.raises(J.VideoKitError):
        B.find(cfg, "knitting patterns")


def test_screenplay_rows_are_whole_sentences_at_the_speaking_pace(tmp_path):
    cfg = _cfg(tmp_path)
    d = J.job(cfg, "x")
    plan = E.screenplay(cfg, d, str(_lesson(tmp_path)))
    assert [r["say"][-1] for r in plan["rows"]] == [".", ".", "."]
    assert plan["closing"] == "Next lesson: a boot drive with Ventoy"
    assert all(r["seconds"] >= 2.0 for r in plan["rows"])
    first = plan["rows"][0]["seconds"]
    assert E.timing(cfg, plan, None, first + 1.0) == first and len(plan["rows"]) == 1   # only whole rows up to the length asked for


def test_subtitles_keep_two_lines_of_42_and_find_urdu_without_english():
    rows = [{"n": 1, "start": 0.0, "seconds": 9.0, "say": "A wind turbine sends thousands of readings every minute, and most of them are never read by a person."},
            {"n": 2, "start": 9.0, "seconds": 3.0, "say": "ہم پیچھے سے مغل ہیں"}]
    text, problems = E.srt(rows)
    lines = [x for x in text.splitlines() if x and "-->" not in x and not x.isdigit()]
    assert all(len(x) <= 42 for x in lines)
    assert any("Urdu without its English" in p for p in problems)
    rows[1]["english"] = "We are Mughals from way back"
    assert not E.srt(rows)[1]
    spoken = E.srt([{"n": 1, "start": 0.0, "seconds": 4.0, "say": "Take the version with the letters L T S."}])[0]
    assert "letters LTS." in spoken   # spelled out for the voice, written as typed for the reader


def test_place_picks_matching_pictures_and_never_the_same_twice_in_a_row(tmp_path):
    cfg = _cfg(tmp_path)
    d = J.job(cfg, "x")
    for name, title in (("a.jpg", "wind turbine at sea"), ("b.jpg", "computer terminal screen"), ("c.jpg", "harbour at night")):
        Image.new("RGB", (1920, 1080), (30, 60, 90)).save(d / "assets" / name)
        J.add_credit(d, {"kind": "photo", "file": f"assets/{name}", "title": title, "licence": "CC0", "source": "test"})
    plan = {"rows": [{"n": 1, "say": "The terminal shows the screen.", "seconds": 3},
                     {"n": 2, "say": "The terminal again.", "seconds": 3},
                     {"n": 3, "say": "A turbine at sea.", "seconds": 3}]}
    E.place(cfg, d, plan)
    got = [r["visual"]["file"] for r in plan["rows"]]
    assert got == ["assets/b.jpg", "assets/c.jpg", "assets/a.jpg"]   # the filler row leaves the turbine for the row that names it


can_render = importlib.util.find_spec("playwright") is not None and J.chromium({}) is not None and shutil.which("ffmpeg") is not None


@pytest.mark.skipif(not can_render, reason="no headless Chromium or ffmpeg here")
def test_a_short_cut_plays_with_subtitles_and_a_closing_slide(tmp_path):
    cfg = _cfg(tmp_path)
    d = J.job(cfg, "x")
    Image.new("RGB", (1920, 1080), (30, 60, 90)).save(d / "assets" / "a.jpg")
    J.add_credit(d, {"kind": "photo", "file": "assets/a.jpg", "title": "file fingerprint", "licence": "CC0", "source": "test", "label": "Test / someone, CC0"})
    rep = E.build(cfg, d, str(_lesson(tmp_path)), seconds=5)
    assert rep["problems"] == [], rep["problems"]
    film = d / rep["film"]
    assert J.playable(film) == [] and (d / rep["subtitles"]).read_text().startswith("1\n")
    assert rep["seconds"] > 3.5 + 1.0   # the rows, a second of room and the closing slide
    assert (d / "edit" / "screenplay.md").is_file() and (d / rep["frames"]).is_file()


def test_the_work_queue_lists_half_done_jobs(tmp_path):
    from workqueue import core
    from workqueue.detectors import producer
    cfg = _cfg(tmp_path)
    d = J.job(cfg, "lesson-0-2")
    J.note_step(d, "assets", ok=True)
    J.note_step(d, "design", made={"thumbnail": {"problems": [], "look": "to do"}}, ok=True)
    items = {i.kind: i for i in producer.producer_jobs(core.Ctx(cfg, None, None, home=tmp_path))}
    assert set(items) == {"producer.no_cut", "producer.look"} and items["producer.no_cut"].tool == "video.build"
    J.note_step(d, "design", made={"thumbnail": {"problems": ["text does not fit"], "look": "to do"}}, ok=False)
    items = {i.kind for i in producer.producer_jobs(core.Ctx(cfg, None, None, home=tmp_path))}
    assert items == {"producer.problems"}


def test_covers_from_the_chief_keep_the_videos_own_line_and_picture(tmp_path, monkeypatch):
    import pathlib as P

    from chief.tools import Ctx
    from videokit import chief_tools as CT
    cfg = _cfg(tmp_path)
    d = J.job(cfg, "0-02-download-and-check")
    J.note_step(d, "about", title="Download Ubuntu and check it", line="Which file to take", kicker="Learn Linux", cover_image="P03")
    seen = {}
    monkeypatch.setattr(CT, "_cli", lambda c, args, what, heavy=True, timeout=3600: seen.setdefault("args", args) and {"ok": True, "made": [], "failed": {}})
    CT.video_covers(Ctx(sf=None, cfg=cfg, root=None, folder=P.Path(tmp_path)), CT.CoversArgs(job=d.name, title="Download Ubuntu and check it"))
    a = seen["args"]
    assert a[a.index("--line") + 1] == "Which file to take" and a[a.index("--image") + 1] == "P03"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_a_part_already_rendered_is_not_rendered_again(tmp_path):
    cfg = _cfg(tmp_path)
    d = J.job(cfg, "x")
    out = tmp_path / "001.mp4"
    row = {"n": 1, "say": "A row.", "seconds": 1.0}
    assert E.render_part(cfg, d, row, 0, 1.0, out, "") and out.is_file()
    assert not E.render_part(cfg, d, row, 0, 1.0, out, "")                 # after a stop: the finished part stays
    assert E.render_part(cfg, d, {**row, "say": "Another row."}, 0, 1.0, out, "")
    assert not list(tmp_path.glob("*.part.mp4"))
