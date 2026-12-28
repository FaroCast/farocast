"""The video producer's job folders (core/videokit): what is half done in each.

A job has pictures but no cut, a cover or a cut nobody has looked at, a design or a film with problems, or a step that
failed. Reads only the job folders (<data folder>/producer/jobs); nothing is rendered here.
"""
from __future__ import annotations

import datetime as dt
from typing import Iterable

from workqueue.core import Ctx, Item, detector, iso


@detector("producer.no_cut", "producer.look", "producer.problems")
def producer_jobs(ctx: Ctx) -> Iterable[Item]:
    try:
        from videokit import jobs as J
    except ImportError:
        return
    for d in J.jobs(ctx.cfg):
        st = J.read_json(d / "job.json", {}) or {}
        steps = st.get("steps") or {}
        since = iso(dt.datetime.fromtimestamp((d / "job.json").stat().st_mtime, dt.timezone.utc)) if (d / "job.json").exists() else None
        mk = lambda kind, title, why, nxt, owner, pri=2, tool=None: Item(kind, d.name, title, why, nxt, owner, priority=pri, since=since,  # noqa: E731
                                                                          tool=tool, detail={"folder": str(d)})
        bad = []
        for step in ("design", "motion"):
            for name, m in ((steps.get(step) or {}).get("made") or {}).items():
                if m.get("problems"):
                    bad.append(f"{name}: {m['problems'][0]}")
        if (steps.get("edit") or {}).get("problems"):
            bad.append("cut: " + str(steps["edit"]["problems"][0]))
        if bad:
            yield mk("producer.problems", f"Fix the video job {d.name}", "; ".join(bad[:3]),
                     "Make the parts again with shorter text or another picture, then look at them.", "agent_then_you", 1, "video.design")
            continue
        if (steps.get("assets") or {}).get("ok") and not steps.get("edit"):
            yield mk("producer.no_cut", f"Cut the B-roll of {d.name}", "Pictures are found and credited, but nothing is cut yet.",
                     "Cut it against the lesson or narration (Cut the video).", "agent", 2, "video.build")
        looks = [n for n, m in ((steps.get("design") or {}).get("made") or {}).items() if m.get("look", "to do") == "to do"]
        if steps.get("edit") and not (steps.get("edit") or {}).get("looked"):
            looks.append("the cut")
        if looks:
            yield mk("producer.look", f"Look at what was made for {d.name}", f"Not looked at yet: {', '.join(looks[:6])}.",
                     "Open the job folder, look at each picture and the frame sheet of the cut, then mark them good or say what to change.", "you", 3)
