"""Studio > Agents: who they are, what they did, and the jobs you give them.

A job never publishes. Its texts end here, as drafts. Sending one to Approvals is your click, and the approval after it is another.
Off unless agents.enabled is true.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re
import threading
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from db.agents import TeamConsent, TeamJob, TeamLog, TeamStep
from team import log, orchestrator as O, producer as P, qa, registry, writer as W
from team.contracts import Draft, JobRequest



def _app():
    from studio_api import app as A  # app.py imports this module
    return A


def _on() -> None:
    _app().require("agents", "The agent team")


router = APIRouter(dependencies=[Depends(_on)])


def _sf():
    A = _app()
    return A.session_factory(A.cfg())


def _job(s, job_id: str) -> TeamJob:
    try:
        j = s.get(TeamJob, uuid.UUID(job_id))
    except ValueError:
        j = None
    if j is None:
        raise HTTPException(404, "there is no such job")
    return j


# ---------- the agents ----------

@router.get("/api/agents")
def team():
    A, sf = _app(), _sf()
    registry.ensure(sf)
    cards = registry.definitions()
    rows = registry.lineage(sf)
    names = {r["did"]: r["agent_id"] for r in rows}
    with sf() as s:
        did = {a: n for a, n in s.query(TeamLog.agent_id, TeamLog.seq).order_by(TeamLog.seq)}  # last entry of each
        last = {e.seq: e.at for e in s.query(TeamLog).filter(TeamLog.seq.in_(did.values() or [0]))}
    out = []
    for r in rows:
        d = cards.get(r["agent_id"])
        if r["status"] != "active":
            continue
        d = d or {"display_name": "Studio", "role": "owner of the keys", "role_description": "Issues the credentials of the orchestrator and signs the note that keeps the log whole.", "tools": []}
        out.append(r | {"name": d["display_name"], "role": d["role"], "about": d["role_description"], "tools": [{"name": t, "does": registry.TOOLS.get(t, t)} for t in d["tools"]],
                        "parent": names.get(r["parent_did"]), "model_job": d.get("model_job"), "input": d.get("input_contract"), "output": d.get("output_contract"),
                        "last_seen": last.get(did.get(r["agent_id"])), "earlier_keys": sum(x["agent_id"] == r["agent_id"] for x in rows) - 1})
    targets = [{"id": p, "platform": O.S.PLATFORM[p], "label": cards[p]["display_name"]} for p in O.POSTS]
    c = A.cfg()
    return {"agents": out, "problems": registry.problems(sf), "recipes": [{"id": k, **v} for k, v in O.RECIPES.items() if not v.get("chief")], "targets": targets,
            "languages": P.languages(c), "producer": {k: (c.get("producer") or {}).get(k) for k in ("long_minutes", "shorts")}}


@router.get("/api/agents/log")
def log_entries(agent: str = "", job: str = "", limit: int = 100):
    with _sf()() as s:
        q = s.query(TeamLog)
        q = q.filter_by(agent_id=agent) if agent else q
        q = q.filter_by(subject=job) if job else q
        return [{"seq": e.seq, "at": e.at, "agent": e.agent_id, "action": e.action, "subject": e.subject, "data": e.data, "hash": e.hash}
                for e in q.order_by(TeamLog.seq.desc()).limit(max(1, min(limit, 500)))]


@router.get("/api/agents/log/check")
def log_check():
    return log.verify(_sf())


# ---------- jobs ----------

def _start(job_id: str) -> None:
    A = _app()
    c = A.cfg()
    threading.Thread(target=O.run, args=(A.session_factory(c), c, job_id, A.workspace_root()), name=f"job-{job_id[:8]}", daemon=True).start()


def _summary(j: TeamJob) -> Dict[str, Any]:
    A = _app()
    return {"id": str(j.id), "recipe": j.recipe, "label": O.RECIPES.get(j.recipe, {}).get("label", j.recipe), "title": j.title, "status": j.status, "error": j.error,
            "created": A.iso(j.created_at), "ended": A.iso(j.ended_at), "steps": len(j.plan or [])}


@router.get("/api/agents/jobs")
def jobs(limit: int = 30):
    with _sf()() as s:
        rows = s.query(TeamJob).order_by(TeamJob.created_at.desc()).limit(max(1, min(limit, 200))).all()
        done = {}
        for (jid,) in s.query(TeamStep.job_id).filter(TeamStep.job_id.in_([j.id for j in rows]), TeamStep.status == "ok"):
            done[jid] = done.get(jid, 0) + 1
        return [_summary(j) | {"done": done.get(j.id, 0)} for j in rows]


@router.post("/api/agents/jobs")
def job_new(r: JobRequest):
    A = _app()
    sf = _sf()
    registry.ensure(sf)
    try:
        job_id = O.create(sf, r, A.workspace_root(), A.cfg())
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    _start(job_id)
    return {"id": job_id}


@router.get("/api/agents/jobs/{job_id}")
def job_one(job_id: str):
    with _sf()() as s:
        j = _job(s, job_id)
        rows = {x.n: x for x in s.query(TeamStep).filter_by(job_id=j.id)}
        steps = []
        for p in j.plan or []:
            x = rows.get(p["n"])
            steps.append({**p, "status": x.status if x else "waiting", "model": x.model if x else None, "seconds": x.seconds if x else None, "attempts": x.attempts if x else 0,
                          "error": x.error if x else None, "did": x.did if x else None, "output": x.output if x else None})
        folder = pathlib.Path(j.folder) if j.folder else None
        files = sorted(str(f.relative_to(folder)) for f in folder.rglob("*") if f.is_file()) if folder and folder.is_dir() else []
        return _summary(j) | {"request": j.request, "steps_done": steps, "files": files, "folder": j.folder}


@router.get("/api/agents/jobs/{job_id}/file")
def job_file(job_id: str, name: str):
    with _sf()() as s:
        j = _job(s, job_id)
    root = pathlib.Path(j.folder or "/nonexistent").resolve()
    f = (root / name).resolve()
    if root not in f.parents or not f.is_file():
        raise HTTPException(404, "there is no such file in this job")
    return PlainTextResponse(f.read_text(encoding="utf-8", errors="replace")[:400000])


@router.post("/api/agents/jobs/{job_id}/stop")
def job_stop(job_id: str):
    with _sf()() as s:
        j = _job(s, job_id)
        if j.status == "paused":
            j.status, j.error = "stopped", "stopped by you"
            s.commit()
        elif j.status in ("running", "waiting"):
            O.stop(job_id)  # the step that runs ends its current question first
        else:
            raise HTTPException(409, "this job is not running")
    return {"ok": True}


@router.post("/api/agents/jobs/{job_id}/go_on")
def job_go_on(job_id: str):
    with _sf()() as s:
        if _job(s, job_id).status not in ("paused", "stopped", "failed"):
            raise HTTPException(409, "there is nothing to go on with")
    _start(job_id)
    return {"ok": True}


# ---------- your version of a text ----------

def _checked(s, job_id: str, task: str) -> TeamStep:
    j = _job(s, job_id)
    st = s.query(TeamStep).filter_by(job_id=j.id, task=task, status="ok").first()
    if j.recipe == "video" or st is None or not (st.output or {}).get("draft"):
        raise HTTPException(404, "there is no finished text at this step")
    return st


def current(out: Dict[str, Any]) -> Dict[str, Any]:
    """The text that counts: yours when you changed it, else the agents'."""
    return out.get("yours") or {"draft": out["draft"], "report": out["report"]}


