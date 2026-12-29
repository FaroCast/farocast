"""The video producer's tools (core/videokit): covers and post images."""
import importlib.util
import pathlib
import shutil

import pytest
from PIL import Image

from videokit import design as D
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


can_render = importlib.util.find_spec("playwright") is not None and J.chromium({}) is not None and shutil.which("ffmpeg") is not None
needs_browser = pytest.mark.skipif(not can_render, reason="no headless Chromium or ffmpeg here")



def test_a_design_refuses_a_picture_without_credit(tmp_path):
    cfg = _cfg(tmp_path)
    d = J.job(cfg, "x")
    stray = _photo(tmp_path / "elsewhere" / "s.jpg")
    with pytest.raises(J.VideoKitError, match="licence is recorded"):
        D.picture(cfg, d, str(stray))
    assert D.picture(cfg, d, "") == (None, None)


def test_contrast_ratio():
    assert round(D.ratio((255, 255, 255), (0, 0, 0)), 1) == 21.0
    assert D.ratio((255, 255, 255), (255, 255, 255)) == 1.0


@needs_browser
def test_render_a_thumbnail_with_its_checks(tmp_path):
    cfg = _cfg(tmp_path)
    d = J.job(cfg, "covers")
    rep = D.render(cfg, d, "thumbnail", {"title": "Is your download really Ubuntu?", "line": "One command proves it"})
    with Image.open(d / rep["file"]) as im:
        assert im.size == (1280, 720)
    assert rep["problems"] == [] and rep["look"] == "to do" and all(c["ok"] for c in rep["contrast"])
    assert (d / rep["html"]).is_file()


@needs_browser
def test_a_title_too_long_for_its_box_is_reported(tmp_path):
    cfg = _cfg(tmp_path)
    d = J.job(cfg, "covers")
    rep = D.render(cfg, d, "thumbnail", {"title": " ".join(["Extraordinarily"] * 30)})
    assert any("does not fit" in p for p in rep["problems"])
