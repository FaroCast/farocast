"""A post in a nested platform folder (linkedin/newsletter/posts/) gets that folder's platform when it is listed or sent
for approval, not the name of the inner folder."""
from __future__ import annotations

import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "core"), str(REPO / "shared")]

from studio_api.writing import _platform_of  # noqa: E402

C = {"layout": {"platform_folders": {"twitter": "x", "linkedin/newsletter": "linkedin_newsletter"}}}


def test_nested_and_plain_platform_folders(tmp_path):
    topic = tmp_path / "a-topic"
    for rel in ("linkedin/newsletter/posts/a.md", "linkedin/posts/b.md", "twitter/posts/c.md", "medium/posts/d.md"):
        (topic / rel).parent.mkdir(parents=True, exist_ok=True)
        (topic / rel).write_text("Text.\n")
    got = {f.name: _platform_of(f, topic, C) for f in topic.glob("**/posts/*.md")}
    assert got == {"a.md": "linkedin_newsletter", "b.md": "linkedin", "c.md": "x", "d.md": "medium"}


def test_a_file_outside_the_topic_falls_back_to_its_folder_name(tmp_path):
    f = tmp_path / "elsewhere" / "twitter" / "posts" / "e.md"
    assert _platform_of(f, tmp_path / "a-topic", C) == "x"
