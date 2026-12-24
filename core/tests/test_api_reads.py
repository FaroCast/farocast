"""Bluesky and Mastodon numbers and replies land in the metrics ledger and the comments inbox like the others.

No network: the HTTP call of each adapter is replaced. Run: python -m pytest core/tests
"""
from __future__ import annotations

import pathlib
import sys
import tempfile

import pytest

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-reads-test-"))
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared"), str(ROOT / "core" / "tests")]

from platform_api import bluesky, mastodon  # noqa: E402
from test_platform_api import _bsky_fake, _masto_fake  # noqa: E402

BSKY = "https://bsky.app/profile/alex.bsky.social/post/3k1"
MASTO = "https://mastodon.social/@alex/100"


@pytest.fixture()
def A(monkeypatch):
    monkeypatch.setenv("FAROCAST_HOME", str(_TMP / "home"))
    monkeypatch.setenv("FAROCAST_CONFIG", str(_TMP / "config.yaml"))
    (_TMP / "config.yaml").write_text("notifications:\n  desktop: false\n")
    monkeypatch.setattr(bluesky, "call", _bsky_fake([]))
    monkeypatch.setattr(mastodon, "call", _masto_fake([]))
    from studio_api import app
    with app.db() as s:
        L = app.ledger
        if not s.query(L.Publication).filter_by(url=BSKY).first():
            s.add(L.Publication(platform="bluesky", url=BSKY, published_at=app.now()))
            s.add(L.Publication(platform="mastodon", url=MASTO, published_at=app.now()))
            s.commit()
    return app


def test_metrics_pass_reads_bluesky_and_mastodon_through_the_api(A):
    from studio_api import insights
    r = insights.refresh("test")
    assert r["bluesky"] == {"read": 1, "failed": 0, "path": "api"} and r["mastodon"] == {"read": 1, "failed": 0, "path": "api"}
    rows = {p["url"]: p for p in insights.posts_with_numbers()}
    assert rows[BSKY]["reactions"] == 12 and rows[BSKY]["reposts"] == 3 and rows[BSKY]["comments"] == 2
    assert rows[MASTO]["reactions"] == 7 and rows[MASTO]["comments"] == 2
    with A.db() as s:
        assert {sn.source for sn in s.query(A.ledger.MetricSnapshot).all()} == {"api"}


def test_comments_pass_fills_the_inbox(A):
    from studio_api import comments
    r = comments.refresh_comments("test", force=True)
    assert r["bluesky"]["comments"] == 2 and r["mastodon"]["comments"] == 2 and r["bluesky"]["opened"] == 0
    with A.db() as s:
        got = {(c.platform, c.text): c.status for c in s.query(A.ledger.Comment).all()}
    assert got[("bluesky", "Nice one")] == "replied"  # the owner answered it on Bluesky
    assert got[("mastodon", "Good point & well put")] == "replied" and got[("mastodon", "Thank you")] == "seen"
