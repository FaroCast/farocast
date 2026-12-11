"""Write: drafts keep to the number of posts asked for and always carry the article link."""
from __future__ import annotations

import pathlib
import sys
import tempfile

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-derive-test-"))
REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "core"), str(REPO / "shared")]


def test_draft_count_and_link(monkeypatch):
    monkeypatch.setenv("FAROCAST_HOME", str(_TMP / "home"))
    monkeypatch.setenv("FAROCAST_CONFIG", str(_TMP / "config.yaml"))
    (_TMP / "config.yaml").write_text("platforms: {mastodon: {enabled: true, base_url: 'https://example.social'}}\n")
    from fastapi.testclient import TestClient
    from studio_api import app as A
    from studio_api import writing as W
    c = TestClient(A.app)
    assert c.post("/api/setup/workspace", json={"path": str(_TMP / "w"), "sample": True}).status_code == 200
    assert [t["platform"] for t in c.get("/api/derive/targets").json()] == ["mastodon"]
    assert "local-first-writing" in [t["slug"] for t in c.get("/api/topics").json()]
    monkeypatch.setattr(W, "chat_json", lambda *a, **k: {"posts": ["First idea, no link.", "A second post nobody asked for."],
                                                         "_model": "test:model"})
    src = "local-first-writing/substack/posts/2026-11-20-local-first-writing.md"
    r = c.post("/api/derive", json={"source": src, "targets": ["mastodon"]}).json()["mastodon"]
    assert len(r["posts"]) == 1
    assert r["posts"][0]["text"].endswith(r["link"]) and r["link"].startswith("https://")
