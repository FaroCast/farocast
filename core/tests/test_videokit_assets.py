"""The video producer's tools (core/videokit): the asset finder and the credits."""
import json
import pathlib
import shutil

import pytest
from PIL import Image

from videokit import assets as A
from videokit import jobs as J


def _cfg(tmp_path, **vk):
    return {"workspace": {"root": str(tmp_path / "ws")}, "videokit": {"jobs_dir": str(tmp_path / "jobs"), "brand": {}, **vk}}


def _photo(path: pathlib.Path, size=(1600, 900), colour=(40, 90, 120), exif=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, colour)
    if exif:
        ex = Image.Exif()
        ex[0x010F] = "SomeCamera"  # Make
        im.save(path, exif=ex)
    else:
        im.save(path)
    return path


can_render = J.chromium({}) is not None and shutil.which("ffmpeg") is not None
needs_browser = pytest.mark.skipif(not can_render, reason="no headless Chromium or ffmpeg here")



def test_licence_codes_and_what_is_accepted():
    assert A.licence_code("CC BY-SA 4.0") == "by-sa"
    assert A.licence_code("CC BY 2.0") == "by"
    assert A.licence_code("CC0") == "cc0"
    assert A.licence_code("Public domain") == "pdm"
    assert A.licence_code("CC BY-NC-SA 2.0") == "by-nc-sa"
    assert A.licence_code("Pexels License") == "pexels"
    cfg = {"videokit": {}}
    assert A.licence_ok(cfg, "CC BY-SA 3.0") and A.licence_ok(cfg, "Pixabay Content License")
    assert not A.licence_ok(cfg, "CC BY-NC 2.0") and not A.licence_ok(cfg, "CC BY-ND 4.0") and not A.licence_ok(cfg, None)


def test_own_photos_only_the_listed_files(tmp_path):
    folder = tmp_path / "ws" / "photos"
    _photo(folder / "me-alone.jpg")
    _photo(folder / "with-family.jpg")
    _photo(folder / "empty-harbour.jpg")
    cfg = _cfg(tmp_path, own_photos=[{"folder": "photos", "alone": {"me-alone.jpg": "portrait studio"}, "nobody": {"empty-harbour.jpg": "harbour"}}])
    names = {pathlib.Path(x["file_path"]).name for x in A.from_own(cfg, "anything", ("photo",), 5)}
    assert names == {"me-alone.jpg", "empty-harbour.jpg"}


def test_take_saves_the_source_first_strips_camera_data_and_credits(tmp_path):
    cfg = _cfg(tmp_path)
    d = J.job(cfg, "Lesson 0.2")
    src = _photo(tmp_path / "in" / "p.jpg", (3000, 1500), exif=True)
    e = A.take(cfg, d, {"source": "own", "id": "own-p", "kind": "photo", "title": "p", "file_path": str(src), "licence": "own", "author": "me"})
    assert (d / "sources" / "own-p.json").is_file() and (d / "sources" / "own-p.jpg").is_file()
    work = d / e["file"]
    with Image.open(work) as im:
        assert max(im.size) == 2560 and not im.getexif()
    assert e["licence"] == "own" and e["sha256"] == J.sha256(d / "sources" / "own-p.jpg")
    assert "own-p" in (d / "credits.md").read_text()


def test_a_credit_needs_licence_and_origin(tmp_path):
    d = J.job(_cfg(tmp_path), "x")
    with pytest.raises(J.VideoKitError):
        J.add_credit(d, {"file": "assets/a.jpg", "kind": "photo", "page_url": "https://example.org"})
    with pytest.raises(J.VideoKitError):
        J.add_credit(d, {"file": "assets/a.jpg", "kind": "photo", "licence": "CC BY 4.0"})


def test_find_takes_the_best_fits_and_leaves_out_bad_licences(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, sources=["openverse"])
    d = J.job(cfg, "wind")
    pic = _photo(tmp_path / "web" / "w.jpg", (2000, 1200))
    found = [
        {"source": "openverse", "id": "nc", "kind": "photo", "title": "wind turbine at sea", "licence": "CC BY-NC 2.0", "width": 2000, "height": 1200, "file_path": str(pic)},
        {"source": "openverse", "id": "good", "kind": "photo", "title": "wind turbine field", "licence": "CC BY 2.0", "width": 2000, "height": 1200,
         "file_path": str(pic), "page_url": "https://example.org/p"},
        {"source": "openverse", "id": "off", "kind": "photo", "title": "a cat", "licence": "CC0", "width": 2000, "height": 1200, "file_path": str(pic)},
        {"source": "openverse", "id": "small", "kind": "photo", "title": "wind turbine", "licence": "CC0", "width": 640, "height": 400, "file_path": str(pic)},
    ]
    monkeypatch.setitem(A.FINDERS, "openverse", lambda *a: found)
    out = A.find(cfg, d, "wind turbine", ("photo",), n=3)
    assert [e["source_url"] for e in out["taken"]] == [str(pic)]
    assert out["left_out"] == {"licence by-nc": 1, "off the topic": 1, "too small": 1}
    steps = J.read_json(d / "job.json")["steps"]
    assert steps["assets"]["ok"] and steps["assets"]["query"] == "wind turbine"


def test_credits_md_lists_the_description_lines(tmp_path):
    d = J.job(_cfg(tmp_path), "x")
    J.add_credit(d, {"file": "assets/a.jpg", "kind": "photo", "title": "Turbines", "author": "R. S.", "licence": "CC BY 2.0", "page_url": "https://e.org/a"})
    J.add_credit(d, {"file": "assets/me.jpg", "kind": "photo", "licence": "own", "source": "own"})
    md = (d / "credits.md").read_text()
    assert '"Turbines", R. S., CC BY 2.0, https://e.org/a' in md and md.count("\n- ") == 1
    assert json.loads((d / "credits.json").read_text())[0]["id"] == "P01"
