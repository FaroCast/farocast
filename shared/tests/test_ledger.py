import csv
import pathlib

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from db import Base
from db.ledger import AuditEvent, ContentItem, Publication, PublishingSettings, ScheduleEntry, Topic
from db.ledger_io import export_all, import_calendar, import_catalogue


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    tables = [m.__table__ for m in (Topic, ContentItem, ScheduleEntry, Publication, AuditEvent, PublishingSettings)]
    from db.ledger import ContentStore, MetricSnapshot

    tables += [ContentStore.__table__, MetricSnapshot.__table__]
    Base.metadata.create_all(engine, tables=tables)
    with Session(engine) as s:
        yield s


def _content_folder(tmp_path: pathlib.Path) -> pathlib.Path:
    posts = tmp_path / "my-topic" / "medium" / "posts"
    posts.mkdir(parents=True)
    (posts / "2026-12-01-my-topic.md").write_text(
        "---\ntitle: My topic\nmedium_url: https://example.medium.com/my-topic-123\n---\nBody\n", encoding="utf-8")
    (tmp_path / "audit-catalogue-posts.csv").write_text(
        "Topic,Platform,Post Slug,Markdown Present,PDF Present,Images Present,Videos Present,URL Recorded in MD,"
        "Metadata Complete,AI Remarks,User Remarks\n"
        "my-topic,Medium,2026-12-01-my-topic,Yes,Yes,No,No,Yes,Yes,,\n"
        "my-topic,LinkedIn,2026-12-02-not-written,No,No,No,No,No,No,,\n"
        "my-topic,Pinterest,x,No,No,No,No,No,No,,\n", encoding="utf-8")
    return tmp_path


def test_catalogue_import_links_files_urls_and_is_idempotent(session, tmp_path):
    root = _content_folder(tmp_path)
    counts = import_catalogue(session, root)
    assert counts == {"rows": 3, "items": 2, "publications": 1, "unknown_platform": 1, "missing_file": 1}
    pub = session.execute(select(Publication)).scalar_one()
    assert pub.url == "https://example.medium.com/my-topic-123"
    items = {i.platform: i for i in session.execute(select(ContentItem)).scalars()}
    assert items["medium"].status == "published" and items["medium"].body_sha256
    assert items["linkedin"].status == "draft" and items["linkedin"].source_path is None
    again = import_catalogue(session, root)
    assert again["items"] == 0
    assert session.execute(select(AuditEvent)).scalars().all()


def test_calendar_import_and_csv_export_round_trip(session, tmp_path, monkeypatch):
    monkeypatch.setenv("FAROCAST_TIMEZONE", "Europe/Berlin")  # not the machine's own zone, so CI and laptops agree
    cal = tmp_path / "content-calendar.csv"
    cal.write_text("date,time_cet,platform,topic,post_file,link_target,status,live_url\n"
                   "2026-12-10,09:30,x,my-topic,,substack,planned,\n", encoding="utf-8")
    assert import_calendar(session, cal) == 1
    entry = session.execute(select(ScheduleEntry)).scalar_one()
    assert entry.scheduled_for.hour == 8  # 09:30 in Berlin in December is 08:30 UTC
    counts = export_all(session, tmp_path / "export")
    assert counts["schedule_entries"] == 1
    raw = (tmp_path / "export" / "schedule_entries.csv").read_bytes()
    assert b"\r\n" not in raw
    rows = list(csv.DictReader((tmp_path / "export" / "schedule_entries.csv").open()))
    assert rows[0]["platform"] == "x"


def test_publishing_settings_defaults_match_day_zero():
    PublishingSettings()  # builds without a database
    # Column defaults apply on insert; the callables carry the default day-0 set.
    default = PublishingSettings.__table__.c.day0_platforms.default.arg
    assert default(None) == ["substack", "medium", "linkedin_newsletter"]


def test_derivative_post_never_takes_the_article_url_as_its_own(session, tmp_path):
    """QA from the first real import (2026-12-09): a LinkedIn post's frontmatter lists substack_url
    before linkedin_post_url, and the importer recorded the Substack URL as the LinkedIn publication."""
    posts = tmp_path / "t" / "linkedin" / "posts"
    posts.mkdir(parents=True)
    (posts / "2026-12-05-p.md").write_text(
        "---\nsubstack_url: https://x.substack.com/p/a\nmedium_url: https://m.medium.com/a\n"
        "linkedin_post_url: https://www.linkedin.com/feed/update/urn:li:activity:1/\n---\n", encoding="utf-8")
    (posts / "2026-12-06-q.md").write_text("---\nsubstack_url: https://x.substack.com/p/a\n---\n", encoding="utf-8")
    (tmp_path / "audit-catalogue-posts.csv").write_text(
        "Topic,Platform,Post Slug,Markdown Present,PDF Present,Images Present,Videos Present,URL Recorded in MD,"
        "Metadata Complete,AI Remarks,User Remarks\n"
        "t,LinkedIn,2026-12-05-p,Yes,Yes,No,No,Yes,Yes,,\n"
        "t,LinkedIn,2026-12-06-q,Yes,Yes,No,No,Yes,Yes,,\n", encoding="utf-8")
    counts = import_catalogue(session, tmp_path)
    urls = [p.url for p in session.execute(select(Publication)).scalars()]
    assert urls == ["https://www.linkedin.com/feed/update/urn:li:activity:1/"]
    assert counts["publications"] == 1
