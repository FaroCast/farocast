"""Sign-ins that end soon, from work_queue.expiries in the settings. No key is read."""
from __future__ import annotations

import datetime as dt
from typing import Iterable

from workqueue.core import Ctx, Item, as_time, detector


@detector("account.expiry")
def expiries(ctx: Ctx) -> Iterable[Item]:
    """work_queue.expiries: [{name, platform, ends: YYYY-MM-DD, how}]."""
    warn = dt.timedelta(days=float(ctx.conf.get("expiry_warn_days", 21)))
    rows = [dict(r) for r in ctx.conf.get("expiries") or [] if isinstance(r, dict)]
    for r in rows:
        ends = as_time(r.get("ends"))
        if ends is None or ends - ctx.now > warn:
            continue
        past = ends <= ctx.now
        yield Item("account.expiry", str(r.get("key") or r.get("name")), f"Sign in again: {r.get('name')}",
                   f"The sign-in {'ended' if past else 'ends'} on {ends.date().isoformat()}.",
                   str(r.get("how") or "Sign in again from Settings and record the new end date."), "you",
                   platform=r.get("platform"), priority=1, since=ends.date().isoformat(), href="/studio/settings",
                   fp=ends.date().isoformat())
