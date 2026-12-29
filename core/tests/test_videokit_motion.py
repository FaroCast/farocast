"""The video producer's tools (core/videokit): motion graphics and the play check."""
import importlib.util
import pathlib
import shutil
import subprocess

import pytest
from PIL import Image

from videokit import jobs as J
from videokit import motion as M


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



def test_motion_specs_are_checked():
    with pytest.raises(J.VideoKitError, match="no slide without its source"):
        M.check_spec("source", {"kind": "figure", "value": 3, "text": "x"})
    with pytest.raises(J.VideoKitError, match="12 words"):
        M.check_spec("jargon", {"term": "Hash", "meaning": " ".join(["word"] * 13)})
    with pytest.raises(J.VideoKitError, match="English"):
        M.check_spec("title", {"title": "x", "urdu": "ہم"})
    M.check_spec("source", {"kind": "figure", "value": 3, "text": "x", "source": "s", "url": "https://e.org", "read": "1 January 2027"})


@needs_browser
def test_a_title_card_plays_everywhere(tmp_path):
    cfg = _cfg(tmp_path, fps=10)
    d = J.job(cfg, "motion")
    rep = M.make(cfg, d, "title", {"title": "Download Ubuntu and check it", "seconds": 1.5})
    assert rep["problems"] == [] and abs(rep["seconds"] - 1.5) < 0.25
    assert J.playable(d / rep["file"]) == []


@needs_browser
def test_the_play_check_finds_a_444_film(tmp_path):
    f = tmp_path / "bad.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:d=1", "-c:v", "libx264", "-pix_fmt", "yuv444p", str(f)], check=True)
    bad = J.playable(f)
    assert any("yuv444p" in x for x in bad) and any("AAC" in x for x in bad)
