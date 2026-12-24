"""Guest profiles (core/studio_api/guests.py) and shared graphs (core/studio_api/graphs.py): profiles read from
transcripts, posts and (where this Farocast has one) the clip log, with every decision kept; a JSON-LD export that
follows the sharing lists; an import kept as a separate named graph that is never merged; a search across both with
each answer tagged. No network, no model.

Run: python -m pytest core/tests/test_guests_graphs.py
"""
from __future__ import annotations

import copy
import datetime as dt
import os
import pathlib
import sys
import tempfile
import uuid

import pytest

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-guests-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "config.yaml")
    (_TMP / "config.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\nnotifications:\n  desktop: false\n')

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from fastapi.testclient import TestClient  # noqa: E402

from db import ledger  # noqa: E402
from db.guests import GuestProfile, ImportedNode  # noqa: E402
from studio_api import app as A  # noqa: E402
from studio_api import graphs as GR  # noqa: E402
from studio_api import guests as G  # noqa: E402

client = TestClient(A.app)
QUOTE = "open source is a public good that needs maintainers who are paid for the dull parts of the work"


def test_speakers_split_and_leave_the_owner_out():
    assert G.speakers("Ada Quill and Host Person", ["host person"]) == ["Ada Quill"]
    assert G.speakers("Ada Quill, Ben Arno & Cy Dorn", []) == ["Ada Quill", "Ben Arno", "Cy Dorn"]
    assert G.speakers(None, []) == []


def test_transcript_lines_in_three_shapes():
    text = ("[00:12:03] Ada Quill: the first line\n**Ben Arno**: a second line\n\n"
            "WEBVTT\n\n00:01:05.000 --> 00:01:09.000\n<v Ada Quill>spoken in a cue</v>\nNote that this is not a speaker line")
    got = G.transcript_lines(text)
    assert ("Ada Quill", "00:12:03", "the first line") in got
    assert ("Ben Arno", None, "a second line") in got
    assert ("Ada Quill", "00:01:05", "spoken in a cue") in got


def _root() -> pathlib.Path:
    root = A.workspace_root(A.cfg())
    root.mkdir(parents=True, exist_ok=True)
    return root


@pytest.fixture()
def world(monkeypatch):
    """A guest you typed in, a transcript naming them, and a published post that links them."""
    tag = uuid.uuid4().hex[:6]
    name = f"Ada Quill{tag}"
    folder = _root() / f"guests-test-{tag}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "episode-transcript.md").write_text(f"[00:04:10] {name}: {QUOTE}\nHost: short\n{name}: too short\n", encoding="utf-8")
    base = copy.deepcopy(A.cfg())
    base["guests"] = {**base.get("guests", {}), "owner_names": ["The Host"], "transcripts": [f"guests-test-{tag}/*transcript*.md"]}
    monkeypatch.setattr(A, "cfg", lambda: base)
    with A.db() as s:
        t = ledger.Topic(slug=f"guests-{tag}", title="Open source money")
        s.add(t)
        s.flush()
        it = ledger.ContentItem(topic_id=t.id, platform="linkedin", kind="post", title="On paying maintainers", status="published",
                                extra={"text": f"I talked with [{name}](https://people.example/{tag}) about who pays for open source."})
        s.add(it)
        s.flush()
        s.add(ledger.Publication(content_item_id=it.id, platform="linkedin", url=f"https://www.linkedin.com/feed/update/{tag}/"))
        s.commit()
    assert client.post("/api/guests", json={"name": name}).status_code == 200  # written down by you: confirmed
    return {"name": name, "key": G.guest_key(name), "tag": tag, "cfg": base}


def test_build_reads_transcripts_and_posts(world):
    assert client.post("/api/guests/build").status_code == 200
    d = client.get(f"/api/guests/{world['key']}").json()
    assert d["status"] == "confirmed"
    quotes = {f["value"]: f for f in d["facts"] if f["kind"] == "quote"}
    assert quotes[QUOTE]["at"] == "00:04:10" and quotes[QUOTE]["source"].startswith("transcript:")
    assert quotes[QUOTE]["status"] == "proposed" and "too short" not in quotes
    link = next(f for f in d["facts"] if f["kind"] == "link")
    assert link["url"] == f"https://people.example/{world['tag']}" and link["status"] == "proposed"  # the post's own link
    assert any(f["kind"] == "appearance" and f["source"].startswith("post:") for f in d["facts"])


def test_decisions_survive_a_second_read(world):
    client.post("/api/guests/build")
    d = client.get(f"/api/guests/{world['key']}").json()
    q = next(f for f in d["facts"] if f["kind"] == "quote")
    assert client.post(f"/api/guests/facts/{q['id']}", json={"status": "rejected"}).status_code == 200
    client.post("/api/guests/build")
    d2 = client.get(f"/api/guests/{world['key']}").json()
    assert len(d2["facts"]) == len(d["facts"]) and next(f for f in d2["facts"] if f["id"] == q["id"])["status"] == "rejected"


def test_a_link_must_be_a_real_address(world):
    assert client.post(f"/api/guests/{world['key']}/facts", json={"kind": "link", "value": "their profile"}).status_code == 400
    r = client.post(f"/api/guests/{world['key']}/facts", json={"kind": "link", "value": "https://profile.example/ada"})
    assert r.status_code == 200 and r.json()["status"] == "confirmed"


def test_export_shares_a_guest_only_once_readers_are_set(world):
    client.post("/api/guests/build")
    assert world["name"] not in str(client.get("/api/graphs/export").json())  # shared with nobody by default
    client.patch(f"/api/guests/{world['key']}", json={"readers": ["*"]})
    out = client.get("/api/graphs/export").json()
    guest = next(x for x in out["@graph"] if x["@id"].endswith(f"guest:{world['key']}"))
    person = guest["@graph"][0]
    assert person["@type"] == "schema:Person" and person["schema:name"] == world["name"]
    assert QUOTE not in str(guest)  # a proposed quote stays home until confirmed
    assert out["fc:format"] == GR.FORMAT and out["fc:exportedBy"].startswith("urn:farocast:instance:")


def test_the_post_graph_stays_home_unless_shared(world, monkeypatch):
    if GR.W is not None:
        pytest.skip("with the writer graph, the post graph follows its readers (tested with the agent team)")
    with A.db() as s:
        s.add(ledger.KgNode(type="theme", key=f"t-{world['tag']}", label=f"post theme {world['tag']}", status="confirmed"))
        s.commit()
    assert f"post theme {world['tag']}" not in str(client.get("/api/graphs/export").json())
    with A.db() as s:
        assert f"post theme {world['tag']}" in str(GR.export(s, "writer"))  # your own export keeps it
    world["cfg"]["graphs"] = {**world["cfg"].get("graphs", {}), "share_post_graph": True}
    assert f"post theme {world['tag']}" in str(client.get("/api/graphs/export").json())


def test_import_is_kept_apart_and_search_tags_each_answer(world):
    tag = world["tag"]
    with A.db() as s:
        own = s.query(GuestProfile).count()
    other = {"@context": GR.CONTEXT, "fc:format": GR.FORMAT, "fc:exportedBy": "urn:farocast:instance:other", "fc:instanceName": "Another desk",
             "@graph": [{"@id": "urn:x:g", "@graph": [{"@id": "urn:x:1", "@type": "skos:Concept", "skos:prefLabel": f"Ada Quill{tag} abroad"},
                                                     {"@id": "urn:x:2", "@type": "schema:Person", "schema:name": "Someone Else"}]}]}
    r = client.post("/api/graphs/import", json={"name": f"peer-{tag}", "data": other})
    assert r.status_code == 200 and r.json()["nodes"] == 2
    assert client.post("/api/graphs/import", json={"name": f"peer-{tag}", "data": other}).status_code == 409
    assert client.post("/api/graphs/import", json={"name": f"peer-{tag}", "data": other, "replace": True}).json()["replaced"]
    with A.db() as s:
        assert s.query(GuestProfile).count() == own  # nothing merged into yours
    hits = client.get("/api/graphs/search", params={"q": f"Ada Quill{tag}"}).json()["results"]
    assert {"own:guests", f"imported:peer-{tag}"} <= {h["graph"] for h in hits}
    only = client.get("/api/graphs/search", params={"q": f"Ada Quill{tag}", "graphs": "imported"}).json()["results"]
    assert {h["graph"] for h in only} == {f"imported:peer-{tag}"}
    assert client.delete(f"/api/graphs/imported/peer-{tag}").status_code == 200
    with A.db() as s:
        assert not s.query(ImportedNode).filter(ImportedNode.label.like(f"%{tag}%")).count()


def test_not_a_graph_is_refused():
    assert client.post("/api/graphs/import", json={"name": "bad-one", "data": {"hello": "world"}}).status_code == 400
    assert client.post("/api/graphs/import", json={"name": "Bad Name", "data": {"@graph": []}}).status_code == 400


def test_the_clip_log_makes_a_confirmed_appearance(world):
    clips = pytest.importorskip("db.clips")
    tag, name = world["tag"], world["name"]
    now = A.now()
    with A.db() as s:
        clip = clips.Clip(clip_id=f"clip-{tag}", title="Paying the maintainers", speaker=f"{name} and The Host", show="Open Talk",
                          first_words="the thing nobody budgets for is maintenance", question="Who pays for open source?",
                          place_in_recording="00:04:10", full_show="https://video.example/full")
        s.add(clip)
        s.flush()
        po = clips.ClipPosting(clip_id=clip.id, version=1, platform="youtube", account="main", posted_at=now - dt.timedelta(days=8),
                               link=f"https://youtu.be/{tag}aaaaa", link_key=f"yt-{tag}")
        s.add(po)
        s.flush()
        s.add(clips.ClipReading(posting_id=po.id, read_at=now, read_on=now.date().isoformat(), age_days=7, slot=7, source="form",
                                views=1500, likes=40))
        s.commit()
    client.post("/api/guests/build")
    d = client.get(f"/api/guests/{world['key']}").json()
    assert any(f["kind"] == "appearance" and f["status"] == "confirmed" and f["ref"] == f"clip:clip-{tag}" for f in d["facts"])
    assert d["performance"]["platforms"][0]["total_views"] == 1500
    with A.db() as s:
        assert not s.query(GuestProfile).filter_by(key="the-host").first()  # the owner is never made a guest


def test_writer_graph_private_facts_never_leave(world):
    W = pytest.importorskip("team.writer")
    with A.db() as s:
        g = W.graph(s)
        W.add(s, g, W.OWNER, "theme", f"a private theme {world['tag']}", "you", status="confirmed", private=True)
        W.add(s, g, W.OWNER, "theme", f"a public theme {world['tag']}", "you", status="confirmed")
        g.readers = ["*"]
        s.commit()
    text = str(client.get("/api/graphs/export").json())
    assert f"a public theme {world['tag']}" in text and f"a private theme {world['tag']}" not in text
