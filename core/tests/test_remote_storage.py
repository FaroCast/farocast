"""A workspace kept in a bucket or another folder: pull, Save locally, Update live. No network, no real bucket: S3 is
a fake client in memory, the folder backend uses a temporary folder.

Run: python -m pytest core/tests/test_remote_storage.py
"""
from __future__ import annotations

import builtins
import copy
import hashlib
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from fastapi.testclient import TestClient  # noqa: E402

from storage import remote as R  # noqa: E402
from studio_api import app as A  # noqa: E402
from studio_api import remote_storage as RS  # noqa: E402

client = TestClient(A.app)


class FakeS3:
    """The few boto3 S3 calls the backend makes, over a dict."""

    def __init__(self):
        self.objects = {}
        self.calls = []

    def _etag(self, b):
        return '"' + hashlib.md5(b).hexdigest() + '"'

    def list_objects_v2(self, Bucket, Prefix="", ContinuationToken=None):
        self.calls.append(("list", Prefix))
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        start = int(ContinuationToken or 0)
        page = keys[start:start + 2]  # small pages, so paging is tested
        return {"Contents": [{"Key": k, "Size": len(self.objects[k]), "ETag": self._etag(self.objects[k])} for k in page],
                "IsTruncated": start + 2 < len(keys), "NextContinuationToken": str(start + 2)}

    def get_object(self, Bucket, Key):
        import io
        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, Bucket, Key, Body, **kw):
        self.calls.append(("put", Key))
        self.objects[Key] = Body
        return {"ETag": self._etag(Body)}

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            e = Exception("not found")
            e.response = {"Error": {"Code": "404"}}
            raise e
        return {"ContentLength": len(self.objects[Key]), "ETag": self._etag(self.objects[Key])}


def test_s3_store_lists_reads_writes_under_its_prefix():
    fake = FakeS3()
    fake.objects = {"blog/a.md": b"A", "blog/img/x.png": b"P", "blog/b.md": b"B", "other/z.md": b"Z"}
    s = R.S3Store(bucket="b", prefix="blog", access_key="", secret_key="", client=fake)
    assert [e.key for e in s.list()] == ["a.md", "b.md", "img/x.png"]  # three pages of two, other/ left out
    assert s.read("a.md") == b"A"
    assert s.stat("missing.md") is None
    e = s.write("new/c.md", b"C")
    assert fake.objects["blog/new/c.md"] == b"C" and e.key == "new/c.md"
    with pytest.raises(R.RemoteError):
        s.read("../other/z.md")


def test_without_boto3_the_message_says_how_to_install(monkeypatch):
    real = builtins.__import__

    def no_boto(name, *a, **k):
        if name.startswith("boto3") or name.startswith("botocore"):
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_boto)
    with pytest.raises(R.RemoteError, match="pip install boto3"):
        R.S3Store(bucket="b", access_key="k", secret_key="s")


def test_missing_keys_are_named_without_values():
    with pytest.raises(R.RemoteError, match="key file"):
        R.open_store({"kind": "s3", "bucket": "b", "access_key_name": "S3_ACCESS_KEY_ID"}, {})


def test_folder_store_round_trip(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "a.md").write_text("hi")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "x").write_text("no")
    s = R.FolderStore(str(tmp_path))
    assert [e.key for e in s.list()] == ["p/a.md"]
    s.write("p/b.md", b"yo")
    assert s.stat("p/b.md").size == 2 and s.read("p/b.md") == b"yo"


@pytest.fixture
def remote(monkeypatch, tmp_path):
    """Remote storage on, the workspace is the pulled copy, the remote is a fake bucket."""
    cache = tmp_path / "copy"
    real = A.cfg()

    def cfg():
        c = copy.deepcopy(real)
        c["remote_storage"] = {**c["remote_storage"], "enabled": True, "kind": "s3", "bucket": "b", "cache_dir": str(cache)}
        c.setdefault("workspace", {})["root"] = str(cache)
        return c
    monkeypatch.setattr(A, "cfg", cfg)
    fake = FakeS3()
    fake.objects = {"topic/medium/posts/2026-12-01-a.md": b"---\ntitle: A\n---\n\nFirst draft.\n",
                    "topic/medium/posts/2026-11-01-live.md": b"---\ntitle: Live\nmedium_url: https://medium.com/@example/live-1\n---\n\nText.\n",
                    "topic/medium/images/a-01.png": b"\x89PNG fake",
                    "topic/secret.env": b"KEY=1", "topic/video.mp4": b"big"}
    monkeypatch.setattr(RS, "_STORE_FOR_TESTS", R.S3Store(bucket="b", access_key="", secret_key="", client=fake))
    cache.mkdir()
    return cache, fake


