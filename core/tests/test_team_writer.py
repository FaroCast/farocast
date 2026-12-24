"""The writer graph: facts with sources, corrections that last, scopes, private topics, and the small context an agent gets.

Run: python -m pytest core/tests/test_team_writer.py
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from db.base import Base
from db.writer import WRITER_TABLES, WriterFact
from team import writer as W

WORDS = {"health": ["my surgery"]}


@pytest.fixture
def s():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e, tables=[t.__table__ for t in WRITER_TABLES])
    with sessionmaker(e)() as s:
        yield s


@pytest.fixture
def files(tmp_path):
    rules = tmp_path / "rules"
    rules.mkdir()
    (rules / "voice.md").write_text("---\ntitle: Voice\napplies_to: [all]\nused_by: [derive]\n---\nIntro text.\n\n- Short sentences.\n- Take a **position**\n  and hold it.\n")
    (rules / "platform-x.md").write_text("---\ntitle: X\napplies_to: [x]\nused_by: [derive]\n---\n- One idea per post.\n\nImages\n- A picture when it fits.\n")
    (rules / "ideas.md").write_text("---\ntitle: I\napplies_to: [all]\nused_by: [ideas]\n---\n- Not for drafts.\n")
    (tmp_path / "lint.yaml").write_text("banned_phrases: [delve, synergy]\nwarn_phrases: [robust]\n")
    (tmp_path / "about.md").write_text("# A\n## Themes\n- Open source\n- Wind energy\n## Other\n- No\n")
    (tmp_path / "log.md").write_text("# Log\n## 2026-01-05: A post\n1. Title changed. Lesson: plain titles about wind beat clever ones.\n2. Cut. Lesson: leave out my surgery story.\n")
    return tmp_path


EXTRA = [{"file": "about.md", "heading": "Themes", "as": "theme"}, {"file": "log.md", "as": "lesson"}, {"file": "../secret.md", "as": "lesson"}]
POSTS = [{"title": "Wind and grids", "url": "https://example.org/a", "platform": "medium", "date": "2026-01-02"}]


def _collect(files):
    return W.collect(files, files / "rules", files / "lint.yaml", EXTRA, POSTS, ["however"])


def test_every_fact_has_a_source_and_a_date(s, files):
    facts, missing = _collect(files)
    n = W.build(s, facts, WORDS)
    rows = s.query(WriterFact).all()
    assert all(f.source and f.source_date for f in rows)
    assert n == {"new": 11, "known": 0, "held_back": 1, "gone": 0} and missing == ["../secret.md: not found in the content folder"]
    got = {(f.predicate, f.value): f for f in rows}
    assert got[("voice_rule", "Take a position and hold it.")].platforms == []
    assert got[("voice_rule", "One idea per post.")].platforms == ["x"]
    assert ("voice_rule", "Not for drafts.") not in got and ("voice_rule", "A picture when it fits.") not in got
    assert got[("theme", "Wind energy")].status == "confirmed" and ("theme", "No") not in got
    lesson = got[("lesson", "plain titles about wind beat clever ones.")]
    assert lesson.status == "proposed" and lesson.source_date == "2026-01-05"
    assert not [v for _, v in got if "surgery" in v]


def test_a_correction_survives_reading_the_files_again(s, files):
    W.build(s, _collect(files)[0], WORDS)
    f = s.query(WriterFact).filter_by(value="Short sentences.").one()
    new = W.decide(s, f, "writer", value="Short sentences, with a long one now and then.")
    out = s.query(WriterFact).filter_by(value="synergy").one()
    W.decide(s, out, "writer", status="rejected")
    n = W.build(s, _collect(files)[0], WORDS)
    assert n["new"] == 0
    now = {x.value for _, x in W.read(s, "writer")}
    assert new.value in now and "Short sentences." not in now and "synergy" not in now
    assert new.replaces == f.id and f.status == "replaced"


def test_a_line_removed_from_its_file_is_set_aside_and_comes_back(s, files):
    W.build(s, _collect(files)[0], WORDS)
    (files / "lint.yaml").write_text("banned_phrases: [delve]\n")
    assert W.build(s, _collect(files)[0], WORDS)["gone"] == 2
    assert "synergy" not in {x.value for _, x in W.read(s, "writer")}
    (files / "lint.yaml").write_text("banned_phrases: [delve, synergy]\n")
    W.build(s, _collect(files)[0], WORDS)
    assert "synergy" in {x.value for _, x in W.read(s, "writer")}


def test_private_topics_hold_a_name_and_no_detail(s):
    g = W.graph(s)
    W.add(s, g, "writer", "private_topic", "health", "you", status="confirmed")
    for bad in ("broke a leg in 2019", "x" * 80):
        with pytest.raises(ValueError):
            W.add(s, g, "writer", "private_topic", bad, "you")
    with pytest.raises(ValueError):
        W.add(s, g, "writer", "private_topic", "money", "you", note="what happened")
    assert W.private_topics(s, "qa") == ["health"]


def test_graphs_are_kept_apart(s):
    mine = W.graph(s)
    proj = W.graph(s, "project-a", "Project A", "project", readers=["research"])
    other = W.graph(s, "guest", "A guest writer", "writer", owner="guest", readers=[])
    W.add(s, mine, "writer", "theme", "wind", "you", status="confirmed")
    W.add(s, mine, "writer", "theme", "a private plan", "you", status="confirmed", private=True)
    W.add(s, proj, "writer", "theme", "turbines", "you", status="confirmed")
    W.add(s, other, "guest", "theme", "sailing", "guest", status="confirmed")
    see = lambda who: {f.value for _, f in W.read(s, who)}
    assert see("research") == {"wind", "turbines"} and see("linkedin") == {"wind"}
    assert see("writer") == {"wind", "a private plan", "turbines"} and see("guest") == {"wind", "sailing"}
    with pytest.raises(W.NotYours):
        W.add(s, mine, "guest", "theme", "x", "guest")
    with pytest.raises(W.NotYours):
        W.decide(s, s.query(WriterFact).filter_by(value="wind").one(), "research", status="rejected")


def test_an_agent_gets_only_what_fits_its_text(s, files):
    W.build(s, _collect(files)[0], WORDS)
    g = W.graph(s)
    W.add(s, g, "writer", "person", "Dr Ada Example", "you", note="always with the title", status="confirmed")
    W.add(s, g, "writer", "private_topic", "health", "you", status="confirmed")
    for v in ("titles about wind stay plain", "recipes need exact weights"):
        W.add(s, g, "writer", "lesson", v, "you", status="confirmed")
    c = W.context(s, "linkedin", "linkedin", "A piece on wind turbines with Ada Example in it")
    assert "Short sentences." in c["text"] and "One idea per post." not in c["text"]
    assert "titles about wind" in c["text"] and "recipes" not in c["text"]
    assert "Dr Ada Example (always with the title)" in c["text"] and "health" in c["text"] and "delve" in c["text"]
    assert "Example" not in W.context(s, "xthread", "x", "nobody here")["text"]
    assert "One idea per post." in W.context(s, "xthread", "x", "nobody here")["text"]
    assert len(W.context(s, "xthread", "x", "wind", limit=300)["text"]) < 500 and len(c["facts"]) == len(set(c["facts"]))


def test_edits_are_compared_by_sentence():
    c = W.changes("One. Two is here. Three.", "One. Two was here. Three.")
    assert c == [{"before": "Two is here.", "after": "Two was here."}]
    assert W.changes("Same.", "Same.") == []


def test_export_names_its_graphs_and_leaves_private_facts_out(s, files):
    W.build(s, _collect(files)[0], WORDS)
    W.add(s, W.graph(s), "writer", "theme", "a private plan", "you", status="confirmed", private=True)
    d = W.export(s, "guest")
    assert [g["@id"] for g in d["@graph"]] == ["urn:farocast:graph:writer"]
    nodes = d["@graph"][0]["@graph"]
    work = next(n for n in nodes if "schema:CreativeWork" in n["@type"])
    assert work["schema:name"] == "Wind and grids" and work["prov:wasDerivedFrom"] == "published on medium"
    assert "a private plan" not in str(d) and "a private plan" in str(W.export(s, "writer"))
