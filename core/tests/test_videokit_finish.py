"""Audio editing and the branding check (videokit/finish.py) and their chief tools, on files made here with ffmpeg and
Pillow. Run: python -m pytest core/tests/test_videokit_finish.py"""
from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest

from chief import tools as _T  # noqa: F401  (the catalogue loads the video tools; importing it first avoids a cycle)
from videokit import chief_tools as V, finish as F

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


def _speech(d: pathlib.Path) -> pathlib.Path:
    """1 s of tone, 3 s of quiet, 1 s of tone, quietly: a stand-in for a recording with one long pause."""
    f = d / "talk.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=1", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                    "-f", "lavfi", "-i", "sine=f=660:d=1", "-filter_complex",
                    "[1]atrim=0:3[s];[0][s][2]concat=n=3:v=0:a=1,volume=0.3[a]", "-map", "[a]", "-ar", "44100", str(f)], check=True)
    return f


def test_measure_finds_the_pause_and_clean_shortens_it_and_hits_the_target(tmp_path):
    f = _speech(tmp_path)
    m = F.measure(f)
    assert m["long_pauses"] == 1 and 2.5 < m["pause_seconds"] < 3.5 and 4.8 < m["seconds"] < 5.2 and m["lufs"] < -25
    got = F.clean(f, tmp_path / "out", target=-14, max_pause=1.2)
    assert got["on_target"] and abs(got["after"]["lufs"] + 14) <= 1 and got["after"]["long_pauses"] == 0
    assert 3.0 < got["after"]["seconds"] < 3.5   # the three quiet seconds became 1.2 s, the tones are whole
    assert f.is_file() and pathlib.Path(got["file"]).parent == tmp_path / "out"   # the source is never overwritten
    with pytest.raises(ValueError):
        F.clean(f, tmp_path / "out", max_pause=0.1)


def test_a_video_keeps_its_length_and_only_its_loudness_changes(tmp_path):
    a = _speech(tmp_path)
    v = tmp_path / "film.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x240:d=5", "-i", str(a), "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(v)], check=True)
    got = F.clean(v, tmp_path / "out")
    assert got["video"] and got["file"].endswith("-clean.mp4") and abs(got["after"]["seconds"] - got["before"]["seconds"]) < 0.2


def _cfg(tmp_path):
    return {"videokit": {"brand": {"name": "Test", "ground": ["#13243A", "#17304A", "#0E1C2E"], "text": "#FFFFFF", "logo": str(tmp_path / "no-logo.png")}}}


def test_brand_kit_names_what_is_missing_and_brand_check_reads_size_and_colours(tmp_path):
    from PIL import Image
    cfg = _cfg(tmp_path)
    k = F.brand_kit(cfg)
    assert k["name"] == "Test" and any("no-logo.png" in m for m in k["missing"]) and not k["faint"]
    faint = F.brand_kit({"videokit": {"brand": {"text": "#20304A"}}})
    assert faint["faint"]
    good = tmp_path / "cover.png"
    Image.new("RGB", (1280, 720), (0x13, 0x24, 0x3A)).save(good)
    g = F.brand_check(cfg, good)
    assert g["ok"] and g["format"] == "thumbnail" and g["brand_share"] > 0.9
    off = tmp_path / "pink.png"
    Image.new("RGB", (1000, 720), (250, 20, 200)).save(off)
    o = F.brand_check(cfg, off, "thumbnail")
    assert not o["ok"] and any("not 1280x720" in p for p in o["problems"]) and any("brand's colours" in p for p in o["problems"])


def test_the_chief_tools_open_only_files_inside_the_workspace_or_data_folder(tmp_path, monkeypatch):
    from chief.tools import Ctx
    monkeypatch.setenv("FAROCAST_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    f = _speech(ws)
    c = Ctx(sf=None, cfg=_cfg(tmp_path), root=ws, folder=tmp_path / "home" / "run" / "01")
    m = V.audio_measure(c, V.AudioArgs(path="talk.wav"))
    assert m.ok and m.result["long_pauses"] == 1 and "LUFS" in m.result["summary"]
    cl = V.audio_clean(c, V.CleanArgs(path=str(f)))
    assert cl.ok and cl.result["files"][0].startswith(str(c.folder))
    outside = tmp_path / "elsewhere.wav"
    shutil.copy(f, outside)
    with pytest.raises(ValueError):
        V.media_file(c, str(outside))
    assert V.brand_kit(c, V._Args()).ok


def test_an_empty_picture_search_of_throttled_services_is_a_wait_not_a_new_search():
    assert V._empty_code({"openverse": "VideoKitError: api.openverse.org answered 429: Request was throttled."}) == "quota_hit"
    assert V._empty_code({}) == "nothing_found" and V._empty_code({"wikimedia": "no results"}) == "nothing_found"


def test_the_sample_brand_kit_passes_its_own_check():
    import yaml
    kit = pathlib.Path(__file__).resolve().parents[2] / "examples" / "brand-kit"
    cfg = yaml.safe_load((kit / "brand.yaml").read_text())
    cfg["videokit"]["brand"]["dir"] = str(kit)
    got = F.brand_kit(cfg)
    assert got["name"] == "Example Studio" and pathlib.Path(got["logo"]).is_file()
    assert not [m for m in got.get("missing") or [] if "file" in m] and not got.get("unset")
