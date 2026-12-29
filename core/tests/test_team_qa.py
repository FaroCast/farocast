"""QA: what code finds, what it repairs, and what it may not do.

Run: python -m pytest core/tests/test_team_qa.py
"""
from __future__ import annotations

import pytest

from content_lint.lint import LintConfig
from team import qa
from team.contracts import Draft

L = LintConfig(banned_phrases=["synergy"], forbid_em_dash=True, char_limits={"x": 280, "linkedin": 3000}, require_link={"linkedin": True, "x": True})
SRC = "The farm has 1,200 turbines and grew by 3.50 percent in 2024. Two crews work there. See https://example.org/a."
LINK = "https://example.org/article"


def _kinds(d, src=SRC, **k):
    return [(p.kind, p.what) for p in qa.check(d, src, L, **k)]


def test_a_good_post_is_clean():
    assert _kinds(Draft(platform="linkedin", parts=[f"The farm has 1200 turbines and 2 crews. It grew by 3.5 percent in 2024.\n\n{LINK}"], link=LINK)) == []


@pytest.mark.parametrize("text, kind", [
    (f"The farm has 1,300 turbines.\n\n{LINK}", "number"),
    (f"It grew by 35 percent.\n\n{LINK}", "number"),
    ("The farm grew.", "link"),
    (f"The farm grew, see https://elsewhere.example/x and {LINK}", "link"),
    (f"The farm [CHECK: how many] grew.\n\n{LINK}", "citation"),
    (f"It is a synergy.\n\n{LINK}", "rule"),
    (f"The farm grew \u2014 fast.\n\n{LINK}", "rule"),
    (f"After my surgery the farm grew.\n\n{LINK}", "private"),
])
def test_code_finds(text, kind):
    found = qa.check(Draft(platform="linkedin", parts=[text], link=LINK), SRC, L, private_words={"health": ["my surgery"]})
    assert [p for p in found if p.kind == kind and p.serious], found


def test_numbers_in_links_lists_and_citations_do_not_count():
    assert qa.invented_numbers("1. One\n2. Two\n\nSee https://x.org/99 and [7]. In 2024.", SRC) == []
    assert qa.invented_numbers("It took 14 days", "fourteen") == ["14"]
    assert qa.invented_numbers("v2 and 3D and 50-year", SRC) == []


def test_a_small_count_asks_for_a_look_only():
    p = qa.check(Draft(platform="linkedin", parts=[f"There are 3 reasons.\n\n{LINK}"], link=LINK), SRC, L)
    assert [(x.kind, x.serious) for x in p] == [("number", False)]


def test_a_thread_needs_its_link_once():
    ok = Draft(platform="x", parts=["The farm has two crews.", f"It grew in 2024. {LINK}"], link=LINK)
    assert _kinds(ok) == []
    assert ("link", "the link to the article is missing") in _kinds(ok.model_copy(update={"parts": ["One.", "Two."]}))
    long = _kinds(ok.model_copy(update={"parts": ["word " * 80, f"Two. {LINK}"]}))
    assert [k for k, _ in long] == ["length"]


def test_an_article_needs_sources_that_exist():
    a = Draft(platform="substack", parts=["## A\n\nA claim [1] and another [9].\n\n## References\n\n1. X"])
    assert _kinds(a, source_count=2) == [("citation", "source [9] does not exist")]
    assert ("citation", "the article names no source") in _kinds(Draft(platform="substack", parts=["A claim."]), source_count=2)
    assert ("citation", "the list of references is missing") in _kinds(Draft(platform="substack", parts=["A claim [1]."]), source_count=2)


def test_repairs_change_characters_and_never_words():
    d = Draft(platform="linkedin", parts=["The farm \U0001F600 grew from 2020 \u2013 2024.  \n\n\n\nIt\u00a0is big \u2014 really."])
    new, fixes = qa.repair(d, strip_emojis=True)
    assert new.parts == ["The farm grew from 2020-2024.\n\nIt is big \u2014 really."]
    import re
    words = lambda t: re.findall(r"\w+", t)
    assert words(new.text) == words(d.text) and len(fixes) == 4
    assert qa.repair(new, strip_emojis=True)[1] == []
    assert "\U0001F600" in qa.repair(d)[0].text  # emojis stay unless you ask for them to go


def test_model_findings_need_a_real_quote():
    d = Draft(platform="linkedin", parts=["The farm grew by a lot last year."])
    raw = [{"quote": "farm grew by a lot", "what": "not in the source", "kind": "unsupported", "serious": True},
           {"quote": "never said this", "what": "bad"}, {"quote": "The farm grew", "what": "dull", "kind": "voice", "serious": True}, "junk", {"quote": "The farm grew"}]
    got, dropped = qa.keep_real(raw, d)
    assert [(p.kind, p.serious) for p in got] == [("unsupported", True), ("voice", False)] and dropped == 3


def test_verdicts():
    d = Draft(platform="linkedin", parts=["x"], written_by="linkedin")
    assert qa.report(d, [], [], model_read=True).verdict == "clean"
    assert qa.report(d, [], [], model_read=False).verdict == "look"
    r = qa.report(d.model_copy(update={"written_by": "qa"}), [], [], model_read=True)
    assert r.verdict == "look" and "cannot pass it" in r.note


def test_a_claim_in_the_sources_own_words_is_a_look_not_a_stop():
    # a non-breaking hyphen read as a changed name, and a range the article states read as unsupported
    d = Draft(platform="x", parts=["GPT\u2011OSS 120B went from 4.4\u202f% to 50.4\u202f% in one run."])
    source = "With GPT-OSS 120B the score went from 4.4 % to 50.4 % after the loop."
    raw = [{"quote": "GPT\u2011OSS 120B", "what": "the model name is changed", "kind": "unsupported", "serious": True},
           {"quote": "from 4.4 % to 50.4 %", "what": "not in the source", "kind": "unsupported", "serious": True},
           {"quote": "in one run", "what": "the article never says one run", "kind": "unsupported", "serious": True}]
    got, dropped = qa.keep_real(raw, d, source)
    assert dropped == 0 and [p.serious for p in got] == [False, False, True]
    assert "source has these same words" in got[0].what
    new, _ = qa.repair(d)
    assert new.parts == ["GPT-OSS 120B went from 4.4 % to 50.4 % in one run."]


def test_no_link_yet_is_a_look_not_a_stop():
    # the writer is told "not published yet; write no link", so a post without one must not be stopped
    got = qa.check(Draft(platform="linkedin", parts=["The farm has two crews."]), SRC, L)
    assert [(p.kind, p.serious) for p in got] == [("link", False)]


def test_a_link_placeholder_is_caught_but_a_markdown_link_is_not():
    from team.qa import _PLACE
    assert _PLACE.search("Read it here: [SUBSTACK LINK]") and not _PLACE.search("the [link](https://example.org)")