class Edit(BaseModel):
    task: str
    parts: List[str] = Field(min_length=1)


@router.post("/api/agents/jobs/{job_id}/draft")
def save_edit(job_id: str, b: Edit):
    """Keep your version beside the agents' one, check it by the same rules, and show which sentences you changed."""
    A, sf = _app(), _sf()
    c = A.cfg()
    with sf() as s:
        st = _checked(s, job_id, b.task)
        out = dict(st.output)
        first = Draft.model_validate(out["draft"])
        try:
            d = Draft(platform=first.platform, parts=b.parts, link=first.link, title=first.title, written_by="you")
        except ValueError:
            raise HTTPException(400, "the text is empty")
        job = O._Job(sf, c, job_id, A.workspace_root())
        article = b.task == "check article"
        source = job.findings() if article else job.source()[1]
        box = registry.Toolbox(sf, "qa")
        box.use("qa.check")
        found = qa.check(d, source, O._lint_cfg(c), source_count=len(job.done["research"]["sources"]) if article else 0, private_words=(c.get("writer") or {}).get("private_words") or {})
        r = qa.report(d, found + O._style(d, c), [], model_read=False, note="" if found else "The rules found nothing. No model has read your version, so read it once more yourself.")
        out["yours"] = {"draft": d.model_dump(), "report": r.model_dump(), "at": A.iso(A.now())}
        st.output = out
        s.commit()
        box.note("text_checked", job_id, {"platform": d.platform, "verdict": r.verdict, "text": r.sha256, "problems": len(r.problems), "written_by": "you"})
        return out["yours"] | {"changes": W.changes(first.text, d.text)}


