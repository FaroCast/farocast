"""Rule packs: copying the starter pack into a workspace never replaces the writer's own files."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from rulefiles import packs  # noqa: E402


def test_platforms_pack_is_available():
    assert "platforms" in packs.available()


def test_install_copies_rule_files_and_keeps_existing_ones(tmp_path):
    dest = tmp_path / ".farocast" / "rules"
    dest.mkdir(parents=True)
    (dest / "platform-x.md").write_text("mine")
    r = packs.install("platforms", dest)
    assert "platform-x.md" in r["skipped"] and (dest / "platform-x.md").read_text() == "mine"
    assert "images.md" in r["copied"] and "platform-substack.md" in r["copied"]
    assert not (dest / "README.md").exists() and not list(dest.glob("*.yaml")) and not list(dest.glob("*.tmp"))
    again = packs.install("platforms", dest)
    assert again["copied"] == [] and len(again["skipped"]) == len(r["copied"]) + 1


def test_unknown_or_escaping_pack_is_refused(tmp_path):
    for name in ("nope", "../rules"):
        with pytest.raises(FileNotFoundError):
            packs.install(name, tmp_path)
