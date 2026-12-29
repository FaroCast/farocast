"""Best Performing on Home: the posts with most impressions in the period picked there (core/studio_api/hub.py).
No network, no browser, no model.

Run: python -m pytest core/tests/test_home_best.py
"""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import sys
import tempfile

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-home-best-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "config.yaml")
    (_TMP / "config.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

from fastapi.testclient import TestClient  # noqa: E402

from studio_api import app as A, hub, insights  # noqa: E402

NOW = dt.datetime(2026, 12, 29, 12, tzinfo=dt.timezone.utc)


def _row(url, days_ago, impressions):
    return {"url": url, "platform": "linkedin", "title": url, "impressions": impressions,
            "published_at": (NOW - dt.timedelta(days=days_ago)).isoformat()}


ROWS = [_row("a", 3, 50), _row("b", 20, 900), _row("c", 100, 5000), _row("d", 2, None), _row("e", 1, 10),
        {"url": "f", "platform": "x", "impressions": 99, "published_at": None}]


def test_best_posts_keeps_the_period_and_the_order():
    assert [r["url"] for r in hub.best_posts(ROWS, NOW, 7)] == ["a", "e"]
    assert [r["url"] for r in hub.best_posts(ROWS, NOW, 30)] == ["b", "a", "e"]
    assert [r["url"] for r in hub.best_posts(ROWS, NOW, 180)] == ["c", "b", "a", "e"]
    assert [r["url"] for r in hub.best_posts(ROWS, NOW, 180, n=2)] == ["c", "b"]


def test_best_endpoint_takes_the_period(monkeypatch):
    monkeypatch.setattr(insights, "posts_with_numbers", lambda: ROWS)
    monkeypatch.setattr(A, "now", lambda: NOW)
    c = TestClient(A.app)
    got = c.get("/api/home/best", params={"days": 7}).json()
    assert got["days"] == 7 and [r["url"] for r in got["posts"]] == ["a", "e"]
    assert [r["url"] for r in c.get("/api/home/best", params={"days": 365}).json()["posts"]] == ["c", "b", "a", "e"]
    assert c.get("/api/home/best", params={"days": 0}).json()["days"] == 1
