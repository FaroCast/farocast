"""LinkedIn page: a company or showcase page as a place to post, apart from the personal feed and the newsletter. It is
offered only once the workspace names the page, and it is posted by hand (posting as a page through LinkedIn's API needs
its Community Management approval).

Run: python -m pytest core/tests/test_linkedin_page.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-linkedin-page-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
    (_TMP / "local.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "core"))

from studio_api import app as A  # noqa: E402
from studio_api import writing  # noqa: E402

PAGE = {"name": "Example", "page_url": "https://www.linkedin.com/company/example-page/",
        "admin_url": "https://www.linkedin.com/company/123/admin/"}


BASE = A.cfg()


def _cfg(page=None, extras=None):
    c = BASE
    ws = {"accounts": {"linkedin_page": page} if page is not None else {}}
    if extras is not None:
        ws["publishing"] = {"day0_extra_posts": extras}
    return {**c, "workspace_settings": ws}


def test_without_the_page_it_is_not_offered_and_not_an_error():
    c = _cfg()
    assert not A.offered("linkedin_page", c)
    d = A.destination("linkedin_page", c)
    assert d["url"] is None and d["label"] == "your LinkedIn page account"
    assert A.offered("x", c) and A.offered("linkedin", c)  # other platforms need nothing


def test_empty_fields_do_not_count_as_set_up():
    assert not A.offered("linkedin_page", _cfg({"name": "Example", "page_url": "", "admin_url": " "}))


def test_with_the_page_set_destination_names_it_and_opens_the_admin_view():
    c = _cfg(PAGE)
    assert A.offered("linkedin_page", c)
    assert A.destination("linkedin_page", c) == {"label": "Example LinkedIn page", "url": PAGE["page_url"],
                                                 "open_url": PAGE["admin_url"]}


def test_admin_url_alone_is_enough():
    d = A.destination("linkedin_page", _cfg({"admin_url": PAGE["admin_url"]}))
    assert d == {"label": "your LinkedIn page", "url": PAGE["admin_url"], "open_url": PAGE["admin_url"]}


def test_capabilities_list_the_page_only_when_set(monkeypatch):
    monkeypatch.setattr(A.runner, "worker_tasks", lambda c: ["linkedin.post"])
    monkeypatch.setattr(A, "cfg", lambda: _cfg())
    assert "linkedin_page" not in A.capabilities()["platforms"]
    monkeypatch.setattr(A, "cfg", lambda: _cfg(PAGE))
    caps = A.capabilities()["platforms"]["linkedin_page"]
    assert caps["method"] == "manual" and caps["post"] is False and caps["char_limit"] == 3000
    assert caps["destination"]["label"] == "Example LinkedIn page"


def test_write_offers_a_page_post_only_when_set(monkeypatch):
    monkeypatch.setattr(A, "cfg", lambda: _cfg())
    assert "linkedin_page" not in [t["platform"] for t in writing.derive_targets()]
    monkeypatch.setattr(A, "cfg", lambda: _cfg(PAGE))
    assert "linkedin_page" in [t["platform"] for t in writing.derive_targets()]


def test_day0_extra_posts_take_the_page_linking_to_an_article_or_a_video():
    extras = [{"platform": "x", "links_to": "substack"}, {"platform": "linkedin_page", "links_to": "substack"},
              {"platform": "linkedin_page", "links_to": "medium"}, {"platform": "linkedin_page", "links_to": "youtube"}]
    got = A.day0_extras(_cfg(PAGE, extras))
    assert [(r["platform"], r["links_to"], r["link_key"]) for r in got] == [
        ("x", "substack", "substack_url"), ("linkedin_page", "substack", "substack_url"),
        ("linkedin_page", "medium", "medium_url"), ("linkedin_page", "youtube", "youtube_url")]
    # without the page set up, its entries are skipped, not an error
    assert [r["platform"] for r in A.day0_extras(_cfg(None, extras))] == ["x"]
    # the ledger's older shape ({platform, kind, link}) and junk entries
    assert A.day0_extras(_cfg(PAGE, [{"platform": "x", "kind": "post", "link": "substack"}, "junk", {"platform": "nope"}])) == [
        {"platform": "x", "links_to": "substack", "link_key": "substack_url"}]


def test_page_posts_are_short_posts_with_the_feed_limit():
    from content_lint import load_config
    c = A.cfg()
    assert load_config().char_limits["linkedin_page"] == 3000
    assert c["platforms"]["linkedin_page"]["char_limit"] == 3000
    assert "linkedin_page" not in load_config().long_form_platforms
    assert c["platforms"]["linkedin_page"]["images"] == c["platforms"]["linkedin"]["images"]


def test_page_folders_map_to_the_page(tmp_path):
    c = A.cfg()
    topic = tmp_path / "a-topic"
    for rel in ("linkedin/page/posts/a.md", "linkedin-page/posts/b.md", "linkedin/newsletter/posts/c.md",
                "linkedin/posts/d.md"):
        (topic / rel).parent.mkdir(parents=True, exist_ok=True)
        (topic / rel).write_text("---\ntitle: t\n---\n\nText.\n")
    got = {f.name: writing._platform_of(f, topic, c) for f in topic.glob("**/posts/*.md")}
    assert got == {"a.md": "linkedin_page", "b.md": "linkedin_page", "c.md": "linkedin_newsletter", "d.md": "linkedin"}


def test_settings_show_empty_page_fields_to_fill_in(monkeypatch, tmp_path):
    root = tmp_path / "ws"
    (root / ".farocast").mkdir(parents=True)
    (root / ".farocast" / "workspace.yaml").write_text("accounts:\n  x: {handle: someone}\n")
    monkeypatch.setattr(A, "workspace_root", lambda c=None: root)
    ws = A.get_settings()["workspace"]
    assert ws["accounts"]["linkedin_page"] == {"name": "", "page_url": "", "admin_url": ""}
    assert ws["accounts"]["x"] == {"handle": "someone"}
    # nothing is written by reading
    assert "linkedin_page" not in (root / ".farocast" / "workspace.yaml").read_text()
