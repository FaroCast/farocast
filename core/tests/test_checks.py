"""AI-text signals and plagiarism checks before publishing (experimental, off by default). No network: the outside
detector and the web search go through checks._http, replaced here.

Run: python -m pytest core/tests/test_checks.py
"""
from __future__ import annotations

import copy
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from fastapi.testclient import TestClient  # noqa: E402

from content_lint import LintConfig  # noqa: E402
from content_lint.originality import ArchiveIndex, ai_text_signals, web_phrases  # noqa: E402
from studio_api import app as A  # noqa: E402
from studio_api import checks as C  # noqa: E402

client = TestClient(A.app)

EVEN = " ".join(["This framework is a robust way to leverage seamless value for every team today."] * 3 +
                ["This approach is a robust way to foster pivotal growth for every team today."] * 3 +
                ["This method is a robust way to unlock transformative change for every team now."] * 3)
VARIED = ("I moved house in May. Nobody told me how quiet a lab is at night, or how long a model takes to load when "
          "the server down the hall is busy with someone else's run. So I waited. Then I read the logs again, slowly, "
          "line by line, until the error made sense. It was a typo. One letter in a path, and three hours gone. The fix "
          "took a minute; finding it took the evening. A colleague laughed when I told her the next morning, and then "
          "she showed me her own notebook from twenty years ago, full of the same kind of mistakes. We both learned it "
          "the slow way. Some lessons only stick when they cost you sleep, and this was one of them.")


def test_even_text_full_of_house_words_scores_high_with_reasons():
    cfg = LintConfig(banned_phrases=["leverage"], warn_phrases=["robust"])
    r = ai_text_signals(EVEN, cfg, ["seamless", "foster", "pivotal", "unlock", "transformative"], min_words=40)
    assert r["heuristic"] is True and "not proof" in r["note"]
    assert r["score"] >= 55 and r["level"] == "many signals"
    assert any("flagged" in x for x in r["reasons"]) and any("even" in x for x in r["reasons"])
    assert any("open with 'this'" in x for x in r["reasons"])


def test_varied_text_scores_low_and_short_text_is_not_scored():
    r = ai_text_signals(VARIED, LintConfig(), [], min_words=40)
    assert r["score"] < 25, r
    assert ai_text_signals("Too short to judge.", LintConfig())["level"] == "too short"


def test_archive_finds_a_copied_passage_and_skips_the_draft_itself(tmp_path):
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "post.md").write_text("---\ntitle: Old\n---\n\n" + VARIED)
    (tmp_path / "other.md").write_text("Something else entirely, about wind turbines and their gearboxes in winter storms.")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "copy.md").write_text(VARIED)
    idx = ArchiveIndex(8)
    assert idx.build(tmp_path, [".md"]) == 2  # hidden folders are not read
    draft = "A new opening line for the draft. " + VARIED.split(". So I waited.")[1]
    r = idx.compare(draft)
    assert r["matches"][0]["file"] == "old/post.md" and r["matches"][0]["share"] > 0.5
    assert "read the logs again" in r["matches"][0]["passages"][0]
    assert idx.compare(VARIED, exclude="old/post.md")["matches"] == []
    (tmp_path / "old" / "post.md").unlink()
    idx.build(tmp_path, [".md"])
    assert idx.compare(draft)["matches"] == []  # a removed file leaves the index


def test_web_phrases_are_short_quotes_only():
    ph = web_phrases(VARIED, 3, 8, 14)
    assert 1 <= len(ph) <= 3 and all(8 <= len(p.split()) <= 14 for p in ph)


@pytest.fixture
def checks_on(monkeypatch, tmp_path):
    ws = tmp_path / "ws"
    (ws / "topic" / "medium" / "posts").mkdir(parents=True)
    (ws / "topic" / "medium" / "posts" / "old.md").write_text(VARIED)
    real = A.cfg()

    def cfg():
        c = copy.deepcopy(real)
        c.setdefault("workspace", {})["root"] = str(ws)
        ch = c["checks"]
        ch["ai_text"]["enabled"] = True
        ch["ai_text"]["providers"]["sapling"]["enabled"] = True
        ch["plagiarism"]["enabled"] = True
        ch["plagiarism"]["web"]["provider"] = "brave"
        return c
    monkeypatch.setattr(A, "cfg", cfg)
    monkeypatch.setattr(C, "_key", lambda c, name: "test-key" if name else "")
    C._INDEX.clear()
    return ws


def test_off_by_default_says_so():
    r = client.post("/api/checks/run", json={"text": EVEN}).json()
    assert r["ai_text"] is None and r["plagiarism"] is None and "off" in r


def test_run_is_local_and_reports_both(checks_on, monkeypatch):
    monkeypatch.setattr(C, "_http", lambda *a, **k: pytest.fail("the local check made a network call"))
    r = client.post("/api/checks/run", json={"text": VARIED}).json()
    assert r["local"] is True and r["ai_text"]["heuristic"] is True
    assert r["plagiarism"]["matches"][0]["file"] == "topic/medium/posts/old.md"
    r2 = client.post("/api/checks/run", json={"text": VARIED, "path": "topic/medium/posts/old.md"}).json()
    assert r2["plagiarism"]["matches"] == []


def test_detector_asks_first_then_sends_with_its_key(checks_on, monkeypatch):
    sent = []
    monkeypatch.setattr(C, "_http", lambda m, url, h, body, t: (sent.append((url, json.loads(body))), (200, b'{"score": 0.42}'))[1])
    first = client.post("/api/checks/detector", json={"text": EVEN, "provider": "sapling"}).json()
    assert first["confirm_needed"] is True and "Sapling" in first["sent_to"] and not sent
    r = client.post("/api/checks/detector", json={"text": EVEN, "provider": "sapling", "confirm": True}).json()
    assert r["score"] == 42.0 and sent[0][1]["key"] == "test-key" and sent[0][1]["text"] == EVEN
    assert "test-key" not in json.dumps(r)


def test_web_check_sends_only_quoted_phrases_after_confirm(checks_on, monkeypatch):
    urls = []

    def fake(method, url, headers, body, timeout):
        urls.append(url)
        return 200, json.dumps({"web": {"results": [{"title": "T", "url": "https://example.org/a", "description": "nothing"}]}}).encode()
    monkeypatch.setattr(C, "_http", fake)
    first = client.post("/api/checks/web", json={"text": VARIED}).json()
    assert first["confirm_needed"] is True and first["phrases"] and not urls
    r = client.post("/api/checks/web", json={"text": VARIED, "confirm": True}).json()
    assert len(urls) == len(first["phrases"]) and all("%22" in u for u in urls)  # each search is one quoted phrase
    assert all(len(x["phrase"].split()) <= 14 for x in r["results"])
