"""Numbers and comments of YouTube, Vimeo, Facebook, Instagram and TikTok posts read through their official APIs, the
path recorded on each snapshot, a platform without keys skipped quietly, `manual` reading nothing, and a missing
database column added (with a copy of the file first).

No network: each adapter's HTTP call is replaced. Run: python -m pytest core/tests/test_video_reads.py
"""
from __future__ import annotations

import pathlib
import sys
import tempfile

import pytest

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-video-reads-"))
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from platform_api import facebook, instagram, tiktok, vimeo, youtube  # noqa: E402
from platform_api._http import ApiError  # noqa: E402

YT = "https://www.youtube.com/watch?v=abcdefghijk"
VM = "https://vimeo.com/123456789"
TT = "https://www.tiktok.com/@example/video/7300000000000000001"
FB = "https://www.facebook.com/example/videos/1234567890"
IG = "https://www.instagram.com/reel/Cabc123/"


def _yt(seen):
    def call(method, url, body=None, token=None, **kw):
        seen.append(url)
        if "/channels" in url:
            return {"items": [{"id": "UCme", "snippet": {"title": "Example channel"}}]}
        if "/videos?" in url:
            return {"items": [{"id": "abcdefghijk", "statistics": {"viewCount": "120", "likeCount": "9", "commentCount": "2"}}]}
        if "/commentThreads" in url:
            return {"items": [{"snippet": {"totalReplyCount": 1, "topLevelComment": {"id": "c1", "snippet": {
                "authorDisplayName": "A viewer", "authorChannelId": {"value": "UCx"}, "textOriginal": "Good one"}}},
                "replies": {"comments": [{"id": "c1.r", "snippet": {"authorDisplayName": "Me", "authorChannelId": {"value": "UCme"},
                                                                   "textOriginal": "Thanks"}}]}}]}
        raise AssertionError(url)
    return call


def test_youtube_reads_views_and_threads(monkeypatch):
    seen = []
    monkeypatch.setattr(youtube, "call", _yt(seen))
    monkeypatch.setattr(youtube, "access_token", lambda: "tok")
    m = youtube.metrics([YT, "https://example.com/x"], {})
    assert m[YT] == {"views": 120, "reactions": 9, "comments": 2} and "error" in m["https://example.com/x"]
    c = youtube.comments([YT], {})[YT]
    assert c["count"] == 2 and [r["author_is_me"] for r in c["comments"]] == [False, True]
    assert c["comments"][1]["parent_external_id"] == "c1"
    assert youtube.video_id("https://youtu.be/abcdefghijk?t=3") == "abcdefghijk"


def test_vimeo_tiktok_facebook_instagram(monkeypatch):
    def vm(method, url, body=None, token=None, **kw):
        if "/me?" in url:
            return {"uri": "/users/1"}
        if url.endswith("/replies?per_page=100&fields=uri,text,created_on,user.name,user.link,user.uri,metadata.connections.replies.total"):
            return {"data": [{"uri": "/videos/123456789/comments/2", "text": "Thanks", "user": {"uri": "/users/1", "name": "Me"}}]}
        if "/comments?" in url:
            return {"total": 2, "data": [{"uri": "/videos/123456789/comments/1", "text": "Nice", "user": {"uri": "/users/9"},
                                          "metadata": {"connections": {"replies": {"total": 1}}}}]}
        return {"stats": {"plays": 40}, "metadata": {"connections": {"likes": {"total": 3}, "comments": {"total": 2}}}}
    monkeypatch.setattr(vimeo, "call", vm)
    monkeypatch.setattr(vimeo, "secret", lambda n: "tok")
    assert vimeo.metrics([VM], {})[VM] == {"views": 40, "reactions": 3, "comments": 2}
    vc = vimeo.comments([VM], {})[VM]
    assert vc["count"] == 2 and vc["comments"][1]["author_is_me"] and vc["comments"][1]["parent_external_id"] == "1"

    monkeypatch.setattr(tiktok, "secret", lambda n: "tok")
    monkeypatch.setattr(tiktok, "call", lambda m, u, b=None, token=None, **kw: {"data": {"videos": [
        {"id": 7300000000000000001, "view_count": 500, "like_count": 20, "comment_count": 4, "share_count": 1}]}, "error": {"code": "ok"}})
    assert tiktok.metrics([TT], {})[TT] == {"views": 500, "reactions": 20, "comments": 4, "shares": 1}
    assert not hasattr(tiktok, "comments")  # TikTok's API lists no comments for creators

    pc = {"page_id": "55", "api": {"post_insights": {}, "video_insights": {"views": "total_video_views", "impressions": "bogus"}}}
    monkeypatch.setattr(facebook, "secret", lambda n: "tok")

    def fb(method, url, body=None, token=None, **kw):
        if "/video_insights?" in url:
            raise ApiError("400 from graph.facebook.com: (#100) The value must be a valid insights metric")
        return {"reactions": {"summary": {"total_count": 6}}, "comments": {"summary": {"total_count": 1}}}
    monkeypatch.setattr(facebook, "call", fb)
    got = facebook.metrics([FB], pc)[FB]
    assert got["reactions"] == 6 and got["comments"] == 1 and "valid insights metric" in got["insights_error"]

    monkeypatch.setattr(instagram, "secret", lambda n: "tok")

    def ig(method, url, body=None, token=None, **kw):
        if "/media?" in url:
            return {"data": [{"id": "m1", "shortcode": "Cabc123", "like_count": 11, "comments_count": 1, "permalink": IG}]}
        if "/insights?" in url:
            return {"data": [{"name": "views", "values": [{"value": 300}]}, {"name": "reach", "total_value": {"value": 250}}]}
        if "fields=username" in url:
            return {"username": "example"}
        return {"data": [{"id": "k1", "text": "Great", "username": "someone", "replies": {"data": [{"id": "k2", "text": "Thank you", "username": "example"}]}}]}
    monkeypatch.setattr(instagram, "call", ig)
    pc = {"user_id": "17", "api": {"media_insights": {"views": "views", "reach": "reach"}}}
    assert instagram.metrics([IG], pc)[IG] == {"reactions": 11, "comments": 1, "media_type": None, "views": 300, "reach": 250}
    ic = instagram.comments([IG], pc)[IG]
    assert [r["author_is_me"] for r in ic["comments"]] == [False, True]


