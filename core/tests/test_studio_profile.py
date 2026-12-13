"""Tests for Studio > Writer profile (core/studio_api/profile.py). No model and no network: the post list, the
post text and the model call are replaced.

Run: python -m pytest core/tests/test_studio_profile.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

import pytest

# A throwaway install, unless another test module in this run has already set one up before importing the app.
if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-profile-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core"))

from fastapi.testclient import TestClient  # noqa: E402

from studio_api import app as A  # noqa: E402
from studio_api import profile as P  # noqa: E402

client = TestClient(A.app)

POST = """# Lessons from the outage

**Author**: Alex Writer
**Status**: Published

I remember my first night on call, when the main server failed and we ran the shop from a laptop for an hour. Nobody panicked.
That night taught me more about redundancy than any textbook. Moreover, the habit stayed with me.

Open source is free in money and expensive in time. Teams forget that the bill arrives later.

The Linux Foundation reported that most companies now depend on open source for critical systems. Does yours?

We patched the old server rack the next morning. It took two hours, a borrowed laptop and a lot of tea. The owner
asked one question only, which was whether the backup would work next time, and I could not answer him honestly.
So we wrote the drill down, ran it every week after that, and nobody complained once the second failure came.

## References

1. Linux Foundation, 2024, "Open source in the enterprise", a very long reference line that should not count as style.
"""


def test_prose_drops_labels_and_references():
    t = P._prose(POST)
    assert "**Author**" not in t and "Status" not in t
    assert "very long reference line" not in t
    assert "server failed" in t


def test_measure_counts_the_writing():
    m = P.measure(P._prose(POST))
    assert m["words"] > 50
    assert m["questions"] > 0
    assert m["first_person"] > 0
    assert m["em_dashes"] == 0
    assert m["connectors"].get("moreover") == 1


def test_quote_must_be_in_the_post_and_long_enough():
    assert P.quote_in("when the main server failed and we ran the shop from a laptop", POST)
    assert P.quote_in("When the main server failed, and we ran the shop from a laptop", POST)  # punctuation and case aside
    assert not P.quote_in("when the network failed and we waited for days", POST)
    assert not P.quote_in("server", POST)


@pytest.fixture()
def one_post(monkeypatch):
    item = "11111111-1111-1111-1111-111111111111"
    posts = [{"id": item, "platform": "substack", "title": "Lessons from the outage", "path": "t/substack/posts/x.md",
              "topic": "lessons-from-the-outage", "topic_title": "Lessons from the outage", "date": "2026-11-02",
              "url": "https://example.substack.com/p/lessons"}]
    monkeypatch.setattr(P, "_posts", lambda c=None: posts)
    monkeypatch.setattr(P, "_text", lambda path: POST)

    def fake_model(job, system, user, cfg=None, max_tokens=0):
        assert job == "profile_extract"
        return {"tone": ["reflective", "not-a-tone"],
                "stories": [
                    {"title": "Server failure on call", "summary": "Running the shop from a laptop.", "quote": "I remember my first night on call, when the main server failed"},
                    {"title": "Invented story", "summary": "x", "quote": "I rebuilt the whole company alone in a week"},
                    {"title": "Not a story", "summary": "x", "quote": "Open source is free in money and expensive in time"}],
                "themes": ["redundancy", "open source costs"],
                "entities": [{"name": "Linux Foundation", "kind": "organisation", "quote": "The Linux Foundation reported that most companies now depend"},
                             {"name": "Red Hat", "kind": "organisation", "quote": "The Linux Foundation reported that most companies now depend"}],
                "claims": [{"claim": "Most companies depend on open source.", "source": "Linux Foundation",
                            "quote": "most companies now depend on open source for critical systems"}],
                "_model": "fake"}
    import agent.runtime as R
    monkeypatch.setattr(R, "chat_json", fake_model)
    return item


def test_analyse_keeps_only_quoted_proposals_and_stories_stay_private(one_post):
    r = P.analyse(actor="test", force=True)
    assert r["kept"] == {"story": 1, "theme": 2, "entity": 1, "claim": 1}
    assert r["dropped"]["story"] == 2 and r["dropped"]["entity"] == 1

    stories = client.get("/api/profile/review?type=story&status=proposed").json()
    assert [s["label"] for s in stories] == ["Server failure on call"]
    assert stories[0]["visibility"] == "private"
    assert stories[0]["seen_in"][0]["quote"].startswith("I remember my first night")

    claims = client.get("/api/profile/review?type=claim&status=all").json()
    assert claims[0]["sources"] == ["Linux Foundation"]

    # a post already read with the same text is skipped
    assert P.analyse(actor="test")["posts"] == 0


def test_only_confirmed_public_stories_reach_drafting(one_post):
    P.analyse(actor="test", force=True)
    story = client.get("/api/profile/review?type=story&status=all").json()[0]
    assert "Server failure" not in P.voice_context("substack")

    client.post(f"/api/profile/nodes/{story['id']}", json={"status": "confirmed"})
    assert "Server failure" not in P.voice_context("substack")  # confirmed but still private

    r = client.post(f"/api/profile/nodes/{story['id']}", json={"visibility": "public"}).json()
    assert r["visibility"] == "public" and r["status"] == "confirmed"
    assert "Server failure on call" in P.voice_context("substack")

    assert client.post(f"/api/profile/nodes/{story['id']}", json={"status": "maybe"}).status_code == 400


def test_check_compares_a_draft_with_the_band(one_post):
    P.style_profile()
    draft = "We delve into a robust and seamless landscape of synergy. " * 12
    r = client.post("/api/profile/check", json={"text": draft, "platform": "substack"}).json()
    assert r["words"] > 50
    assert {"delve", "robust", "seamless", "landscape", "synergy"} <= set(r["watch_words"])
    assert any(row["state"] in ("below", "above") for row in r["rows"])
    assert r["outside"] == sum(1 for row in r["rows"] if row["state"] in ("below", "above"))


def test_themes_spelt_two_ways_become_one(monkeypatch):
    from studio_api import profile as P
    L = A.ledger
    assert P._theme_key("Self‑Similarity") == P._theme_key("self similarity") == P._theme_key("self-similarities")
    with A.db() as s:
        a = L.KgNode(type="post", key="tp-a", label="A", status="confirmed")
        b = L.KgNode(type="post", key="tp-b", label="B", status="confirmed")
        t1 = L.KgNode(type="theme", key="self-similarity", label="self-similarity", status="proposed")
        t2 = L.KgNode(type="theme", key="self similarity x", label="self‑similarity", status="proposed")
        s.add_all([a, b, t1, t2]); s.flush()
        s.add_all([L.KgEdge(type="has_theme", src_id=a.id, dst_id=t1.id, status="proposed"),
                   L.KgEdge(type="has_theme", src_id=b.id, dst_id=t2.id, status="proposed"),
                   L.KgEdge(type="has_theme", src_id=a.id, dst_id=t2.id, status="proposed")])
        s.commit()
    assert P.normalise_themes()["merged"] >= 1
    with A.db() as s:
        live = [n for n in s.query(L.KgNode).filter_by(type="theme").all() if P._theme_key(n.label) == "self similarity" and n.status != "retired"]
        assert len(live) == 1
        assert s.query(L.KgEdge).filter_by(dst_id=live[0].id, type="has_theme").count() == 2  # A once, B once


def test_similar_themes_and_merge(monkeypatch):
    from studio_api import profile as P
    L = A.ledger
    with A.db() as s:
        p = L.KgNode(type="post", key="tp-c", label="C", status="confirmed")
        x = L.KgNode(type="theme", key="brain drain", label="brain drain", status="proposed")
        y = L.KgNode(type="theme", key="talent drain", label="talent drain", status="proposed")
        z = L.KgNode(type="theme", key="fire safety", label="fire safety", status="proposed")
        s.add_all([p, x, y, z]); s.flush()
        s.add(L.KgEdge(type="has_theme", src_id=p.id, dst_id=y.id, status="proposed"))
        s.commit()
        ids = {n.label: str(n.id) for n in (x, y, z)}
    vec = {"brain drain": [1, 0.1, 0], "talent drain": [0.95, 0.2, 0], "fire safety": [0, 0, 1]}
    monkeypatch.setattr(P, "_embed", lambda texts, c: [vec.get(t, [0, 1, 0]) for t in texts])
    r = client.get("/api/profile/themes/similar")
    assert r.status_code == 200, r.text
    groups = [{t["label"] for t in g["themes"]} for g in r.json()["groups"]]
    assert {"brain drain", "talent drain"} in groups and not any("fire safety" in g for g in groups)
    r = client.post("/api/profile/themes/merge", json={"keep": ids["brain drain"], "merge": [ids["talent drain"]]})
    assert r.status_code == 200 and r.json()["links_moved"] == 1
    groups = [{t["label"] for t in g["themes"]} for g in client.get("/api/profile/themes/similar").json()["groups"]]
    assert not any("talent drain" in g for g in groups)


def test_similar_themes_says_when_the_model_server_is_down(monkeypatch):
    from studio_api import profile as P
    def down(texts, c):
        raise ConnectionError("timed out")
    monkeypatch.setattr(P, "_embed", down)
    r = client.get("/api/profile/themes/similar")
    assert r.status_code == 503 and "model server" in r.text
