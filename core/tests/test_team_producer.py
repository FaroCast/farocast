"""The video producer: times from words, slides of at most a tenth, titles, sources, English lines, and consent.

Run: python -m pytest core/tests/test_team_producer.py
"""
from __future__ import annotations

import itertools
import json

import pytest

from db.agents import TeamConsent
from team import orchestrator as O, producer as P
from test_team_jobs import Fake, world  # noqa: F401  (the same fake world)

C = {"words_per_minute": 150, "slide_share": .1, "short_seconds": [15, 175], "moods": ["explain", "hope"], "long_minutes": 2, "max_chapters": 8, "shorts": 2, "languages": {"es": "Spanish"}}
TEXT = ("Two crews look after 1,200 turbines on the plain. They talk to each other every morning before the wind comes up. " * 4
        + "The maps came later than the work did. Nobody asked for a third crew in all those years.")


NEW = (a + b + c for a, b, c in itertools.cycle(itertools.product(("ba", "ko", "mi", "ru", "te", "lo", "sa", "ne"), ("dor", "lan", "fex", "gim", "pol", "vut", "zar", "win"),
                                                                  ("a", "en", "ish", "or", "um", "et", "ly", "os", "ik", "ard"))))


def _lines(n=9, **k):
    """New sentences of made-up words for every question, as chapters may not repeat each other."""
    return lambda: {"lines": [{"say": " ".join(next(NEW) for _ in range(10)) + ".", **k} for _ in range(n)], "show": "two people at a table", "show_kind": "picture"}


def _producer(**more):
    plan = {"title": "Two crews are enough", "second_line": "What a morning talk is worth", "question": "Who do you talk to first?",
            "chapters": [{"heading": "The plain is large", "point": "It is a lot of ground", "quote": "Two crews look after 1,200 turbines", "mood": "explain"},
                         {"heading": "Talking beats maps", "point": "They know it by heart", "quote": "The maps came later than the work did", "mood": "hope"}]}
    ideas = {"shorts": [{"title": "Maps come second", "second_line": "Work comes first", "question": "What did you draw too early?", "quote": "The maps came later than the work did", "mood": "hope"},
                        {"title": "A third crew nobody wanted", "second_line": "Small is fine", "question": "Is your team too big?", "quote": "Nobody asked for a third crew", "mood": "explain"}]}

    def answer(system, user):
        return more.get("plan", plan) if user.startswith("Plan a video") else more.get("ideas", ideas) if user.startswith("Find ") else (lambda x: x() if callable(x) else x)(more.get("lines", _lines()))
    return Fake(agent_producer=answer, agent_qa={"problems": []})


@pytest.fixture
def film(world):  # noqa: F811
    world.cfg["producer"] = C
    (world.ws / "v.md").write_text(f"---\ntitle: Two crews\n---\n\n{TEXT}\n")

    def go(fake=None, **options):
        job, status = world.go(fake or _producer(), recipe="video", source_path="v.md", options=options)
        return job, status, world.home / "agents" / "jobs" / job / "video"
    world.film = go
    return world


def _video(kind="short", said=90, **k):
    s = P.Scene(heading="A map", mood="explain", lines=[P.Line(say="word " * said)], visual=P.Visual(shows="a map"))
    return P.set_times(P.Video(**{"kind": kind, "id": "x", "title": "Maps come second", "question": "Why?", "scenes": [s], **k}), C)


@pytest.mark.parametrize("said", [40, 90, 200, 400])
def test_slides_never_take_more_than_a_tenth(said):
    v = _video(said=said)
    assert (v.title_slide + v.closing_slide) / v.seconds <= .1
    assert v.seconds == pytest.approx(said / 2.5 + .2 + v.title_slide + v.closing_slide, abs=.11)


def test_length_of_a_short():
    plan = P.VideoPlan(source_title="x")
    assert any("15 to 175" in p for p in P.check_video(_video(said=20), plan, "", C)) and any("15 to 175" in p for p in P.check_video(_video(said=450), plan, "", C))
    assert P.check_video(_video(), plan, "", C) == []


@pytest.mark.parametrize("title, fine", [("Why will small models win?", True), ("Two crews are enough", True), ("Ada on small models", False), ("Ada Example explains maps", False),
                                         ("On the future of wind", False), ("Why she talks to nobody", True), ("She talks about maps", False), ("Episode 4", False), ("", False), ("word " * 13, False),
                                         ("Ada, a life", False)])
def test_titles_say_the_main_thing(title, fine):
    assert (P.label_fault(title, ["Ada Example"]) is None) == fine


def test_borrowed_film_translations_and_numbers_are_checked():
    plan = P.VideoPlan(source_title="x")
    v = _video()
    v.scenes[0].visual = P.Visual(kind="clip", shows="a scene")
    v.scenes[0].lines[0].say += " 77"
    v.language = "es"
    got = " ".join(P.check_video(v, plan, "no figure here", C))
    assert "without its source" in got and "English translation" in got and "77" in got
    v.scenes[0].visual = P.Visual(kind="clip", shows="a scene", source="A channel", on_screen="Source: A channel")
    v.scenes[0].lines[0].english = "words"
    assert P.check_video(v, plan, "77", C) == []


