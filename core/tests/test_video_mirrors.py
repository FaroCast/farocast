"""Video hosts are posted by hand with their upload page and note, and the video-mirror check flags a video that is
live on a source platform without a recorded copy on each required mirror. Nothing is required by default.

Run: python -m pytest core/tests/test_video_mirrors.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-video-mirrors-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "core"))

from studio_api import app as A  # noqa: E402
from studio_api.library import missing_mirrors, read_post  # noqa: E402


def _cfg(required):
    c = A.cfg()
    return {**c, "video_mirrors": {**c["video_mirrors"], "required": required}}


def _video(tmp: pathlib.Path, front: str, c) -> dict:
    topic = A.workspace_root(c) / tmp.name
    f = topic / "youtube" / "posts" / "2026-12-13-a-video.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"---\ntitle: A video\n{front}---\n\nWhat the video shows.\n")
    return read_post(f, topic, c)


def test_nothing_is_required_by_default(tmp_path):
    p = _video(tmp_path, "youtube_url: https://www.youtube.com/watch?v=abc\n", A.cfg())
    assert p["live"] and not [i for i in p["issues"] if "copy recorded" in i]


def test_a_video_missing_its_mirrors_has_an_issue_per_mirror(tmp_path):
    c = _cfg(["rumble", "vimeo"])
    p = _video(tmp_path, "youtube_url: https://www.youtube.com/watch?v=abc\nvimeo_url: https://vimeo.com/123\n", c)
    assert [i for i in p["issues"] if "copy recorded" in i] == ["live on youtube but no rumble copy recorded (rumble_url)"]


def test_only_source_platforms_are_checked_and_the_check_can_be_off():
    assert missing_mirrors("medium", {}, _cfg(["rumble"])) == []
    c = _cfg(["rumble"])
    c["video_mirrors"]["check"] = "off"
    assert missing_mirrors("youtube", {}, c) == []


def test_video_hosts_are_posted_by_hand_with_the_upload_page():
    c = A.cfg()
    for p in ("youtube", "rumble", "vimeo", "peertube", "internet_archive", "dailymotion", "odysee"):
        assert c["platforms"][p]["method"] == "manual"
    assert "option C" in c["platforms"]["rumble"]["manual_note"]
    assert A.destination("vimeo", c)["url"] == "https://vimeo.com/upload"
