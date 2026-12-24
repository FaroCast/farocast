"""Where a workspace's files live when they are not (only) on this computer: another folder, or an S3-compatible
bucket, with the text and images pulled from there.

A small interface, list, read, write and stat, with two backends: a plain folder (another disk, a mounted share) and an
S3-compatible bucket (AWS S3, DigitalOcean Spaces, MinIO, Backblaze B2 and others; one client, a different endpoint).
Keys are passed in by the caller, read by name from the key file; nothing here prints or logs a key. boto3 is needed
only for a bucket and is imported when one is opened, so the rest of Farocast runs without it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import pathlib
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

INSTALL_BOTO3 = ("A bucket needs the boto3 package, which is not installed. Install it into the environment Studio "
                 "runs in with:  pip install boto3   (then restart Studio).")


class RemoteError(Exception):
    """A remote that cannot be reached or refuses; the message says what to do and never holds a key."""


@dataclass
class Entry:
    key: str           # path inside the remote, with "/" separators, relative to the remote's prefix or folder
    size: int
    etag: str          # changes whenever the content changes (S3 ETag, or a sha256 for a folder)
    modified: str      # ISO time in UTC


def _clean(key: str) -> str:
    parts = [p for p in (key or "").replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise RemoteError(f"refusing a path that leaves the remote: {key}")
    return "/".join(parts)


class RemoteStore(ABC):
    label: str = "remote"

    @abstractmethod
    def list(self, prefix: str = "", limit: int = 10000) -> List[Entry]:
        """Every file below prefix (recursively), at most limit."""

    @abstractmethod
    def read(self, key: str) -> bytes:
        ...

    @abstractmethod
    def write(self, key: str, data: bytes, content_type: Optional[str] = None) -> Entry:
        ...

    @abstractmethod
    def stat(self, key: str) -> Optional[Entry]:
        """The file's entry, or None when it does not exist."""


class FolderStore(RemoteStore):
    """A folder used as the remote: another disk, a network share or a synced folder."""

    def __init__(self, folder: str, label: str = ""):
        self.root = pathlib.Path(os.path.expanduser(folder)).resolve()
        if not folder or not self.root.is_dir():
            raise RemoteError(f"the folder {folder or '(not set)'} does not exist")
        self.label = label or str(self.root)

    def _path(self, key: str) -> pathlib.Path:
        p = (self.root / _clean(key)).resolve()
        if p != self.root and self.root not in p.parents:
            raise RemoteError(f"refusing a path outside {self.root}")
        return p

    def _entry(self, p: pathlib.Path) -> Entry:
        st = p.stat()
        return Entry(str(p.relative_to(self.root)).replace(os.sep, "/"), st.st_size,
                     hashlib.sha256(p.read_bytes()).hexdigest(),
                     dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).isoformat(timespec="seconds"))

    def list(self, prefix: str = "", limit: int = 10000) -> List[Entry]:
        base = self._path(prefix)
        out: List[Entry] = []
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for f in sorted(files):
                if f.startswith("."):
                    continue
                out.append(self._entry(pathlib.Path(dirpath) / f))
                if len(out) >= limit:
                    return out
        return out

    def read(self, key: str) -> bytes:
        p = self._path(key)
        if not p.is_file():
            raise RemoteError(f"{key} is not in {self.label}")
        return p.read_bytes()

    def write(self, key: str, data: bytes, content_type: Optional[str] = None) -> Entry:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f".{p.name}.cf-tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)
        return self._entry(p)

    def stat(self, key: str) -> Optional[Entry]:
        p = self._path(key)
        return self._entry(p) if p.is_file() else None


