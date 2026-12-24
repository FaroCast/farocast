"""docs/tutorials: one page per connection, served to Settings ("How to connect"), each naming its keys and never
holding a value. Every tutorial the Studio code links to exists, and every API platform's keys are named on its page.

Run: python -m pytest core/tests/test_tutorials.py
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from fastapi.testclient import TestClient  # noqa: E402

from studio_api import app as A  # noqa: E402

client = TestClient(A.app)
DOCS = ROOT / "docs" / "tutorials"
UI = ROOT / "ui" / "src"


def _platform_keys() -> dict:
    """PLATFORM_KEYS from ui/src/studio/platformKeys.ts: {platform: [key names]}."""
    src = (UI / "studio" / "platformKeys.ts").read_text(encoding="utf-8")
    body = re.search(r"PLATFORM_KEYS[^=]*=\s*\{(.*?)\n\};", src, re.S).group(1)
    out, cur = {}, None
    for line in body.splitlines():
        m = re.match(r"\s+(\w+): \[", line)
        if m:
            cur = m.group(1)
            out[cur] = []
        if cur:
            out[cur] += re.findall(r'\["([A-Z0-9_]+)"', line)
    return out


def _tutorial_map() -> dict:
    src = (UI / "app" / "studio" / "settings" / "page.tsx").read_text(encoding="utf-8")
    body = re.search(r"const TUTORIAL[^{]*\{([^}]*)\}", src, re.S).group(1)
    return dict(re.findall(r'(\w+): "([a-z0-9-]+)"', body))


def test_every_api_platform_has_a_tutorial_naming_its_keys():
    pages = {x["name"] for x in client.get("/api/tutorials").json()}
    tut = _tutorial_map()
    for platform, keys in _platform_keys().items():
        name = tut.get(platform)
        assert name in pages, platform
        text = client.get(f"/api/tutorials/{name}").json()["text"]
        for k in keys:
            assert k in text, (name, k)
    assert {"s3-and-spaces", "checks", "patreon", "bluesky", "mastodon"} <= pages


def test_links_in_the_code_point_at_pages_that_exist():
    code = "".join(p.read_text(encoding="utf-8") for p in UI.rglob("*.tsx"))
    names = set(re.findall(r'HowToConnect name="([a-z0-9-]+)"', code)) | set(_tutorial_map().values())
    names |= set(re.findall(r"docs/tutorials/([a-z0-9-]+)\.md", (ROOT / "config" / "defaults.yaml").read_text()))
    names |= set(re.findall(r'"tutorial": "([a-z0-9-]+)"', "".join(p.read_text() for p in (ROOT / "core" / "studio_api").glob("*.py"))))
    assert names and all((DOCS / f"{n}.md").is_file() for n in names), sorted(n for n in names if not (DOCS / f"{n}.md").is_file())
    index = (DOCS / "README.md").read_text(encoding="utf-8")
    assert all(f"({f.name})" in index for f in DOCS.glob("*.md") if f.name != "README.md")


def test_no_key_value_in_any_page_and_bad_names_are_refused():
    for f in DOCS.glob("*.md"):
        for line in f.read_text(encoding="utf-8").splitlines():
            assert not re.search(r"\b[A-Z][A-Z0-9_]{5,}=\S", line), (f.name, line)
    assert client.get("/api/tutorials/..%2Fplatforms").status_code in (400, 404)
    assert client.get("/api/tutorials/nope").status_code == 404
    r = client.get("/api/tutorials/bluesky").json()
    assert r["title"] == "Connect Bluesky" and r["path"] == "docs/tutorials/bluesky.md"
