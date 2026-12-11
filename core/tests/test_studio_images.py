"""Tests for Studio > Images (core/studio_api/images.py). No network: every HTTP call goes through
images._http, which these tests replace, and the browser worker is replaced too.

Run: python -m pytest core/tests/test_studio_images.py
"""
from __future__ import annotations

import base64
import io
import json
import os
import pathlib
import sys
import tempfile
import time

import pytest

# Settings for a throwaway install, set before the app is imported: its own data folder and content folder.
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="cf-images-test-"))
WS = _TMP / "ws"
os.environ["FAROCAST_HOME"] = str(_TMP / "home")
os.environ["FAROCAST_CONFIG"] = str(_TMP / "local.yaml")
(_TMP / "local.yaml").write_text(f'workspace:\n  root: "{WS}"\n')
for k in ("REPLICATE_API_TOKEN", "OPENAI_API_KEY", "OPENROUTER_API_KEY"):
    os.environ.pop(k, None)

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core"))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from studio_api import app as A  # noqa: E402
from studio_api import images as I  # noqa: E402

client = TestClient(A.app)


def png(w=64, h=48, color=(20, 120, 110)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "PNG")
    return b.getvalue()


def jpg(w=40, h=40) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (w, h), (200, 10, 10)).save(b, "JPEG")
    return b.getvalue()


@pytest.fixture(autouse=True)
def keys_not_from_shell(monkeypatch):
    """Keys set in a test stand for keys saved in Settings > Keys, whatever the shell running pytest exports."""
    import cf_config
    monkeypatch.setattr(cf_config, "_PROCESS_ENV", set(cf_config._PROCESS_ENV) - {"REPLICATE_API_TOKEN", "OPENAI_API_KEY", "OPENROUTER_API_KEY"})


@pytest.fixture(autouse=True)
def workspace(monkeypatch):
    """A fresh content folder per test: two projects, one with a platform folder and an outline."""
    import shutil
    if WS.exists():
        shutil.rmtree(WS)
    home = pathlib.Path(os.environ["FAROCAST_HOME"])
    for sub in ("images",):
        shutil.rmtree(home / sub, ignore_errors=True)
    (WS / "alpha-topic" / "medium" / "posts").mkdir(parents=True)
    (WS / "alpha-topic" / "medium" / "posts" / "2026-12-01-alpha.md").write_text("# Alpha\n\nText.\n")
    (WS / "alpha-topic" / "outline-alpha-topic.md").write_text("# Alpha topic\n")
    (WS / "beta-topic" / "twitter" / "images").mkdir(parents=True)
    (WS / "beta-topic" / "twitter" / "images" / "old.png").write_bytes(png())
    (WS / "references").mkdir()
    I._JOBS.clear()
    A.files._PROJECTS["at"] = 0.0  # project titles are cached for a minute
    monkeypatch.setattr(I, "_worker_tasks", lambda c: None)  # no browser worker in tests
    yield