class S3Store(RemoteStore):
    """An S3-compatible bucket. endpoint_url empty means AWS itself; a Spaces endpoint is
    https://<region>.digitaloceanspaces.com, a local MinIO http://localhost:9000."""

    def __init__(self, *, bucket: str, access_key: str, secret_key: str, prefix: str = "", endpoint_url: str = "",
                 region: str = "us-east-1", label: str = "", client: Any = None):
        if not bucket:
            raise RemoteError("no bucket name is set (remote_storage.bucket)")
        if client is None:
            if not access_key or not secret_key:
                raise RemoteError("the bucket's access key or secret key is not in the key file yet")
            try:
                import boto3
                from botocore.client import Config
            except ImportError:
                raise RemoteError(INSTALL_BOTO3)
            client = boto3.client("s3", endpoint_url=endpoint_url or None, aws_access_key_id=access_key,
                                  aws_secret_access_key=secret_key, region_name=region or None,
                                  config=Config(signature_version="s3v4", retries={"max_attempts": 3}))
        self._c = client
        self.bucket = bucket
        self.prefix = _clean(prefix)
        self.label = label or (f"{bucket}/{self.prefix}" if self.prefix else bucket)

    def _key(self, key: str) -> str:
        k = _clean(key)
        return f"{self.prefix}/{k}" if self.prefix and k else (self.prefix or k)

    def _rel(self, full: str) -> str:
        return full[len(self.prefix) + 1:] if self.prefix and full.startswith(self.prefix + "/") else full

    def _err(self, what: str, exc: Exception) -> RemoteError:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code") if hasattr(exc, "response") else None
        hint = {"AccessDenied": "the key has no right to do this in the bucket",
                "InvalidAccessKeyId": "the access key is not known to this service (check the endpoint too)",
                "SignatureDoesNotMatch": "the secret key does not match the access key",
                "NoSuchBucket": "there is no bucket of that name at this endpoint"}.get(code or "", "")
        return RemoteError(f"{what} failed in {self.label}: {code or type(exc).__name__}{f' ({hint})' if hint else ''}")

    @staticmethod
    def _iso(t: Any) -> str:
        return t.astimezone(dt.timezone.utc).isoformat(timespec="seconds") if hasattr(t, "astimezone") else str(t or "")

    def list(self, prefix: str = "", limit: int = 10000) -> List[Entry]:
        out: List[Entry] = []
        want = self._key(prefix)
        args: Dict[str, Any] = {"Bucket": self.bucket, "Prefix": (want + "/") if want else ""}
        try:
            while True:
                page = self._c.list_objects_v2(**args)
                for o in page.get("Contents") or []:
                    if o["Key"].endswith("/"):
                        continue  # a "folder" marker some tools create
                    out.append(Entry(self._rel(o["Key"]), int(o.get("Size") or 0), str(o.get("ETag") or "").strip('"'),
                                     self._iso(o.get("LastModified"))))
                    if len(out) >= limit:
                        return out
                if not page.get("IsTruncated"):
                    return out
                args["ContinuationToken"] = page.get("NextContinuationToken")
        except Exception as exc:  # botocore errors; the message is ours, never the request with its signature
            raise self._err("listing", exc) from None

    def read(self, key: str) -> bytes:
        try:
            return self._c.get_object(Bucket=self.bucket, Key=self._key(key))["Body"].read()
        except Exception as exc:
            raise self._err(f"reading {key}", exc) from None

    def write(self, key: str, data: bytes, content_type: Optional[str] = None) -> Entry:
        extra = {"ContentType": content_type} if content_type else {}
        try:
            r = self._c.put_object(Bucket=self.bucket, Key=self._key(key), Body=data, **extra)
        except Exception as exc:
            raise self._err(f"writing {key}", exc) from None
        return Entry(_clean(key), len(data), str(r.get("ETag") or "").strip('"'),
                     dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))

    def stat(self, key: str) -> Optional[Entry]:
        try:
            h = self._c.head_object(Bucket=self.bucket, Key=self._key(key))
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code") if hasattr(exc, "response") else None
            if str(code) in ("404", "NoSuchKey", "NotFound"):
                return None
            raise self._err(f"looking up {key}", exc) from None
        return Entry(_clean(key), int(h.get("ContentLength") or 0), str(h.get("ETag") or "").strip('"'),
                     self._iso(h.get("LastModified")))


def open_store(rc: Dict[str, Any], keys: Dict[str, str]) -> RemoteStore:
    """The remote named in settings (remote_storage). keys: values from the key file, looked up by the key names in
    settings; the caller reads that file, so no path or value is handled here."""
    kind = rc.get("kind") or "s3"
    if kind == "folder":
        return FolderStore(str(rc.get("folder") or ""), rc.get("label") or "")
    if kind == "s3":
        return S3Store(bucket=str(rc.get("bucket") or ""), prefix=str(rc.get("prefix") or ""),
                       endpoint_url=str(rc.get("endpoint_url") or ""), region=str(rc.get("region") or ""),
                       access_key=keys.get(str(rc.get("access_key_name") or ""), ""),
                       secret_key=keys.get(str(rc.get("secret_key_name") or ""), ""), label=rc.get("label") or "")
    raise RemoteError(f"unknown remote kind {kind!r}; use s3 or folder")
