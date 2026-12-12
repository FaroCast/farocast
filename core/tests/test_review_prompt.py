"""The model review prompt is neutral and takes style only from the writer's own rules."""
from __future__ import annotations

import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "core"), str(REPO / "shared")]

from agent import review  # noqa: E402


def test_base_prompt_has_no_built_in_style():
    p = review.build_prompt({}, "x").lower()
    for word in ("ellips", "emoji", "em dash", "author's own style"):
        assert word not in p
    assert "misspelt" in p and "contradict" in p and review.NO_RULES.lower() in p


def test_rules_come_from_the_workspace(tmp_path):
    rules = tmp_path / ".farocast" / "rules"
    rules.mkdir(parents=True)
    (rules / "voice.md").write_text("---\ntitle: Voice\napplies_to: [all]\nused_by: [review]\n---\nNo exclamation marks.\n")
    (rules / "ideas.md").write_text("---\ntitle: Ideas\napplies_to: [all]\nused_by: [ideas]\n---\nThink big.\n")
    (tmp_path / ".farocast" / "lint.yaml").write_text("forbid_em_dash: true\nbanned_phrases: [synergy]\n")
    p = review.build_prompt({"workspace": {"root": str(tmp_path)}}, "mastodon")
    assert "No exclamation marks." in p and "Think big." not in p
    assert "does not use em dashes" in p and "'synergy'" in p
    assert review.NO_RULES not in p


def test_source_text_goes_into_the_user_message():
    assert review.user_message("Post body") == "Post body"
    m = review.user_message("Post body", "The article says 40%.")
    assert "Post body" in m and "must not contradict" in m and "40%" in m


def test_publish_and_runner_share_the_builder():
    for f in ("core/agent/runner.py", "core/agent/publish.py"):
        src = (REPO / f).read_text()
        assert "REVIEW_SYSTEM" not in src and "review_prompt.build_prompt" in src
