"""One heavy job at a time on a small computer (settings jobs.one_at_a_time, on in machine_profile: light).

Agent jobs (team/orchestrator.py) and video renders (studio_api/video.py) each already run one at a time on their own;
with jobs.one_at_a_time they also wait for each other, so the two never hold memory and the model server together.
Both run in background threads, so waiting never holds up a page. Off, `gate` does nothing.
"""
from __future__ import annotations

import contextlib
import threading
from typing import Any, Callable, Dict, Iterator, Optional

_GATE = threading.Lock()
_HOLDER: Dict[str, Optional[str]] = {"what": None}


def holder() -> Optional[str]:
    """What holds the gate right now, or None."""
    return _HOLDER["what"]


@contextlib.contextmanager
def gate(cfg: Dict[str, Any], what: str, log: Optional[Callable[[str], None]] = None) -> Iterator[None]:
    if not (cfg.get("jobs") or {}).get("one_at_a_time"):
        yield
        return
    if not _GATE.acquire(blocking=False):
        if log:
            log(f"waiting for {holder() or 'another job'} to finish (one job at a time on this computer)")
        _GATE.acquire()
    _HOLDER["what"] = what
    try:
        yield
    finally:
        _HOLDER["what"] = None
        _GATE.release()