class Send(BaseModel):
    task: str
    reason: str = ""                     # needed when QA said stop
    scheduled_for: Optional[str] = None


@router.post("/api/agents/jobs/{job_id}/queue")
def send(job_id: str, b: Send):
    """Put a text into Approvals. It waits there for your approval like every other post."""
    A, sf = _app(), _sf()
    with sf() as s:
        st = _checked(s, job_id, b.task)
        now_ = current(st.output)
        d, r = Draft.model_validate(now_["draft"]), now_["report"]
        project = (_job(s, job_id).request or {}).get("project")
        if st.output.get("sent", {}).get("text") == r["sha256"]:
            raise HTTPException(409, "this text is in Approvals already")
        if r["verdict"] == "stop" and len(b.reason.strip()) < 5:
            raise HTTPException(409, "QA found serious faults. Correct the text, or say why it goes out as it is.")
    if d.platform in ("substack", "medium", "linkedin_newsletter"):
        raise HTTPException(409, "Articles and newsletters are published from their project. Save the text into a project first.")
    box = registry.Toolbox(sf, "orchestrator")
    box.use("queue.add")
    got = A.queue(A.QueueRequest(posts=[A.PlatformPost(platform=d.platform, text=p) for p in d.parts], general=not project, topic=project or "general-posts", scheduled_for=b.scheduled_for))
    with sf() as s:
        st = _checked(s, job_id, b.task)
        st.output = {**st.output, "sent": {"text": r["sha256"], "at": A.iso(A.now()), "entries": got["entries"]}}
        s.commit()
    box.note("sent_to_approvals", job_id, {"task": b.task, "text": r["sha256"], "verdict": r["verdict"], "reason": b.reason.strip() or None, "asked_by": "you"})
    return got


class Keep(BaseModel):
    task: str
    topic: str


@router.post("/api/agents/jobs/{job_id}/save")
def save(job_id: str, b: Keep):
    """Write the text as a new draft file into a project. An existing file is never overwritten."""
    import yaml
    A, sf = _app(), _sf()
    root, c = A.workspace_root().resolve(), A.cfg()
    with sf() as s:
        st = _checked(s, job_id, b.task)
        d = Draft.model_validate(current(st.output)["draft"])
    folders = {v: k for k, v in ((c.get("layout") or {}).get("platform_folders") or {}).items()}
    top = (root / b.topic).resolve()
    if top.parent != root and root not in top.parents or not top.is_dir():
        raise HTTPException(400, "choose a project that exists")
    folder = top / folders.get(d.platform, d.platform) / "posts"
    folder.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", (d.title or top.name).lower()).strip("-")[:60] or "draft"
    texts = [f"{i + 1}/\n{t}" for i, t in enumerate(d.parts)] if d.platform == "x" and len(d.parts) > 1 else d.parts
    head = {"title": d.title, "platform": d.platform, "date": dt.date.today().isoformat(), "status": "draft", **({"source_url": d.link} if d.link else {})}
    text = "---\n" + yaml.safe_dump(head, sort_keys=False, allow_unicode=True) + "---\n\n" + "\n\n".join(texts) + "\n"
    for k in range(1, 100):
        f = folder / f"{dt.date.today().isoformat()}-{slug}{'' if k == 1 else f'-{k}'}.md"
        try:
            with f.open("x", encoding="utf-8") as out:
                out.write(text)
            break
        except FileExistsError:
            continue
    with A.db() as s:
        s.add(A.ledger.AuditEvent(actor="studio", action="file_created", entity_type="file", entity_id=str(f.relative_to(root))[:255], after={"from_job": job_id}))
        s.commit()
    return {"path": str(f.relative_to(root))}


