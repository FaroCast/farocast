"""Images > Make a GIF (made on this computer) and the Gemini-in-Chrome image provider (experimental, off by default).
No network: the clip is made locally by ffmpeg's own test source, and the browser worker is a stand-in.

Run: python -m pytest core/tests/test_gifs.py
"""
from __future__ import annotations

import copy
import io
import pathlib
import shutil
import subprocess
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from studio_api import app as A  # noqa: E402
from studio_api import images as I  # noqa: E402

client = TestClient(A.app)


def png(color, w=400, h=240) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "PNG")
    return b.getvalue()


@pytest.fixture
def ws(monkeypatch, tmp_path):
    root = tmp_path / "ws"
    (root / "gif-topic" / "x" / "images").mkdir(parents=True)
    (root / "gif-topic" / "outline-gif-topic.md").write_text("# GIF topic\n")
    for i, col in enumerate([(200, 30, 30), (30, 200, 30), (30, 30, 200)], 1):
        (root / "gif-topic" / "x" / "images" / f"frame-{i}.png").write_bytes(png(col))
    real = A.cfg()

    def cfg():
        c = copy.deepcopy(real)
        c.setdefault("workspace", {})["root"] = str(root)
        c["images"]["unfiled_dir"] = str(tmp_path / "unfiled")
        c["images"]["cache_dir"] = str(tmp_path / "cache")
        return c
    monkeypatch.setattr(A, "cfg", cfg)
    A.files._PROJECTS["at"] = 0.0
    return root


def test_gif_from_images_is_saved_into_the_project_with_provenance(ws):
    r = client.post("/api/images/gif", json={
        "images": [{"where": "workspace", "path": f"gif-topic/x/images/frame-{i}.png"} for i in (1, 2, 3)],
        "fps": 5, "width": 300, "platform": "x", "dest": {"kind": "project", "project": "gif-topic", "platform": "x"}})
    assert r.status_code == 200, r.text
    out = ws / r.json()["path"]
    assert out.name == "gif-topic-01.gif"
    with Image.open(out) as im:
        assert im.format == "GIF" and im.n_frames == 3 and im.width == 300
    side = (out.parent / (out.name + ".json")).read_text()
    assert '"provider": "farocast-gif"' in side and "frame-2.png" in side


def test_gif_shrinks_until_it_fits_the_platform(ws, monkeypatch):
    c = A.cfg()
    c["images"]["gif"]["platforms"]["tiny"] = {"max_bytes": 1, "max_width": 400}
    monkeypatch.setattr(A, "cfg", lambda: c)
    r = client.post("/api/images/gif", json={"images": [{"path": "gif-topic/x/images/frame-1.png"}, {"path": "gif-topic/x/images/frame-2.png"}],
                                             "platform": "tiny", "dest": {"kind": "unfiled"}})
    assert r.status_code == 400 and "even at" in r.json()["detail"]


def test_gif_refuses_both_or_neither_and_paths_outside(ws):
    assert client.post("/api/images/gif", json={"dest": {"kind": "unfiled"}}).status_code == 400
    bad = client.post("/api/images/gif", json={"images": [{"path": "../../etc/passwd"}], "dest": {"kind": "unfiled"}})
    assert bad.status_code == 400


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_gif_from_a_clip_uses_a_palette_and_stays_within_the_frame_limit(ws):
    clip = ws / "gif-topic" / "x" / "videos"
    clip.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25", "-t", "3",
                    "-pix_fmt", "yuv420p", str(clip / "demo.mp4")], check=True, timeout=60)
    r = client.post("/api/images/gif", json={"clip": {"path": "gif-topic/x/videos/demo.mp4", "start": 0.5, "seconds": 1.5},
                                             "fps": 8, "width": 240, "platform": "linkedin",
                                             "dest": {"kind": "project", "project": "gif-topic", "platform": "x"}})
    assert r.status_code == 200, r.text
    with Image.open(ws / r.json()["path"]) as im:
        assert im.format == "GIF" and 10 <= im.n_frames <= 13 and im.width == 240
    long = client.post("/api/images/gif", json={"clip": {"path": "gif-topic/x/videos/demo.mp4", "seconds": 60}, "dest": {"kind": "unfiled"}})
    assert long.status_code == 400


def _wait(job):
    for _ in range(100):
        j = client.get(f"/api/images/jobs/{job}").json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.05)
    return j


def test_gemini_in_chrome_is_listed_as_experimental_and_off(monkeypatch, tmp_path):
    c = A.cfg()
    assert c["experimental"]["gemini_images"] is False
    c["images"]["cache_dir"] = str(tmp_path / "cache")
    monkeypatch.setattr(A, "cfg", lambda: c)
    p = next(x for x in client.get("/api/images/providers").json()["providers"] if x["id"] == "gemini_chrome")
    assert p["browser"] is True and p["experimental"] is True
    job = client.post("/api/images/generate", json={"prompt": "a harbour", "provider": "gemini_chrome", "size": "square"}).json()["job"]
    j = _wait(job)
    assert j["status"] == "failed" and "experimental.gemini_images" in (j["error"] or "")
    I._JOBS.clear()


def test_gemini_when_turned_on_runs_its_own_browser_task(monkeypatch, tmp_path):
    c = A.cfg()
    c["experimental"]["gemini_images"] = True
    c["images"]["cache_dir"] = str(tmp_path / "cache")
    monkeypatch.setattr(A, "cfg", lambda: c)
    seen = {}

    def fake_worker(task, args, cfg, timeout=600):
        seen.update(task=task, args=args)
        out = pathlib.Path(args["out_dir"]) / "gemini-1.png"
        out.write_bytes(png((10, 10, 10), 64, 64))
        return {"ok": True, "result": {"files": [{"path": str(out), "how": "fetched"}], "chat_url": "https://gemini.google.com/app/1"}}
    import agent.runtime as RT
    monkeypatch.setattr(RT, "worker", fake_worker)
    job = client.post("/api/images/generate", json={"prompt": "a harbour", "provider": "gemini_chrome", "size": "square"}).json()["job"]
    j = _wait(job)
    assert j["status"] == "done", j
    assert seen["task"] == "gemini.image" and seen["args"]["prompt"].startswith("Generate an image with aspect ratio 1:1")
    assert j["model"] == "Gemini in my Chrome"
    I._JOBS.clear()
