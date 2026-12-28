"""The agents' own unfinished work: team jobs (Agents page) and chief runs (Home chat)."""
from __future__ import annotations

import datetime as dt
from typing import Any, Dict, Iterable

from workqueue.core import Ctx, Item, as_time, detector, iso


def _handled(s, job_ids) -> set:
    """Jobs whose texts were saved as files or sent to Approvals."""
    from db.agents import TeamLog
    from db import ledger as L
    ids = {str(j) for j in job_ids}
    out = {r[0] for r in s.query(TeamLog.subject).filter(TeamLog.action == "sent_to_approvals", TeamLog.subject.in_(ids))}
    for ev in s.query(L.AuditEvent).filter(L.AuditEvent.action == "file_created"):
        j = (ev.after or {}).get("from_job")
        if j in ids:
            out.add(j)
    return out


def _qa_stops(steps) -> list:
    """Texts whose latest QA verdict is stop (a later check of the same platform counts instead)."""
    last: Dict[str, Dict[str, Any]] = {}
    for st in sorted(steps, key=lambda x: x.n):
        rep = (st.output or {}).get("report") if isinstance(st.output, dict) else None
        if st.task.startswith("check ") and isinstance(rep, dict) and rep.get("verdict"):
            last[st.task] = {"task": st.task, "verdict": rep["verdict"], "problems": len(rep.get("problems") or [])}
    return [q for q in last.values() if q["verdict"] == "stop"]


@detector("team.needs_you", "team.qa_stop", "team.failed", "team.stuck")
def team_jobs(ctx: Ctx) -> Iterable[Item]:
    if not ctx.on("agents"):
        return
    from db.agents import TeamJob, TeamStep
    stuck = ctx.now - dt.timedelta(hours=float(ctx.conf.get("stuck_hours", 3)))
    with ctx.sf() as s:
        jobs = s.query(TeamJob).order_by(TeamJob.created_at).all()
        handled = _handled(s, [j.id for j in jobs if j.status == "needs_you"])
        steps = {}
        for st in s.query(TeamStep).filter(TeamStep.job_id.in_([j.id for j in jobs if j.status == "needs_you"])):
            steps.setdefault(st.job_id, []).append(st)
    later_ok = {}
    for j in jobs:  # the newest job that ended well, per recipe and title: a failure before it was redone
        if j.status in ("needs_you", "done"):
            later_ok[(j.recipe, j.title)] = as_time(j.created_at)
    for j in jobs:
        href, since = "/studio/agents", iso(j.ended_at or j.created_at)
        if j.status == "needs_you" and str(j.id) not in handled:
            stops = _qa_stops(steps.get(j.id, []))
            if stops:
                yield Item("team.qa_stop", str(j.id), f"Repair the texts of the job {j.title}",
                           "QA found serious faults in " + ", ".join(q["task"].removeprefix("check ") for q in stops) + ".",
                           "Revise the texts QA stopped (team.revise), check them again, then you read them.", "agent_then_you",
                           priority=1, since=since, href=href, tool="team.revise", detail={"recipe": j.recipe, "qa": stops})
            else:
                yield Item("team.needs_you", str(j.id), f"Read the texts of the job {j.title}",
                           f"The {j.recipe} job finished; its texts wait for you.",
                           "Read them in Agents, then save them as files or send them to Approvals.", "you",
                           priority=2, since=since, href=href, detail={"recipe": j.recipe, "folder": j.folder})
        elif j.status == "failed":
            redone = later_ok.get((j.recipe, j.title))
            if redone and redone > as_time(j.created_at):
                continue
            yield Item("team.failed", str(j.id), f"The job {j.title} failed", (j.error or "No error was recorded.")[:300],
                       "Read the error, fix the cause (card, rule or code), and run the job again.", "agent",
                       priority=2, since=since, href=href, detail={"recipe": j.recipe})
        elif j.status in ("running", "waiting") and as_time(j.created_at) < stuck:
            yield Item("team.stuck", str(j.id), f"The job {j.title} has been {j.status} since {iso(j.created_at)[:16].replace('T', ' ')}",
                       "It has not moved for hours; Farocast may have been closed while it ran.",
                       "Stop it in Agents and start it again.", "agent", priority=2, since=iso(j.created_at), href=href)


@detector("chief.asking", "chief.needs_you", "chief.fix_first", "chief.failed")
def chief_runs(ctx: Ctx) -> Iterable[Item]:
    if not ctx.on("chief"):
        return
    from db.chief import ChiefRun
    with ctx.sf() as s:
        runs = s.query(ChiefRun).all()
    followed = {r.follows for r in runs if r.follows}
    recent = ctx.now - dt.timedelta(days=int(((ctx.cfg.get("studio") or {}).get("hub") or {}).get("failed_days", 14)))
    for r in runs:
        short, since = (r.request or "")[:90], iso(r.ended_at or r.updated_at or r.created_at)
        href = f"/studio?run={r.id}"
        if r.status == "asking":
            yield Item("chief.asking", str(r.id), f"The chief asks: {(r.question or '')[:120]}", f"On the request: {short}",
                       "Answer in the chat on Home, or with farocast chief answer.", "you", priority=1, since=since, href=href)
        elif r.id in followed:
            continue
        elif r.status == "needs_you":
            yield Item("chief.needs_you", str(r.id), f"The chief's run waits for you: {short}",
                       "It did what it could; the next step is yours (an approval or a decision).",
                       "Read its report on Home and do the step it names.", "you", priority=2, since=since, href=href)
        elif r.status == "fix_first":
            yield Item("chief.fix_first", str(r.id), f"Fix what QA stopped: {short}",
                       "QA found serious faults, so nothing went to Approvals.",
                       "Repair the texts (team.revise) and check them again, then you read them.", "agent_then_you",
                       priority=1, since=since, href=href, tool="team.revise")
        elif r.status == "failed" and as_time(r.ended_at or r.updated_at or r.created_at) > recent:
            advice = "; ".join(str(d.get("say") or "") for d in (r.doctor or [])[:2] if isinstance(d, dict))
            yield Item("chief.failed", str(r.id), f"The chief's run failed: {short}",
                       ((r.error or "No error was recorded.") + (f" Doctor: {advice}" if advice else ""))[:400],
                       "Read the run (farocast chief run), fix the cause, and send the request again.", "agent",
                       priority=2, since=since, href=href)