# ---------- maintenance ----------

@router.post("/api/agents/maintenance")
def maintenance():
    """QA reads the newest drafts in the content folder by the rules. It changes nothing and lists what it would look at."""
    from studio_api.writing import _platform_of, front_matter
    A = _app()
    c, root = A.cfg(), A.workspace_root().resolve()
    files = []
    for f in root.glob("*/" + (c.get("layout") or {}).get("posts_glob", "*/posts/*.md")):
        try:
            if str(front_matter(f.read_text(encoding="utf-8"))[0].get("status") or "draft") in ("draft", "ready", "review"):
                files.append((f.stat().st_mtime, f, _platform_of(f, root / f.relative_to(root).parts[0], c)))
        except (OSError, UnicodeDecodeError, ValueError):
            continue
    files.sort(key=lambda x: -x[0])
    most = int((c.get("agents") or {}).get("maintenance_posts", 40))
    return {"read": min(len(files), most), "drafts": len(files), "found": O.maintain(_sf(), c, root, [(f, p) for _, f, p in files])}


# ---------- consent ----------

class Consent(BaseModel):
    person: str = Field(min_length=2, max_length=128)
    use: str
    given_by: str = Field(min_length=2, max_length=128)
    given_on: dt.date
    proof: str = Field(min_length=5)
    limits: Optional[str] = None


@router.get("/api/agents/consents")
def consents():
    with _sf()() as s:
        return [{k: getattr(x, k) for k in ("person", "use", "given_by", "given_on", "proof", "limits", "withdrawn_on")} | {"id": str(x.id)}
                for x in s.query(TeamConsent).order_by(TeamConsent.person, TeamConsent.created_at)]


@router.post("/api/agents/consents")
def consent_new(b: Consent):
    if b.use not in ("voice", "face"):
        raise HTTPException(400, "consent is for a voice or a face")
    if b.given_on > dt.date.today():
        raise HTTPException(400, "that day is still to come")
    A = _app()
    with A.db() as s:
        s.add(TeamConsent(**b.model_dump() | {"person": b.person.strip(), "given_on": b.given_on.isoformat()}))
        s.add(A.ledger.AuditEvent(actor="you", action="consent_recorded", entity_type="consent", entity_id=b.person.strip(), after={"use": b.use, "given_by": b.given_by}))
        s.commit()
    return {"ok": True}


@router.post("/api/agents/consents/{cid}/withdraw")
def consent_withdraw(cid: str):
    A = _app()
    with A.db() as s:
        try:
            x = s.get(TeamConsent, uuid.UUID(cid))
        except ValueError:
            x = None
        if x is None:
            raise HTTPException(404, "there is no such consent")
        x.withdrawn_on = x.withdrawn_on or dt.date.today().isoformat()
        s.add(A.ledger.AuditEvent(actor="you", action="consent_withdrawn", entity_type="consent", entity_id=x.person, after={"use": x.use}))
        s.commit()
    return {"ok": True}


@router.post("/api/agents/jobs/{job_id}/video_check")
def video_check(job_id: str):
    """Look again at the consents and the rules, for example after you recorded a yes. Writes or removes the hand-off file."""
    A, sf = _app(), _sf()
    with sf() as s:
        st = s.query(TeamStep).filter_by(job_id=_job(s, job_id).id, task="check video", status="ok").first()
        if st is None:
            raise HTTPException(404, "this job has no finished video plan")
        _, problems, blocked, files = O.finish_video(O._Job(sf, A.cfg(), job_id, A.workspace_root()))
        rep = dict(st.output["report"])
        rest = [p for p in rep["problems"] if p.get("kind") != "rule" or p.get("found_by") != "code" or not p.get("serious")]
        rep["verdict"] = "stop" if blocked or any(problems.values()) or any(p.get("serious") for p in rest) else "look" if rest else "clean"
        st.output = {**st.output, "blocked": blocked, "files": files, "report": rep}
        s.commit()
        return {"blocked": blocked, "problems": problems, "files": files, "verdict": rep["verdict"]}
