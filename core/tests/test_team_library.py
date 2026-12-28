"""Agents ask the library before the web and say what they used; QA looks at the credit line of borrowed clips. The model is a fake.

Run: python -m pytest core/tests/test_team_library.py
"""
from __future__ import annotations

import json

import pytest

from db.agents import TeamConsent
from db.materials import MaterialUse
from materials import importer
from team import orchestrator as O
from test_team_jobs import _whole, world  # noqa: F401
from test_team_producer import _lines, _producer, film  # noqa: F401

CREDIT = "Source: Wind Film (2001), directed by A. Example"


@pytest.fixture
def stocked(film):  # noqa: F811
    film.cfg["library"] = {"never": [], "agent_items": 6}

    def put(*rows):
        with film.sf() as s:
            importer.import_rows(s, film.cfg, list(enumerate(rows, 1)))
            s.commit()
    film.put = put
    put({"id": "crew-notes", "kind": "document", "title": "Crews on wind farms, my notes", "said": "Two crews look after 1,200 turbines", "checked": True, "permission": "own"},
        {"id": "crew-rumour", "kind": "web_source", "title": "A page about wind crews", "url": "https://example.org/r"},
        {"id": "crew-secret", "kind": "document", "title": "Crews on wind farms, private", "private": True},
        {"id": "plain-film", "kind": "film_clip", "title": "The plain is large", "show": "Wind Film (2001)", "credit": CREDIT, "permission": "excerpt", "shows": "a large plain with ground to the horizon",
         "places": ["clips/plain.mp4"]},
        {"id": "plain-photo", "kind": "photo", "title": "The plain is large, with Bob", "people": ["Bob"], "permission": "own"},
        {"id": "calm", "kind": "song", "title": "Calm", "credit": "Calm by C., CC BY 4.0", "permission": "credit", "topics": ["explain"]})
    return film


def test_the_library_is_asked_first_and_the_output_says_what_was_used(stocked):
    job, status = stocked.go(_whole(), recipe="outline", topic="crews on wind farms")
    r = stocked.steps(job)["research"].output
    assert status == "needs_you" and [s["material"] for s in r["sources"]] == ["crew-notes", "crew-rumour", None]  # the forum thread with no word of the topic is left out
    assert r["sources"][0]["kind"] == "yours" and r["sources"][1]["kind"] == "library" and r["library_used"] == ["crew-notes"] and r["web_searched"]
    assert "secret" not in json.dumps(r)
    with stocked.sf() as s:
        assert [u.used_in.startswith("draft: crews on wind farms") for u in s.query(MaterialUse)] == [True]


def test_an_unchecked_item_proves_nothing(stocked):
    fake = _whole(agent_research=[{"queries": ["wind crews"]}, {"findings": [{"text": "A page says crews are fine.", "sources": [2]}], "gaps": []}])
    job, status = stocked.go(fake, recipe="outline", topic="crews on wind farms")
    assert status == "failed" and "no finding rests on a paper" in stocked.job(job).error


def test_enough_checked_sources_leave_out_the_web(stocked):
    stocked.cfg["library"]["enough_sources"] = 1
    fake = _whole(agent_research={"findings": [{"text": "Two crews look after 1,200 turbines.", "sources": [1]}], "gaps": []})
    job, _ = stocked.go(fake, recipe="outline", topic="crews on wind farms")
    r = stocked.steps(job)["research"].output
    assert not r["web_searched"] and all(s["material"] for s in r["sources"])


def _picks(key):
    """Spoken lines that choose this library item for the first chapter only."""
    n = iter([key] + [None] * 50)
    return lambda: {**_lines()(), "library": next(n)}


def test_a_library_clip_comes_with_its_file_and_credit(stocked):
    fake = _producer(lines=_picks("plain-film"))
    job, status, d = stocked.film(fake)
    out = stocked.steps(job)["check video"].output
    v = out["plan"]["videos"][0]["scenes"][0]["visual"]
    assert v["material"] == "plain-film" and v["kind"] == "clip" and v["on_screen"] == CREDIT and v["file"].endswith("clips/plain.mp4") and out["library_used"] == ["plain-film"]
    h = json.loads((d / "handoff.json").read_text())
    assert h["credits"] == [CREDIT] and h["music_ideas"]["explain"][0]["material"] == "calm"
    asked = next(u for j, _, u in fake.asked if "This is chapter 1" in u)
    assert "- plain-film: " in asked and "plain-photo" not in asked  # nobody recorded Bob's consent


def test_qa_stops_a_clip_whose_permission_was_taken_back(stocked):
    job, _, d = stocked.film(_producer(lines=_picks("plain-film")))
    stocked.put({"id": "plain-film", "permission": "no"})
    problems = O.finish_video(O._Job(stocked.sf, stocked.cfg, job, stocked.ws))[1]
    assert any("cannot be used: it may not be used" in p for p in problems["long"]) and not (d / "handoff.json").exists()


def test_a_borrowed_clip_typed_as_a_path_needs_its_credit_too(stocked):
    job, _, d = stocked.film(images=[{"file": str(stocked.ws / "clips" / "plain.mp4"), "scene": 1, "kind": "clip", "shows": "the plain", "source": "a film"}])
    r = stocked.steps(job)["check video"].output["report"]
    assert r["verdict"] == "stop" and any("credit line is not on the screen" in p["what"] for p in r["problems"]) and not (d / "handoff.json").exists()


def test_the_model_cannot_name_an_item_it_was_not_offered(stocked):
    job, status, _ = stocked.film(_producer(lines=_picks("crew-secret")))
    assert status == "needs_you" and stocked.steps(job)["long video"].attempts == 2


def test_a_photo_of_a_person_needs_a_consent(stocked):
    job, status, d = stocked.film(images=[{"file": "library:plain-photo", "scene": 1}])
    assert stocked.steps(job)["check video"].output["blocked"] == ["a picture from the library shows Bob, and there is no recorded consent"]
    with stocked.sf() as s:
        s.add(TeamConsent(person="Bob", use="face", given_by="Bob", given_on="2026-01-01", proof="letter"))
        s.commit()
    assert O.finish_video(O._Job(stocked.sf, stocked.cfg, job, stocked.ws))[2] == [] and (d / "handoff.json").exists()
