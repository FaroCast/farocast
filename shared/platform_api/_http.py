"""Tiny JSON-over-HTTPS helper (standard library only), with errors that say what the server answered."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional


class ApiError(RuntimeError):
    """A refused or failed call, with the server's own message. `status` is the HTTP status when there was one."""

    def __init__(self, msg: str = "", status: Optional[int] = None):
        super().__init__(msg)
        self.status = status


class NotConnected(ApiError):
    """A key or id the platform needs is not set yet: nothing was sent, so a reader may fall back or stay quiet."""


def int_or_none(v: Any) -> Optional[int]:
    try:
        return int(v) if v is not None and str(v) != "" else None
    except (TypeError, ValueError):
        return None


def call(method: str, url: str, body: Optional[Dict[str, Any]] = None, token: Optional[str] = None,
         headers: Optional[Dict[str, str]] = None, timeout: float = 30, form: Optional[Dict[str, str]] = None,
         with_headers: bool = False) -> Any:
    """JSON in and out. `form` sends application/x-www-form-urlencoded instead (OAuth token requests);
    `with_headers` returns (body, response headers) for APIs that put the new id in a header."""
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
    else:
        data = json.dumps(body).encode() if body is not None else None
    h = {"Accept": "application/json", "User-Agent": "Farocast/0.1"}
    if data is not None:
        h["Content-Type"] = "application/x-www-form-urlencoded" if form is not None else "application/json"
    if token:
        h["Authorization"] = f"Bearer {token}"
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            out = json.loads(raw) if raw else {}
            return (out, {k.lower(): v for k, v in r.headers.items()}) if with_headers else out
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read() or b"{}")
            msg = msg.get("message") or msg.get("error_description") or msg.get("error") or str(msg)
        except ValueError:
            msg = e.reason
        raise ApiError(f"{e.code} from {urllib.parse.urlparse(url).netloc}: {msg}", status=e.code) from None
    except urllib.error.URLError as e:
        raise ApiError(f"could not reach {url}: {e.reason}") from None


def secret(name: str) -> str:
    """A key from the environment, else from Farocast's key file ($FAROCAST_HOME/secrets.env)."""
    import os
    v = os.environ.get(name)
    if v:
        return v
    try:
        import cf_config
        return cf_config.read_env_file(cf_config.secrets_path()).get(name, "")
    except Exception:
        return ""


def send(method: str, url: str, data: Optional[bytes] = None, headers: Optional[Dict[str, str]] = None,
         timeout: float = 300) -> "tuple[int, Dict[str, str], bytes]":
    """Raw bytes in and out, for video uploads: (status, lower-case headers, body). A 308 (YouTube's "resume from
    here") is returned, not raised; any 4xx or 5xx raises ApiError with the server's own message."""
    h = {"User-Agent": "Farocast/0.1"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        hdrs = {k.lower(): v for k, v in (e.headers or {}).items()}
        if e.code == 308:
            return 308, hdrs, b""
        raw = e.read() or b"{}"
        try:
            msg = json.loads(raw)
            err = msg.get("error")
            msg = (err.get("message") if isinstance(err, dict) else err) or msg.get("message") or msg.get("error_description") or str(msg)
        except ValueError:
            msg = e.reason
        raise ApiError(f"{e.code} from {urllib.parse.urlparse(url).netloc}: {msg}", status=e.code) from None
    except urllib.error.URLError as e:
        raise ApiError(f"could not reach {url}: {e.reason}") from None


def multipart(fields: Dict[str, str], file_field: str, filename: str, content: bytes) -> "tuple[bytes, str]":
    """A multipart/form-data body with text fields and one file part: (body, content type)."""
    import secrets as _s
    b = "----farocast" + _s.token_hex(12)
    out = bytearray()
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    out += (f'--{b}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n").encode()
    out += content + f"\r\n--{b}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={b}"


def mask(value: str) -> str:
    """The last four characters of a token, for messages; never the whole value."""
    v = str(value or "")
    return ("*" * max(0, min(len(v) - 4, 8)) + v[-4:]) if v else ""
