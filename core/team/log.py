"""The record of what the agents did: each entry holds the hash of the one before it and is signed by the agent itself.

It holds hashes of texts, never the texts. A signed note of the last entry sits in a file beside the keys, so that a log cut
short in the database is noticed. It shows tampering; it cannot stop somebody who owns the machine and all its keys.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import pathlib
import threading
from typing import Any, Dict, List, Optional

from agent_card import credentials as cred
from agent_card.did_key import verify_signature
from db.agents import TeamAgent, TeamLog
from sqlalchemy.exc import IntegrityError

from team import keys

START = "0" * 64
_LOCK = threading.Lock()


def _head_file() -> pathlib.Path:
    return keys.keys_dir().parent / "log-head.json"


def _body(r) -> Dict[str, Any]:
    return {"seq": r.seq, "at": r.at, "agent": r.agent_id, "did": r.did, "action": r.action, "subject": r.subject,
            "data": r.data, "prev": r.prev_hash}


def add(session_factory, agent_id: str, identity, action: str, subject: Optional[str], data: Dict[str, Any]) -> int:
    data = json.loads(json.dumps(data, default=str))  # what is hashed is what the database gives back
    with _LOCK:
        for _ in range(20):  # another process (the terminal command) may take the same number
            with session_factory() as s:
                last = s.query(TeamLog).order_by(TeamLog.seq.desc()).first()
                r = TeamLog(seq=(last.seq + 1) if last else 1, at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds"),
                            agent_id=agent_id, did=identity.did, action=action, subject=(subject or "")[:255] or None, data=data,
                            prev_hash=last.hash if last else START)
                digest = cred.sha256(_body(r))
                r.hash, r.signature = digest, base64.b64encode(identity.sign(bytes.fromhex(digest))).decode()
                s.add(r)
                try:
                    s.commit()
                except IntegrityError:
                    s.rollback()
                    continue
                _write_head(s, r.seq, digest)
                return r.seq
        raise RuntimeError("the agent log could not be written")


def _write_head(s, seq: int, digest: str) -> None:
    root = s.query(TeamAgent).filter_by(agent_id="studio", status="active").first()
    if root is None:
        return
    head = {"seq": seq, "hash": digest, "did": root.did}
    head["signature"] = base64.b64encode(keys.load(root.did).sign(cred.canonical(head))).decode()
    f = _head_file()
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(head), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, f)


def verify(session_factory) -> Dict[str, Any]:
    """Walk the whole chain. Returns {ok, entries, problems}; a problem names the first entry that does not fit."""
    found: List[str] = []
    with session_factory() as s:
        known = {r.did: r.agent_id for r in s.query(TeamAgent).all()}
        prev, n, at_head = START, 0, None
        head = None
        try:
            head = json.loads(_head_file().read_text(encoding="utf-8"))
            body = {k: v for k, v in head.items() if k != "signature"}
            if known.get(head["did"]) != "studio" or not verify_signature(head["did"], cred.canonical(body), base64.b64decode(head["signature"])):
                found.append("the note of the last entry is not signed by this studio")
        except FileNotFoundError:
            pass
        except (KeyError, ValueError):
            found.append("the note of the last entry cannot be read")
        for r in s.query(TeamLog).order_by(TeamLog.seq).yield_per(500):
            n += 1
            if r.seq != n or r.prev_hash != prev:
                found.append(f"entry {r.seq} does not follow the one before it")
                break
            if cred.sha256(_body(r)) != r.hash:
                found.append(f"entry {r.seq} was changed after it was written")
                break
            if known.get(r.did) != r.agent_id or not verify_signature(r.did, bytes.fromhex(r.hash), base64.b64decode(r.signature)):
                found.append(f"entry {r.seq} is not signed by {r.agent_id}")
                break
            prev = r.hash
            if head and r.seq == head.get("seq"):
                at_head = r.hash
        if not found and head and at_head != head.get("hash"):
            found.append(f"the log is shorter than it was: entry {head.get('seq')} is missing")
        if not found and n and head is None:
            found.append("the note of the last entry is missing, so a log cut short would not be noticed")
    return {"ok": not found, "entries": n, "problems": found}
