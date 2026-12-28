"""The chief's records: runs, steps and messages in the database (shared/db/chief.py), and the run folder on disk.

Run folder (<data folder>/chief/runs/<run id>/ unless chief.runs_dir says otherwise):
  request.txt      the request as you sent it
  plan.json        every decision of the model: its raw answers, refused ones too, and what code made of them
  steps/NN.json    one file per step: tool, arguments, why, times, status, error, summary, files, the result
  files/NN/        files a step made (saved sources, for example)
  report.md        the report, written when the run ends
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import tempfile
import uuid
from typing import Any, Dict, List, Optional

from db.chief import ChiefMessage, ChiefRun, ChiefStep

ENDED = ("done", "failed", "stopped", "needs_you", "fix_first")
WAITS = ("asking",)


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def runs_dir(cfg: Dict[str, Any]) -> pathlib.Path:
    import cf_config
    d = (cfg.get("chief") or {}).get("runs_dir")
    return pathlib.Path(d).expanduser() if d else pathlib.Path(cf_config.cf_home()) / "chief" / "runs"


def folder_for(cfg: Dict[str, Any], run_id: str) -> pathlib.Path:
    f = runs_dir(cfg) / run_id
    (f / "steps").mkdir(parents=True, exist_ok=True)
    return f


def write_json(f: pathlib.Path, data: Any) -> None:
    """Atomic: a temporary file in the same folder, then renamed into place."""
    f.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=f".{f.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, ensure_ascii=False, default=str)
        os.replace(tmp, f)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_text(f: pathlib.Path, text: str) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, f)


def get_run(s, run_id: str) -> Optional[ChiefRun]:
    try:
        return s.get(ChiefRun, uuid.UUID(str(run_id)))
    except ValueError:
        return None


_BACK = re.compile(r"^(also|and|then|now|next|same|again|instead|but|ok|okay|good|great|thanks|yes|no|please also)\b", re.I)
_REFER = re.compile(r"\b(the (outline|draft|article|post|posts|thread|script|scripts|results?|sources|research|report|text|findings|plan|papers)\b(?! (on|about|for|of|in)\b)"
                    r"|these|those|them|the same|again|instead|shorter|longer|last (one|run|time)"
                    r"|(make|turn|change|rewrite|shorten|fix|repair|use|extend) (it|that)\b)", re.I)


def refers(text: str, names: List[str] = ()) -> bool:
    """Does a new message build on the run before it ("now the video scripts from the same article")? A message that names a
    project or a file of its own starts afresh unless it opens like a reply ("also", "now", "then")."""
    t = " ".join((text or "").split())
    if _BACK.match(t):
        return True
    low = t.lower()
    if any(n and n.lower() in low for n in names):
        return False
    return bool(_REFER.search(t))


def follow_on(s, cfg: Dict[str, Any], text: str, names: List[str] = ()) -> Optional[ChiefRun]:
    """The run a new message follows on from: the newest one, when it has ended lately and the message refers to it."""
    last = s.query(ChiefRun).order_by(ChiefRun.created_at.desc()).first()
    hours = float((cfg.get("chief") or {}).get("follow_on_hours", 12))
    if last is None or last.status not in ENDED or not last.ended_at or (now() - last.ended_at).total_seconds() > hours * 3600:
        return None
    return last if refers(text, names) else None


def chain(s, r: ChiefRun, most: int = 3) -> List[ChiefRun]:
    """The runs this one follows on from, the nearest first."""
    out, seen = [], {r.id}
    while r.follows and len(out) < most:
        r = s.get(ChiefRun, r.follows)
        if r is None or r.id in seen:
            break
        seen.add(r.id)
        out.append(r)
    return out


def create(sf, cfg: Dict[str, Any], text: str, follows: Optional[str] = None) -> str:
    with sf() as s:
        r = ChiefRun(request=text.strip(), status="waiting", follows=uuid.UUID(str(follows)) if follows else None)
        s.add(r)
        s.flush()
        folder = folder_for(cfg, str(r.id))
        r.folder = str(folder)
        s.add(ChiefMessage(run_id=r.id, role="you", kind="request", text=text.strip()))
        s.commit()
        run_id = str(r.id)
    write_text(folder / "request.txt", text.strip() + "\n")
    write_json(folder / "plan.json", [])
    return run_id


def say(sf, run_id: str, role: str, kind: str, text: str) -> None:
    with sf() as s:
        s.add(ChiefMessage(run_id=uuid.UUID(run_id), role=role, kind=kind, text=text))
        s.commit()


def messages(s, run_id: str) -> List[ChiefMessage]:
    return s.query(ChiefMessage).filter_by(run_id=uuid.UUID(run_id)).order_by(ChiefMessage.created_at).all()


def steps(s, run_id: str) -> List[ChiefStep]:
    return s.query(ChiefStep).filter_by(run_id=uuid.UUID(run_id)).order_by(ChiefStep.n).all()


def _iso(t: Optional[dt.datetime]) -> Optional[str]:
    return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).isoformat() if t else None


def step_view(x: ChiefStep) -> Dict[str, Any]:
    iso = _iso
    return {"n": x.n, "round": x.round, "tool": x.tool, "risk": x.risk, "args": x.args, "why": x.why, "status": x.status,
            "summary": x.summary, "files": x.files or [], "error_code": x.error_code, "detail": x.detail, "seconds": x.seconds,
            "started": iso(x.started_at), "ended": iso(x.ended_at), "job_id": x.job_id, "qa": x.qa or []}


def add_decision(folder: pathlib.Path, entry: Dict[str, Any]) -> None:
    f = folder / "plan.json"
    try:
        got = json.loads(f.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        got = []
    got.append(entry)
    write_json(f, got)
