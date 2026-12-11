"""A link recorded in an article's file counts as a copy on another platform only when it points at that platform.

Found 2026-12-10: LinkedIn newsletter files carry `canonical_url: <the Medium article>`, and Substack's URL keys include
canonical_url, so the Medium link was recorded as the project's Substack copy and the Substack reader asked medium.com
for its archive. Run: python -m pytest core/tests/test_library_links.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-links-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "core"))

from studio_api import app as A  # noqa: E402
from studio_api.library import mirror_links  # noqa: E402


def test_a_medium_canonical_link_is_not_a_substack_copy():
    posts = [{"platform": "linkedin_newsletter", "links": {"canonical_url": "https://example.medium.com/a-1"}}]
    assert all(p != "substack" for p, _u in mirror_links(posts, A.cfg()))


def test_a_substack_link_is_a_substack_copy():
    posts = [{"platform": "medium", "links": {"substack_url": "https://example.substack.com/p/a"}}]
    assert ("substack", "https://example.substack.com/p/a") in mirror_links(posts, A.cfg())


def test_the_same_link_with_a_slash_or_query_is_one_publication():
    """Found the same day: nine newsletter editions were recorded twice, once as `.../x-35j8f` from the file and once
    as `.../x-35j8f/` (or with a tracking query) from the platform list."""
    from studio_api.library import _record
    L = A.ledger
    with A.db() as s:
        topic = L.Topic(slug="links-test")
        s.add(topic)
        s.flush()
        item = L.ContentItem(topic_id=topic.id, platform="linkedin_newsletter", kind="newsletter", title="links-test", status="published")
        s.add(item)
        s.flush()
        ch: list = []
        _record(s, L, item, "linkedin_newsletter", "https://www.linkedin.com/pulse/x-alex-writer-35j8f", "2026-12-09", None, ch, "p")
        _record(s, L, item, "linkedin_newsletter", "https://www.linkedin.com/pulse/x-alex-writer-35j8f/", None, None, ch, "p")
        _record(s, L, item, "linkedin_newsletter", "https://www.linkedin.com/pulse/x-alex-writer-35j8f?trackingId=a%3D%3D", None, None, ch, "p")
        assert s.query(L.Publication).filter_by(content_item_id=item.id).count() == 1
        s.rollback()
