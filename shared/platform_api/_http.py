"""Tiny JSON-over-HTTPS helper (standard library only), with errors that say what the server answered."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional


class ApiError(RuntimeError):
    pass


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
        raise ApiError(f"{e.code} from {urllib.parse.urlparse(url).netloc}: {msg}") from None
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
