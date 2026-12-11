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
         headers: Optional[Dict[str, str]] = None, timeout: float = 30) -> Dict[str, Any]:
    data = json.dumps(body).encode() if body is not None else None
    h = {"Accept": "application/json", "User-Agent": "Farocast/0.1"}
    if data is not None:
        h["Content-Type"] = "application/json"
    if token:
        h["Authorization"] = f"Bearer {token}"
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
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