@pytest.fixture()
def A(monkeypatch):
    monkeypatch.setenv("FAROCAST_HOME", str(_TMP / "home"))
    monkeypatch.setenv("FAROCAST_CONFIG", str(_TMP / "config.yaml"))
    (_TMP / "config.yaml").write_text("notifications:\n  desktop: false\n")
    from studio_api import app
    with app.db() as s:
        L = app.ledger
        if not s.query(L.Publication).filter_by(url=YT).first():
            s.add(L.Publication(platform="youtube", url=YT, published_at=app.now()))
            s.add(L.Publication(platform="vimeo", url=VM, published_at=app.now()))
            s.commit()
    return app


def test_metrics_pass_records_the_path_and_skips_a_platform_without_keys(A, monkeypatch):
    from studio_api import insights
    monkeypatch.setattr(youtube, "call", _yt([]))
    monkeypatch.setattr(youtube, "access_token", lambda: "tok")
    monkeypatch.setattr(vimeo, "secret", lambda n: "")  # Vimeo not connected
    r = insights.refresh("test")
    assert r["youtube"] == {"read": 1, "failed": 0, "path": "api"}
    assert r["vimeo"]["connected"] is False and r["vimeo"]["failed"] == 0
    row = {p["url"]: p for p in insights.posts_with_numbers()}[YT]
    assert row["views"] == 120 and row["source"] == "api"
    cov = {b["platform"]: b for b in insights.coverage()}
    assert cov["youtube"]["method"] == "api" and cov["youtube"]["via"] == {"api": 1}


def test_manual_reads_nothing(A, monkeypatch):
    from studio_api import comments, insights
    real = A.cfg

    def cfg():
        c = real()
        return {**c, "metrics": {**c["metrics"], "read_method": {"youtube": "manual", "vimeo": "manual"}}}
    monkeypatch.setattr(A, "cfg", cfg)
    monkeypatch.setattr(youtube, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no call when manual")))
    r = insights.refresh("test")
    assert "youtube" not in r and "vimeo" not in r
    assert comments.refresh_comments("test", force=True)["youtube"]["path"] == "manual"


def test_a_missing_column_is_added_after_a_copy(tmp_path):
    import sqlite3

    from sqlalchemy import create_engine

    from db import ledger
    from db.migrate import add_missing_columns
    f = tmp_path / "old.db"
    eng = create_engine(f"sqlite:///{f}")
    ledger.Base.metadata.create_all(eng, tables=[ledger.Publication.__table__, ledger.MetricSnapshot.__table__])
    con = sqlite3.connect(f)
    con.execute("ALTER TABLE metric_snapshots DROP COLUMN views")  # a file from before the column existed
    con.commit()
    con.close()
    added = add_missing_columns(eng, [ledger.MetricSnapshot.__table__], tmp_path / "backups")
    assert "metric_snapshots.views" in added and list((tmp_path / "backups").iterdir())
    assert add_missing_columns(eng, [ledger.MetricSnapshot.__table__], tmp_path / "backups") == []
