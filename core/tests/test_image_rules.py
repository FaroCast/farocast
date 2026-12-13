"""Image rules: the compose check warns when a post's images do not fit its platform, Write says what image a post
needs, and the platform starter pack copies into the workspace without replacing your own files. No model and no
network: chat_json is replaced and the images are made with Pillow."""
from __future__ import annotations

import pathlib
import sys
import tempfile

from PIL import Image

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-image-rules-test-"))
REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "core"), str(REPO / "shared")]


def _client(monkeypatch):
    monkeypatch.setenv("FAROCAST_HOME", str(_TMP / "home"))
    monkeypatch.setenv("FAROCAST_CONFIG", str(_TMP / "config.yaml"))
    if not (_TMP / "config.yaml").exists():  # the wizard below adds the workspace to this file; keep it
        (_TMP / "config.yaml").write_text("platforms: {mastodon: {enabled: true, base_url: 'https://example.social'}}\n")
    from fastapi.testclient import TestClient
    from studio_api import app as A
    c = TestClient(A.app)
    if not (_TMP / "w").exists():  # the sample workspace is made once for this file
        assert c.post("/api/setup/workspace", json={"path": str(_TMP / "w"), "sample": True}).status_code == 200
    return c, A


def _image_rules(r):
    return sorted(f["rule"] for f in r.json()["findings"] if f["rule"].startswith("image-"))


def test_compose_check_warns_about_images(monkeypatch):
    c, A = _client(monkeypatch)
    root = A.workspace_root()
    Image.new("RGB", (1080, 1350)).save(root / "good.jpg", "JPEG")
    Image.new("RGB", (600, 200)).save(root / "wide.png", "PNG")
    missing = c.post("/api/compose/check", json={"text": "A caption.", "platform": "instagram", "review": False})
    assert _image_rules(missing) == ["image-missing"] and missing.json()["findings"][-1]["severity"] == "warn"
    ok = c.post("/api/compose/check", json={"text": "A caption.", "platform": "instagram", "review": False,
                                            "images": [{"path": "good.jpg", "alt": "A wind farm at dusk."}]})
    assert _image_rules(ok) == []
    bad = c.post("/api/compose/check", json={"text": "A caption ![](wide.png)", "platform": "instagram", "review": False})
    assert _image_rules(bad) == ["image-alt", "image-aspect", "image-dimensions"]
    quiet = c.post("/api/compose/check", json={"text": "One line.", "platform": "x", "review": False})
    assert _image_rules(quiet) == []


def test_derive_states_the_image_a_post_needs(monkeypatch):
    c, _ = _client(monkeypatch)
    from studio_api import writing as W
    seen = {}

    def fake(job, system, user, cfg, **k):
        seen["system"] = system
        return {"posts": ["A post."], "image": {"type": "chart", "shows": "costs by month", "alt": "Costs fell.", "prompt": ""},
                "_model": "test:model"}
    monkeypatch.setattr(W, "chat_json", fake)
    src = "local-first-writing/substack/posts/2026-11-20-local-first-writing.md"
    r = c.post("/api/derive", json={"source": src, "targets": ["mastodon"]}).json()["mastodon"]
    assert "An image is optional on mastodon" in seen["system"] and "1,500 characters" in seen["system"]
    assert r["image"]["required"] == "optional" and r["image"]["type"] == "chart" and r["image"]["alt"] == "Costs fell."


def test_platform_pack_installs_without_overwriting(monkeypatch):
    c, A = _client(monkeypatch)
    assert "platforms" in c.get("/api/rules/packs").json()["packs"]
    rules = {f["name"]: f["text"] for f in c.get("/api/rules").json()["files"]}
    r = c.post("/api/rules/install-pack", json={"pack": "platforms"}).json()
    assert "images.md" in r["copied"] or "images.md" in r["skipped"]
    after = {f["name"]: f["text"] for f in c.get("/api/rules").json()["files"]}
    assert all(after[n] == t for n, t in rules.items())  # nothing you had was changed
    assert "platform-x.md" in after
    again = c.post("/api/rules/install-pack", json={"pack": "platforms"}).json()
    assert again["copied"] == []
    assert c.post("/api/rules/install-pack", json={"pack": "../secrets"}).status_code == 404
