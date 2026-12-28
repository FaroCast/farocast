"""Comment labels (sentiment, question, theme) by the comment_labels model job, their summary on the Audience tab,
and the writer profile from the posts on record. The model is a stand-in; nothing leaves this computer.

Run: python -m pytest core/tests/test_insights_audience.py
"""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import sys
import tempfile
import uuid
from types import SimpleNamespace as NS

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-audience-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[2] / p) for p in ("core", "shared")]

from fastapi.testclient import TestClient  # noqa: E402

from studio_api import app as App  # noqa: E402
from studio_api import insights as I  # noqa: E402


def test_labels_are_checked_before_they_are_kept():
    raw = {"labels": [{"n": 1, "sentiment": "Positive", "question": True, "theme": "  Wind   farm  crews "},
                      {"n": 2, "sentiment": "angry", "question": "yes"}, {"n": 9, "sentiment": "negative"}, {"n": "x"}]}
    got = I.clean_labels(raw, 2)
    assert got == {1: {"sentiment": "positive", "question": True, "theme": "wind farm crews"},
                   2: {"sentiment": "neutral", "question": False, "theme": ""}}
    assert I.clean_labels("not json", 2) == {} and I.clean_labels({"labels": None}, 2) == {}


def test_the_summary_counts_sentiment_and_lists_unanswered_questions():
    cms = [NS(id=uuid.uuid4(), text=t, status=st, author_name="A", platform="linkedin", url=None)
           for t, st in (("Great piece", "new"), ("How do you check this?", "new"), ("And this?", "replied"), ("Not labelled", "new"))]
    labels = {I._label_key(cms[0]): {"sentiment": "positive", "question": False, "theme": "praise"},
              I._label_key(cms[1]): {"sentiment": "neutral", "question": True, "theme": "method"},
              I._label_key(cms[2]): {"sentiment": "neutral", "question": True, "theme": "method"}}
    s = I.label_summary(cms, labels)
    assert s["labelled"] == 3 and s["sentiment"] == {"positive": 1, "neutral": 2, "negative": 0}
    assert s["themes"][0] == {"theme": "method", "comments": 2}
    assert [q["text"] for q in s["open_questions"]] == ["How do you check this?"]   # the answered one is not listed
    cms[0].text = "Great piece, edited"
    assert I.label_summary(cms, labels)["labelled"] == 2   # a changed text waits for a new label


def test_label_comments_once_with_the_local_job(monkeypatch):
    A = App
    L = A.ledger
    with A.db() as s:
        t = L.Topic(slug=f"t-{uuid.uuid4().hex[:6]}", title="t", status="published")
        s.add(t)
        s.flush()
        it = L.ContentItem(topic_id=t.id, platform="linkedin", kind="post", status="published", extra={})
        s.add(it)
        s.flush()
        p = L.Publication(content_item_id=it.id, platform="linkedin", url=f"https://example.org/{uuid.uuid4().hex}")
        s.add(p)
        s.flush()
        for n, text in enumerate(("Thanks, useful", "Where is the data from?", "")):
            s.add(L.Comment(publication_id=p.id, platform="linkedin", external_id=f"{uuid.uuid4().hex}-{n}", author_name="R",
                            text=text, status="new", first_seen_at=dt.datetime.now(dt.timezone.utc)))
        s.commit()
    calls = []

    users = []

    def model(job, system, user, cfg, **k):
        calls.append(job)
        users.append(user)
        n = user.count("\n") + 1
        return {"labels": [{"n": i + 1, "sentiment": "neutral", "question": "?" in line, "theme": "data"}
                           for i, line in enumerate(user.split("\n")[:n])]}
    monkeypatch.setattr(I, "chat_json", model)
    c = TestClient(A.app)
    r = c.post("/api/insights/audience/labels").json()
    assert r["labelled"] >= 2 and r["left"] == 0 and calls and set(calls) == {"comment_labels"}
    assert c.post("/api/insights/audience/labels").json()["labelled"] == 0   # labelled once
    with A.db() as s:
        s.add(L.Comment(publication_id=p.id, platform="linkedin", external_id=uuid.uuid4().hex, author_name="R", text="Late one",
                        status="new", first_seen_at=dt.datetime.now(dt.timezone.utc)))
        s.commit()
    assert c.post("/api/insights/audience/labels").json()["labelled"] == 1
    assert users[-1].endswith("Themes already in use: data") and "Themes already" not in users[0]   # one subject, one theme
    lab = c.get("/api/insights/audience").json()["labels"]
    assert lab["labelled"] >= 2 and any(q["text"] == "Where is the data from?" for q in lab["open_questions"])


def test_writer_profile_from_the_posts_on_record():
    rows = [{"platform": "linkedin", "published_at": "2026-11-01T09:00:00+00:00", "topic": "wind", "topic_title": "Wind",
             "title": "A", "url": "u1", "reactions": 10, "comments": 2, "reposts": 1, "impressions": 300, "read_at": "x"},
            {"platform": "linkedin", "published_at": "2026-11-05T09:00:00+00:00", "topic": "wind", "topic_title": "Wind",
             "title": "B", "url": "u2", "reactions": 40, "comments": 5, "reposts": 0, "impressions": 900, "read_at": "x"},
            {"platform": "x", "published_at": "2026-12-05T09:00:00+00:00", "topic": None, "title": "C", "url": "u3"}]
    w = I.writer_profile(rows)
    assert w["posts"] == 3 and w["first"] == "2026-11-01" and w["last"] == "2026-12-05"
    assert w["median_days_between"] == 17.0 and w["per_platform"] == {"linkedin": 2, "x": 1}
    assert w["per_month"] == {"2026-11": 2, "2026-12": 1} and w["topics"] == [{"topic": "wind", "title": "Wind", "posts": 2}]
    assert [b["title"] for b in w["best"]] == ["B", "A"]           # a post with no numbers is not ranked
    assert w["months"] == [{"month": "2026-11", "platform": "linkedin", "posts": 2, "engaged": 29.0, "impressions": 600.0}]
    assert I.writer_profile([])["posts"] == 0
    assert I._last_months({"2025-11": 2, "2026-02": 1}) == {"2025-11": 2, "2025-12": 0, "2026-01": 0, "2026-02": 1}
    assert len(I._last_months({"2020-01": 1, "2026-12": 3})) == 12
    same_day = [dict(r, published_at="2026-11-01T18:00:00+00:00") for r in rows[:1]]
    assert I.writer_profile(rows + same_day)["median_days_between"] == 17.0   # same-day posts are one publishing day
