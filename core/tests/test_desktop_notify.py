"""Desktop pop-ups: one switch, off by default; when on, only warnings, errors and public writes."""
from agent import activity


def _run(monkeypatch, tmp_path, settings, events):
    shown = []
    monkeypatch.setattr(activity, "_settings", lambda: settings)
    monkeypatch.setattr(activity, "log_path", lambda: tmp_path / "activity.jsonl")
    monkeypatch.setattr(activity, "desktop", lambda title, body="", level="info": shown.append(title) or True)
    for kind, level in events:
        activity.emit(kind, kind, level=level, source="scheduler")
    return shown


EVENTS = [("scheduler.start", "info"), ("metrics.done", "info"), ("metrics.done", "warn"),
          ("publish.step", "info"), ("publish.finished", "info"), ("x.reply", "info"), ("publish.failed", "error")]


def test_off_by_default(monkeypatch, tmp_path):
    assert _run(monkeypatch, tmp_path, {}, EVENTS) == []


def test_on_shows_only_what_needs_the_writer(monkeypatch, tmp_path):
    shown = _run(monkeypatch, tmp_path, {"notifications": {"desktop": True}}, EVENTS)
    assert shown == ["metrics.done", "publish.finished", "x.reply", "publish.failed"]