def test_status_is_off_by_default():
    r = client.get("/api/storage/status").json()
    assert r["enabled"] is False and r["configured"] is False and r["active"] is False


def test_pull_copies_text_and_images_and_keeps_local_changes(remote):
    cache, fake = remote
    r = client.post("/api/storage/pull").json()
    assert sorted(r["pulled"]) == ["topic/medium/images/a-01.png", "topic/medium/posts/2026-11-01-live.md",
                                   "topic/medium/posts/2026-12-01-a.md"]  # no .env, no video
    f = cache / "topic/medium/posts/2026-12-01-a.md"
    f.write_text("---\ntitle: A\n---\n\nMy local edit.\n")
    fake.objects["topic/medium/posts/2026-12-01-a.md"] = b"changed in the bucket"
    r2 = client.post("/api/storage/pull").json()
    assert r2["kept_local"] == ["topic/medium/posts/2026-12-01-a.md"]
    assert "My local edit" in f.read_text()
    assert client.get("/api/storage/status").json()["active"] is True


def test_update_live_shows_the_change_then_writes_after_confirm(remote):
    cache, fake = remote
    client.post("/api/storage/pull")
    path = "topic/medium/posts/2026-12-01-a.md"
    (cache / path).write_text("---\ntitle: A\n---\n\nSecond draft.\n")
    p = client.get(f"/api/storage/plan?path={path}").json()
    assert "-First draft." in p["diff"] and "+Second draft." in p["diff"] and p["published"] is False
    assert fake.objects[path].startswith(b"---\ntitle: A") and b"First" in fake.objects[path]  # nothing written yet
    assert client.post("/api/storage/push", json={"path": path, "remote_etag": p["remote_etag"]}).status_code == 400
    ok = client.post("/api/storage/push", json={"path": path, "confirm": True, "remote_etag": p["remote_etag"]})
    assert ok.status_code == 200, ok.text
    assert b"Second draft." in fake.objects[path]


def test_update_live_refuses_when_the_remote_moved_since_the_plan(remote):
    cache, fake = remote
    client.post("/api/storage/pull")
    path = "topic/medium/posts/2026-12-01-a.md"
    (cache / path).write_text("mine")
    p = client.get(f"/api/storage/plan?path={path}").json()
    fake.objects[path] = b"someone else"
    r = client.post("/api/storage/push", json={"path": path, "confirm": True, "remote_etag": p["remote_etag"]})
    assert r.status_code == 409 and fake.objects[path] == b"someone else"


def test_a_published_post_updates_only_the_stored_copy_and_says_so(remote):
    cache, fake = remote
    client.post("/api/storage/pull")
    path = "topic/medium/posts/2026-11-01-live.md"
    (cache / path).write_text("---\ntitle: Live\nmedium_url: https://medium.com/@example/live-1\n---\n\nFixed typo.\n")
    p = client.get(f"/api/storage/plan?path={path}").json()
    assert p["published"] is True and "live post" in p["published_note"]
    r = client.post("/api/storage/push", json={"path": path, "confirm": True, "remote_etag": p["remote_etag"]}).json()
    assert "only the stored copy" in r["note"]
    assert [c for c in fake.calls if c[0] == "put"] == [("put", path)]  # one write to the bucket, nothing else anywhere


def test_update_live_needs_the_workspace_to_be_the_pulled_copy(remote, monkeypatch):
    real = A.cfg

    def cfg():
        c = real()
        c["workspace"]["root"] = str(pathlib.Path(c["remote_storage"]["cache_dir"]).parent / "elsewhere")
        return c
    monkeypatch.setattr(A, "cfg", cfg)
    r = client.get("/api/storage/plan?path=topic/a.md")
    assert r.status_code == 400 and "workspace root" in r.json()["detail"]