class FakeHTTP:
    """Stands in for images._http: answers by (method, url prefix) and records every request."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, method, url, headers=None, body=None, timeout=60, max_bytes=None):
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "body": body})
        for (m, prefix), ans in self.routes.items():
            if m == method and url.startswith(prefix):
                ans = ans(url, body) if callable(ans) else ans
                status, data = ans
                if isinstance(data, (dict, list)):
                    return status, {"content-type": "application/json"}, json.dumps(data).encode()
                return status, {"content-type": "image/png"}, data
        raise AssertionError(f"unexpected request {method} {url}")


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setattr(I, "_public_url_ok", lambda url: True)


def wait_job(job_id, timeout=10):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/images/jobs/{job_id}").json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def sidecar(rel: str) -> dict:
    return json.loads((WS / (rel + ".json")).read_text())


# ---------- destinations and uploads ----------

def test_destinations_lists_projects_and_platform_folders():
    r = client.get("/api/images/destinations").json()
    slugs = [p["slug"] for p in r["projects"]]
    assert set(slugs) == {"alpha-topic", "beta-topic"}  # references/ is not a project
    alpha = next(p for p in r["projects"] if p["slug"] == "alpha-topic")
    folders = {f["folder"]: f for f in alpha["platforms"]}
    assert folders["medium"]["exists"] is True
    assert "twitter" in folders and folders["twitter"]["exists"] is False  # offered, created on first save
    beta = next(p for p in r["projects"] if p["slug"] == "beta-topic")
    assert {f["folder"]: f for f in beta["platforms"]}["twitter"]["platform"] == "x"
    assert r["unfiled_dir"].endswith("images/unfiled")


def test_upload_to_project_platform_numbers_files_and_writes_provenance():
    files = [("files", ("My Photo.png", png(), "image/png")), ("files", ("second.jpg", jpg(), "image/jpeg"))]
    r = client.post("/api/images/upload", files=files, data={"dest_kind": "project", "project": "alpha-topic", "platform": "medium"})
    assert r.status_code == 200, r.text
    saved = r.json()["saved"]
    assert [s["path"] for s in saved] == ["alpha-topic/medium/images/alpha-topic-01.png",
                                          "alpha-topic/medium/images/alpha-topic-02.jpg"]
    assert saved[0]["label"].endswith("medium images")
    side = sidecar(saved[0]["path"])
    assert side["kind"] == "uploaded" and side["original_name"] == "My Photo.png"
    assert side["width"] == 64 and side["destination"] == {"kind": "project", "project": "alpha-topic", "platform": "medium"}
    # the next save takes the next free number, never overwriting
    r2 = client.post("/api/images/upload", files=[("files", ("x.png", png(), "image/png"))],
                     data={"dest_kind": "project", "project": "alpha-topic", "platform": "medium"})
    assert r2.json()["saved"][0]["path"].endswith("alpha-topic-03.png")
    events = client.get("/api/audit?limit=10").json()
    assert any(e["action"] == "image_saved" and e["after"]["path"].endswith("alpha-topic-03.png") for e in events)


def test_upload_to_shared_and_unfiled():
    r = client.post("/api/images/upload", files=[("files", ("a.png", png(), "image/png"))],
                    data={"dest_kind": "shared", "project": "alpha-topic"})
    assert r.json()["saved"][0]["path"] == "alpha-topic/shared-assets/images/alpha-topic-01.png"
    r = client.post("/api/images/upload", files=[("files", ("Lighthouse at dusk.png", png(), "image/png"))],
                    data={"dest_kind": "unfiled"})
    s = r.json()["saved"][0]
    assert s["where"] == "unfiled" and s["name"] == "lighthouse-at-dusk-01.png"
    assert pathlib.Path(s["path"]).parent == pathlib.Path(os.environ["FAROCAST_HOME"]) / "images" / "unfiled"
    got = client.get(s["src"])
    assert got.status_code == 200 and got.content[:4] == b"\x89PNG"
    assert client.get(s["thumb"]).status_code == 200


def test_upload_refuses_bad_destinations_and_non_images():
    up = [("files", ("a.png", png(), "image/png"))]
    assert client.post("/api/images/upload", files=up, data={"dest_kind": "project", "project": "nope", "platform": "medium"}).status_code == 404
    assert client.post("/api/images/upload", files=up, data={"dest_kind": "project", "project": "alpha-topic", "platform": "../../etc"}).status_code == 400
    assert client.post("/api/images/upload", files=up, data={"dest_kind": "project", "project": "alpha-topic", "platform": "references"}).status_code == 400
    assert client.post("/api/images/upload", files=up, data={"dest_kind": "somewhere"}).status_code == 400
    bad = client.post("/api/images/upload", files=[("files", ("evil.png", b"<script>", "image/png"))], data={"dest_kind": "unfiled"})
    assert bad.status_code == 400 and "not an image" in bad.text
    assert not list((WS / "alpha-topic").rglob("*.png"))


def test_unfiled_and_cache_files_refuse_traversal():
    assert client.get("/api/images/unfiled/..%2F..%2Fsecrets.env").status_code in (400, 404)
    assert client.get("/api/images/unfiled/.hidden.png").status_code == 400
    assert client.get("/api/images/cache/notajob/01.png").status_code == 400


# ---------- generation ----------

def test_providers_report_missing_keys_without_values(monkeypatch):
    r = client.get("/api/images/providers").json()
    rep = next(p for p in r["providers"] if p["id"] == "replicate")
    assert rep["ready"] is False and "REPLICATE_API_TOKEN" in rep["why"]
    assert next(p for p in r["providers"] if p["id"] == "chrome")["ready"] is False
    assert {s["id"] for s in r["sizes"]} >= {"square", "landscape"}
    assert {s["id"] for s in r["sources"] if s["default"]} == {"openverse", "wikimedia"}
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token-value")
    r = client.get("/api/images/providers").json()
    assert next(p for p in r["providers"] if p["id"] == "replicate")["ready"] is True
    assert "test-token-value" not in json.dumps(r)


def test_a_key_only_from_the_shell_is_refused(monkeypatch):
    import cf_config
    monkeypatch.setenv("REPLICATE_API_TOKEN", "shell-token")
    monkeypatch.setattr(cf_config, "_PROCESS_ENV", set(cf_config._PROCESS_ENV) | {"REPLICATE_API_TOKEN"})
    rep = next(p for p in client.get("/api/images/providers").json()["providers"] if p["id"] == "replicate")
    assert rep["ready"] is False and "shell" in rep["why"]
    r = client.post("/api/images/generate", json={"prompt": "a lighthouse", "provider": "replicate"})
    assert r.status_code == 400 and "shell" in r.text


def test_a_shell_key_is_used_once_allowed(monkeypatch):
    import cf_config
    monkeypatch.setenv("REPLICATE_API_TOKEN", "shell-token")
    monkeypatch.setattr(cf_config, "_PROCESS_ENV", set(cf_config._PROCESS_ENV) | {"REPLICATE_API_TOKEN"})
    r = client.put("/api/settings", json={"app": {"images": {"allow_shell_keys": True}}})
    assert r.status_code == 200, r.text
    try:
        d = client.get("/api/images/providers").json()
        rep = next(p for p in d["providers"] if p["id"] == "replicate")
        assert d["allow_shell_keys"] is True
        assert rep["ready"] is True and rep["shell_key"] == "REPLICATE_API_TOKEN"
    finally:
        client.put("/api/settings", json={"app": {"images": {"allow_shell_keys": False}}})
    rep = next(p for p in client.get("/api/images/providers").json()["providers"] if p["id"] == "replicate")
    assert rep["ready"] is False


def test_generate_without_key_is_refused():
    r = client.post("/api/images/generate", json={"prompt": "a lighthouse", "provider": "replicate"})
    assert r.status_code == 400 and "Settings > Keys" in r.text


def test_replicate_generate_then_save_to_project(monkeypatch, public):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "tok")
    img = png(96, 64)
    http = FakeHTTP({
        ("POST", "https://api.replicate.com/v1/models/black-forest-labs/flux-schnell/predictions"):
            (201, {"id": "p1", "status": "processing", "urls": {"get": "https://api.replicate.com/v1/predictions/p1"}}),
        ("GET", "https://api.replicate.com/v1/predictions/p1"):
            (200, {"id": "p1", "status": "succeeded", "output": ["https://replicate.delivery/x/out-0.png"]}),
        ("GET", "https://replicate.delivery/"): (200, img),
    })
    monkeypatch.setattr(I, "_http", http)
    r = client.post("/api/images/generate", json={"prompt": "A lighthouse at dusk", "provider": "replicate", "size": "wide"})
    assert r.status_code == 200, r.text
    j = wait_job(r.json()["job"])
    assert j["status"] == "done", j
    assert len(j["results"]) == 1 and j["results"][0]["width"] == 96
    sent = json.loads(http.calls[0]["body"])
    assert sent["input"]["aspect_ratio"] == "16:9" and sent["input"]["prompt"] == "A lighthouse at dusk"
    assert http.calls[0]["headers"]["authorization"] == "Bearer tok"
    assert "authorization" not in http.calls[-1]["headers"]  # the delivery host gets no key
    assert client.get(j["results"][0]["src"]).content == img
    s = client.post("/api/images/save", json={"job": j["id"], "name": j["results"][0]["name"],
                                              "dest": {"kind": "project", "project": "beta-topic", "platform": "twitter"}})
    assert s.status_code == 200, s.text
    path = s.json()["path"]
    assert path == "beta-topic/twitter/images/beta-topic-01.png"
    side = sidecar(path)
    assert side["kind"] == "generated" and side["prompt"] == "A lighthouse at dusk"
    assert side["provider"] == "replicate" and side["model"] == "black-forest-labs/flux-schnell" and side["size"] == "wide"


def test_replicate_failure_is_reported_on_the_job(monkeypatch, public):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "tok")
    monkeypatch.setattr(I, "_http", FakeHTTP({("POST", "https://api.replicate.com/"): (401, {"detail": "Invalid token"})}))
    j = wait_job(client.post("/api/images/generate", json={"prompt": "x"}).json()["job"])
    assert j["status"] == "failed" and "401" in j["error"] and "Invalid token" in j["error"]


def test_openai_generate(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    http = FakeHTTP({("POST", "https://api.openai.com/v1/images/generations"):
                     (200, {"data": [{"b64_json": base64.b64encode(png()).decode()}]})})
    monkeypatch.setattr(I, "_http", http)
    j = wait_job(client.post("/api/images/generate", json={"prompt": "p", "provider": "openai", "size": "portrait"}).json()["job"])
    assert j["status"] == "done" and j["model"] == "gpt-image-1"
    sent = json.loads(http.calls[0]["body"])
    assert sent["size"] == "1024x1536" and sent["model"] == "gpt-image-1"


def test_openrouter_generate(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test")
    data_url = "data:image/png;base64," + base64.b64encode(png()).decode()
    http = FakeHTTP({("POST", "https://openrouter.ai/api/v1/chat/completions"):
                     (200, {"choices": [{"message": {"content": "", "images": [{"type": "image_url", "image_url": {"url": data_url}}]}}]})})
    monkeypatch.setattr(I, "_http", http)
    j = wait_job(client.post("/api/images/generate", json={"prompt": "p", "provider": "openrouter"}).json()["job"])
    assert j["status"] == "done", j
    sent = json.loads(http.calls[0]["body"])
    assert sent["modalities"] == ["image", "text"] and sent["model"] == "google/gemini-2.5-flash-image"


@pytest.fixture()
def experimental():
    """Turn the browser image features on for one test (they are off by default)."""
    f = _TMP / "local.yaml"
    before = f.read_text()
    f.write_text(before + "experimental: {chatgpt_images: true, google_images: true}\n")
    yield
    f.write_text(before)


def test_browser_image_features_are_off_by_default():
    j = wait_job(client.post("/api/images/generate", json={"prompt": "a fox", "provider": "chrome", "size": "square"}).json()["job"])
    assert j["status"] == "failed" and "experimental" in json.dumps(j)


def test_chrome_generate_through_worker(monkeypatch, experimental):
    seen = {}

    def fake_worker(task, args, cfg=None, timeout=600):
        seen.update(task=task, args=args)
        out = pathlib.Path(args["out_dir"]) / "chatgpt-1.png"
        out.write_bytes(png())
        return {"ok": True, "result": {"files": [{"path": str(out), "how": "fetched"}], "chat_url": "https://chatgpt.com/c/1"}}
    import agent.runtime
    monkeypatch.setattr(agent.runtime, "worker", fake_worker)
    j = wait_job(client.post("/api/images/generate", json={"prompt": "a fox", "provider": "chrome", "size": "square"}).json()["job"])
    assert j["status"] == "done", j
    assert seen["task"] == "chatgpt.image" and seen["args"]["prompt"] == "Create an image with aspect ratio 1:1: a fox"
    assert j["results"][0]["chat_url"] == "https://chatgpt.com/c/1"


# ---------- search ----------

OPENVERSE = {"results": [{"id": "ov1", "title": "Lighthouse", "url": "https://live.staticflickr.com/1/a.jpg",
                          "thumbnail": "https://api.openverse.org/v1/images/ov1/thumb/", "foreign_landing_url": "https://flickr.com/p/1",
                          "creator": "Ana", "creator_url": "https://flickr.com/ana", "license": "by-sa", "license_version": "2.0",
                          "license_url": "https://creativecommons.org/licenses/by-sa/2.0/", "provider": "flickr", "width": 800, "height": 600}]}
COMMONS = {"query": {"pages": {"5": {"pageid": 5, "index": 1, "title": "File:Light house.jpg", "imageinfo": [{
    "url": "https://upload.wikimedia.org/a/Light_house.jpg", "thumburl": "https://upload.wikimedia.org/a/480px-Light_house.jpg",
    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Light_house.jpg", "width": 2000, "height": 1500,
    "extmetadata": {"LicenseShortName": {"value": "CC BY 4.0"}, "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0"},
                    "Artist": {"value": '<a href="//commons.wikimedia.org/wiki/User:Bo">Bo</a>'}}}]}}}}


def test_search_openverse_and_wikimedia(monkeypatch):
    http = FakeHTTP({("GET", "https://api.openverse.org/v1/images/"): (200, OPENVERSE),
                     ("GET", "https://commons.wikimedia.org/w/api.php"): (200, COMMONS)})
    monkeypatch.setattr(I, "_http", http)
    r = client.get("/api/images/search", params={"q": "lighthouse"}).json()
    assert r["errors"] == {} and r["counts"] == {"openverse": 1, "wikimedia": 1}
    ov, wm = r["items"]
    assert ov["licence"] == "CC BY-SA 2.0" and ov["page_url"] == "https://flickr.com/p/1" and ov["author"] == "Ana"
    assert wm["author"] == "Bo" and wm["licence"] == "CC BY 4.0" and wm["title"] == "Light house"
    assert wm["thumb_url"].endswith("480px-Light_house.jpg")
    assert all("user-agent" in c["headers"] for c in http.calls)


def test_search_one_source_failing_keeps_the_others(monkeypatch):
    monkeypatch.setattr(I, "_http", FakeHTTP({("GET", "https://api.openverse.org/"): (429, {"detail": "slow down"}),
                                              ("GET", "https://commons.wikimedia.org/"): (200, COMMONS)}))
    r = client.get("/api/images/search", params={"q": "x", "sources": "openverse,wikimedia"}).json()
    assert "429" in r["errors"]["openverse"] and len(r["items"]) == 1


def test_search_refuses_unknown_source():
    assert client.get("/api/images/search", params={"q": "x", "sources": "bing"}).status_code == 400


def test_google_search_through_worker_marks_licence_unknown(monkeypatch, experimental):
    def fake_worker(task, args, cfg=None, timeout=600):
        assert task == "google.images" and "udm=2" in args["url"] and "red+fox" in args["url"]
        return {"ok": True, "result": {"items": [{"thumb_url": "data:image/png;base64," + base64.b64encode(png()).decode(),
                                                  "page_url": "https://example.org/fox", "title": "Fox", "domain": "example.org"}]}}
    import agent.runtime
    monkeypatch.setattr(agent.runtime, "worker", fake_worker)
    r = client.get("/api/images/search", params={"q": "red fox", "sources": "google"}).json()
    it = r["items"][0]
    assert it["licence_known"] is False and it["note"] == "Licence unknown, check before use"
    s = client.post("/api/images/save", json={"found": it, "dest": {"kind": "unfiled"}})
    assert s.status_code == 200, s.text
    side = json.loads((pathlib.Path(s.json()["path"] + ".json")).read_text())
    assert side["kind"] == "found" and side["licence"] == "unknown" and side["note"].startswith("Licence unknown")
    assert side["page_url"] == "https://example.org/fox" and side["full_size"] is False


def test_save_found_image_with_licence(monkeypatch, public):
    monkeypatch.setattr(I, "_http", FakeHTTP({("GET", "https://live.staticflickr.com/"): (200, jpg())}))
    it = {"source": "openverse", "image_url": "https://live.staticflickr.com/1/a.jpg", "thumb_url": None,
          "page_url": "https://flickr.com/p/1", "title": "Lighthouse", "author": "Ana", "licence": "CC BY-SA 2.0",
          "licence_url": "https://creativecommons.org/licenses/by-sa/2.0/", "licence_known": True}
    s = client.post("/api/images/save", json={"found": it, "dest": {"kind": "shared", "project": "beta-topic"}})
    assert s.status_code == 200, s.text
    assert s.json()["path"] == "beta-topic/shared-assets/images/beta-topic-01.jpg"
    side = sidecar(s.json()["path"])
    assert side["licence"] == "CC BY-SA 2.0" and side["author"] == "Ana" and side["full_size"] is True and "retrieved" in side


def test_save_refuses_local_addresses():
    it = {"source": "openverse", "image_url": "http://127.0.0.1:8765/api/health", "licence_known": True}
    s = client.post("/api/images/save", json={"found": it, "dest": {"kind": "unfiled"}})
    assert s.status_code == 502 and "not a public web address" in s.text


def test_download_follows_redirects_only_to_checked_hosts(monkeypatch):
    checked = []
    monkeypatch.setattr(I, "_public_url_ok", lambda u: checked.append(u) or "evil" not in u)
    monkeypatch.setattr(I, "_http", lambda m, u, h=None, b=None, t=60, mb=None:
                        (302, {"location": "https://evil.example/x.png"}, b"") if "good" in u else (200, {}, png()))
    with pytest.raises(ValueError):
        I._download("https://good.example/a.png", A.cfg())
    assert checked == ["https://good.example/a.png", "https://evil.example/x.png"]


def test_file_an_unfiled_image_into_a_project(public, monkeypatch):
    monkeypatch.setattr(I, "_http", FakeHTTP({("GET", "https://img.example/"): (200, png())}))
    it = {"source": "openverse", "image_url": "https://img.example/a.png", "page_url": "https://p.example/a",
          "licence": "CC0 (public domain)", "licence_known": True, "title": "Harbour"}
    s = client.post("/api/images/save", json={"found": it, "dest": {"kind": "unfiled"}}).json()
    assert s["name"] == "harbour-01.png"
    r = client.post("/api/images/file", json={"name": s["name"], "dest": {"kind": "project", "project": "alpha-topic", "platform": "medium"}})
    assert r.status_code == 200, r.text
    assert r.json()["path"] == "alpha-topic/medium/images/alpha-topic-01.png"
    side = sidecar(r.json()["path"])
    assert side["kind"] == "found" and side["page_url"] == "https://p.example/a" and side["filed_from"] == "harbour-01.png"
    assert not pathlib.Path(s["path"]).exists() and not pathlib.Path(s["path"] + ".json").exists()
    assert client.post("/api/images/file", json={"name": "../x.png", "dest": {"kind": "shared", "project": "alpha-topic"}}).status_code == 400
    assert client.post("/api/images/file", json={"name": "gone.png", "dest": {"kind": "shared", "project": "alpha-topic"}}).status_code == 404


# ---------- collection ----------

def test_collection_lists_filters_and_counts(monkeypatch):
    (WS / ".claude" / "worktrees" / "copy" / "images").mkdir(parents=True)  # a hidden copy of the repo is not content
    (WS / ".claude" / "worktrees" / "copy" / "images" / "dup.png").write_bytes(png())
    client.post("/api/images/upload", files=[("files", ("a.png", png(), "image/png"))],
                data={"dest_kind": "project", "project": "alpha-topic", "platform": "medium"})
    time.sleep(0.02)
    client.post("/api/images/upload", files=[("files", ("b.png", png(), "image/png"))], data={"dest_kind": "unfiled"})
    r = client.get("/api/images/collection").json()
    assert r["all"] == 3 and r["total"] == 3
    assert r["items"][0]["where"] == "unfiled"  # newest first
    assert r["facets"]["source"]["uploaded"]["count"] == 2 and r["facets"]["source"]["other"]["count"] == 1
    assert r["facets"]["project"]["alpha-topic"]["label"]  # a title, for the filter panel
    assert r["facets"]["platform"]["twitter"]["platform"] == "x"
    one = client.get("/api/images/collection", params={"project": "alpha-topic"}).json()
    assert one["total"] == 1 and one["items"][0]["folder"] == "medium" and one["items"][0]["provenance"]["kind"] == "uploaded"
    assert client.get("/api/images/collection", params={"source": "other"}).json()["items"][0]["path"] == "beta-topic/twitter/images/old.png"
    assert client.get("/api/images/collection", params={"project": "unfiled"}).json()["total"] == 1
    both = client.get("/api/images/collection", params={"platform": "medium,unfiled"}).json()
    assert both["total"] == 2
    paged = client.get("/api/images/collection", params={"limit": 1, "offset": 1}).json()
    assert paged["total"] == 3 and len(paged["items"]) == 1
    # provenance files are not listed as images
    assert not any(i["name"].endswith(".json") for i in r["items"])


def test_collection_keeps_workspace_images_outside_projects_apart_from_unfiled():
    (WS / "references" / "chart.png").write_bytes(png())
    client.post("/api/images/upload", files=[("files", ("b.png", png(), "image/png"))], data={"dest_kind": "unfiled"})
    r = client.get("/api/images/collection").json()
    assert r["facets"]["project"]["_none"] == {"label": "Outside any project", "count": 1}
    assert r["facets"]["project"]["unfiled"]["count"] == 1
    only = client.get("/api/images/collection", params={"project": "_none"}).json()
    assert [i["path"] for i in only["items"]] == ["references/chart.png"]