def test_from_text_to_checked_files(film):
    job, status, d = film.film()
    out = film.steps(job)["check video"].output
    assert status == "needs_you" and out["blocked"] == [] and out["report"]["verdict"] == "look" or out["report"]["verdict"] == "clean", out["report"]
    assert sorted(x.name for x in d.iterdir()) == sorted(["handoff.json", "plan.json", "long-script.md", "short-01-script.md", "short-02-script.md",
                                                          "narration-long.md", "narration-short-01.md", "narration-short-02.md", "qa.md"])
    assert (d / "qa.md").read_text().startswith("# QA on the video scripts: ")
    n = (d / "narration-long.md").read_text()
    assert n.count("## SLIDE") == 2 and all(ln.startswith(("> ", "#", "<!--")) or not ln for ln in n.splitlines())
    h = json.loads((d / "handoff.json").read_text())
    assert [v["shape"] for v in h["videos"]] == ["1920x1080", "1080x1920", "1080x1920"] and len(h["still_needed"]) == 3
    assert "0:00 Two crews are enough" in (d / "long-script.md").read_text()


def test_a_cloned_voice_is_blocked_until_consent_is_recorded_and_again_when_withdrawn(film):
    job, status, d = film.film(voice={"engine": "clone", "person": "Ada Example", "sample": "ada.wav"}, look="podcast", people=["Ada Example"])
    out = film.steps(job)["check video"].output
    assert status == "needs_you" and out["report"]["verdict"] == "stop" and not (d / "handoff.json").exists()
    from chief import tools as T  # the chief sees this stop
    q = T.verdicts([film.steps(job)["check video"]], str(d.parent))
    assert q[0]["verdict"] == "stop" and q[0]["file"].endswith("video/long-script.md") and q[0]["qa_file"].endswith("video/qa.md")
    assert "no recorded consent for the voice" in q[0]["serious"][0]
    assert out["blocked"] == ["there is no recorded consent for the voice of Ada Example", "there is no recorded consent for the face of Ada Example"]
    def again():
        return O.finish_video(O._Job(film.sf, film.cfg, job, film.ws))[2]
    with film.sf() as s:
        s.add_all([TeamConsent(person="Ada Example", use=u, given_by="Ada Example", given_on="2026-01-01", proof="letter") for u in ("voice", "face")])
        s.commit()
    assert again() == [] and (d / "handoff.json").exists()
    with film.sf() as s:
        s.query(TeamConsent).filter_by(use="voice").one().withdrawn_on = "2026-02-01"
        s.commit()
    assert again() == ["there is no recorded consent for the voice of Ada Example"] and not (d / "handoff.json").exists()


def test_a_quote_that_is_not_in_the_text_is_refused(film):
    bad = {"title": "Two crews", "question": "Why?", "chapters": [{"heading": "One thing", "point": "something made up", "quote": "this never stood in the text", "mood": "hope"}] * 2}
    job, status, _ = film.film(_producer(plan=bad))
    assert status == "failed" and "not in the text word for word" in film.job(job).error


def test_another_language_needs_english_in_every_line(film):
    job, status, d = film.film(language="es")
    assert status == "failed" and "English translation" in film.job(job).error
    job, status, d = film.film(_producer(lines=_lines(english="Two crews look after it.")), language="es")
    h = json.loads((d / "handoff.json").read_text())
    assert status == "needs_you" and len(h["videos"][1]["english"]) == 9 and "[Two crews look after it.]" in (d / "short-01-script.md").read_text()


def test_your_clip_goes_where_you_say_and_carries_its_source(film):
    _, _, d = film.film(images=[{"file": "a.mp4", "kind": "clip", "scene": 2, "shows": "the plain", "source": "A channel"}])
    assert "Source: A channel" in (d / "long-script.md").read_text()
    job, _, d = film.film(images=[{"file": "a.mp4", "kind": "clip", "scene": 2, "shows": "the plain"}])
    assert not (d / "handoff.json").exists() and film.steps(job)["check video"].output["report"]["verdict"] == "stop"


@pytest.mark.parametrize("o", [{"language": "xx"}, {"look": "hologram"}, {"voice": {"engine": "magic"}}])
def test_unknown_choices_are_refused(film, o):
    with pytest.raises(ValueError):
        film.film(**o)


def test_a_short_text_gets_few_chapters(film):
    many = {"title": "Two crews are enough", "question": "Why?", "chapters": [{"heading": f"The plain is {w}", "point": "a lot of ground", "quote": "Two crews look after 1,200 turbines", "mood": "explain"}
                                                                             for w in ("large", "flat", "windy", "dry", "green", "quiet")]}
    _, _, d = film.film(_producer(plan=many))
    assert (d / "narration-long.md").read_text().count("## SLIDE") == 2  # the text has about a hundred words


def test_slide_numbers_are_not_taken_for_numbers_of_the_text(film):
    job, _, d = film.film()
    out = film.steps(job)["check video"].output
    assert "## SLIDE 2" in (d / "narration-long.md").read_text() and not [p for p in out["report"]["problems"] if p["kind"] == "number"]
    assert "SLIDE" not in "".join(out["draft"]["parts"])


def test_a_chapter_that_repeats_an_earlier_one_is_refused(film):
    same = {"lines": [{"say": "Two crews look after it all, and they talk every morning."}] * 9, "show": "a table", "show_kind": "picture"}
    job, status, _ = film.film(_producer(lines=same))
    assert status == "failed" and "said in an earlier chapter" in film.job(job).error


@pytest.mark.parametrize("line, same", [("After an incident the first question is whether the list was touched.", True), ("After an incident, the first question is whether that list was touched.", True),
                                        ("After an incident the team calls the harbour and waits for the boat.", False), ("It was touched.", False)])
def test_what_counts_as_a_repetition(line, same):
    assert bool(P.repeated([P.Line(say=line)], ["After an incident the first question is whether the list was touched."])) == same
