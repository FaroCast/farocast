"""Guard for the local Studio API on 127.0.0.1: who may call it, and from where.

Three checks, before any route runs:

1. Host. Only requests addressed to 127.0.0.1, localhost or [::1] on Studio's own port are answered (plus any names in
   `studio.security.allowed_hosts`). This stops DNS rebinding, where a web page points its own domain name at
   127.0.0.1 to reach Farocast.
2. Origin. A browser request that comes from another site is refused: an `Origin` that is not Studio's own address
   (or the UI development address on `studio.ui_port`), or `Sec-Fetch-Site: cross-site` without an allowed Origin
   or, for requests that carry no Origin such as images, an allowed Referer.
   The only exception is a top-level visit to an OAuth callback, which arrives from the platform's sign-in page and
   is checked by its own one-time state value.
3. Token. Every request that changes something (POST, PUT, PATCH, DELETE), and every read of a stored key, must carry
   this install's API token in the `X-Farocast-Token` header (or `Authorization: Bearer <token>`). The token is made
   once per install, kept in the data folder as `api-token` (mode 600) and never sent to a browser by the API: the
   UI gets it from the address Farocast opens (`#farocast-token=...`), the CLI and agents read the file.

`X-Farocast-Client` (studio, cli, or any name an agent chooses) is recorded with approvals in the audit log.
"""
from __future__ import annotations

import hmac
import os
import re
import secrets
import tempfile
from typing import Any, Dict, Iterable, Optional, Tuple

import cf_config

TOKEN_FILE = "api-token"
TOKEN_HEADER = "x-farocast-token"
CLIENT_HEADER = "x-farocast-client"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
NAVIGATE_OK = {"/api/connect/linkedin/callback", "/api/connect/youtube/callback"}  # OAuth callbacks: a top-level visit from the platform's page
SECRET_READS = re.compile(r"^/api/secrets/[^/]+$")  # a stored key, in clear text
LOCAL_NAMES = ("127.0.0.1", "localhost", "[::1]")


def enabled() -> bool:
    """Always on. The test suite turns it off for tests that are not about the guard (see tests/conftest.py)."""
    return True


def token_path():
    return cf_config.cf_home() / TOKEN_FILE


def ensure_token() -> str:
    """This install's API token, made on first use (a new random value, written mode 600 and atomically)."""
    p = token_path()
    try:
        t = p.read_text(encoding="utf-8").strip()
        if len(t) >= 32:
            return t
    except FileNotFoundError:
        pass
    p.parent.mkdir(parents=True, exist_ok=True)
    t = secrets.token_urlsafe(32)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".api-token.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(t + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return t


def _studio(cfg: Dict[str, Any]) -> Dict[str, Any]:
    return cfg.get("studio") or {}


def _names(st: Dict[str, Any]) -> Iterable[str]:
    h = str(st.get("api_host") or "127.0.0.1")
    extra = [h] if h not in ("0.0.0.0", "::", "") else []
    return [*LOCAL_NAMES, *extra]


def allowed_hosts(cfg: Dict[str, Any]) -> set:
    st = _studio(cfg)
    port = int(st.get("api_port") or 8765)
    sec = st.get("security") or {}
    return {f"{n}:{port}".lower() for n in _names(st)} | {str(x).lower() for x in sec.get("allowed_hosts") or []}


def allowed_origins(cfg: Dict[str, Any]) -> set:
    st = _studio(cfg)
    ports = {int(st.get("api_port") or 8765), int(st.get("ui_port") or 3100)}
    sec = st.get("security") or {}
    return {f"http://{n}:{p}".lower() for n in _names(st) for p in ports} | \
        {str(x).lower().rstrip("/") for x in sec.get("allowed_origins") or []}


def _token_from(headers) -> str:
    t = headers.get(TOKEN_HEADER) or ""
    if not t:
        auth = headers.get("authorization") or ""
        if auth.lower().startswith("bearer "):
            t = auth[7:]
    return t.strip()


def check(method: str, path: str, headers, cfg: Dict[str, Any]) -> Optional[Tuple[int, Dict[str, str]]]:
    """None when the request may go on, else (status, body) to answer with instead."""
    if not enabled():
        return None
    host = (headers.get("host") or "").lower()
    if host not in allowed_hosts(cfg):
        return 403, {"detail": "Farocast only answers requests addressed to 127.0.0.1 or localhost on its own port.",
                     "code": "host"}
    if not path.startswith("/api/") or method == "OPTIONS":
        return None
    origin = (headers.get("origin") or "").lower().rstrip("/")
    origin_ok = bool(origin) and origin in allowed_origins(cfg)
    if origin and not origin_ok:
        return 403, {"detail": "Requests from other web pages are refused.", "code": "origin"}
    if not origin:  # an image or link loaded by Studio's own page sends no Origin, only the page's address
        m = re.match(r"^(https?://[^/]+)", (headers.get("referer") or "").lower())
        origin_ok = bool(m) and m.group(1) in allowed_origins(cfg)
    site = (headers.get("sec-fetch-site") or "").lower()
    if site == "cross-site" and not origin_ok:
        nav = method == "GET" and path in NAVIGATE_OK and (headers.get("sec-fetch-mode") or "").lower() == "navigate"
        if not nav:
            return 403, {"detail": "Requests from other web pages are refused.", "code": "origin"}
    if method in UNSAFE or (method == "GET" and SECRET_READS.match(path)):
        given = _token_from(headers)
        if not given or not hmac.compare_digest(given.encode(), ensure_token().encode()):
            return 401, {"detail": "This needs Farocast's API token. Open Studio with `farocast open` (or the desktop "
                                   "window) to sign this browser in; scripts send the X-Farocast-Token header with the "
                                   "token from `farocast token`.", "code": "token"}
    return None


def client_of(headers) -> str:
    """Who sent an approved request, for the audit log: the client's own name, else its user agent."""
    c = (headers.get(CLIENT_HEADER) or "").strip()[:60]
    if c:
        return re.sub(r"[^A-Za-z0-9 ._:/()-]", "", c) or "unnamed client"
    ua = (headers.get("user-agent") or "").strip()
    return f"token holder ({ua[:60]})" if ua else "token holder"
