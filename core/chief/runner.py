"""The chief's runs: decide, run the steps one at a time, decide again, until it asks, reports or stops.

A run is a background thread like a team job. One run works at a time (the model server is shared); others wait.
Every decision goes to plan.json and every step to steps/NN.json in the run folder, so a coding agent (or you) can read
what happened without the app. A run can be stopped: between steps at once, inside a team job after its current step.
Nothing here publishes; a plan that names a draft or public tool ends the run with "needs you".
"""
from __future__ import annotations

import json
import pathlib
import re
import threading
import time
import traceback
import uuid
from typing import Any, Dict, List, Optional

from db.chief import ChiefRun, ChiefStep

from chief import doctor, planner as P, store, tools as T

_RUN = threading.Lock()
_STOP: set = set()
_JOBS: Dict[str, str] = {}   # run id -> the team job it is waiting on
_RUN_OWNER: Dict[str, bool] = {}   # runs whose thread holds the lock right now


def start(sf, cfg: Dict[str, Any], root: Optional[pathlib.Path], run_id: str, catalogue=None) -> threading.Thread:
    t = threading.Thread(target=run, args=(sf, cfg, run_id, root, catalogue), name=f"chief-{run_id[:8]}", daemon=True)
    t.start()
    return t


def stopped(run_id: str) -> bool:
    return run_id in _STOP


def stop(sf, run_id: str) -> str:
    """Stop a run. Returns its status after the call. Raises ValueError when it has ended already."""
    with sf() as s:
        r = store.get_run(s, run_id)
        if r is None:
            raise LookupError("there is no such run")
        if r.status in store.ENDED:
            raise ValueError("this run has ended already")
        _STOP.add(run_id)
        idle = r.status in ("waiting", "asking") and not _RUN_OWNER.get(run_id)
    if idle:  # no thread works on it: end it here
        _STOP.discard(run_id)
        return _finish(sf, run_id, "stopped", "Stopped by you.")
    job = _JOBS.get(run_id)
    if job:
        from team import orchestrator as O
        O.stop(job)
    return "stopping"


def answer(sf, run_id: str, text: str) -> None:
    """Your answer to the chief's question. The run then goes on (start it again)."""
    with sf() as s:
        r = store.get_run(s, run_id)
        if r is None:
            raise LookupError("there is no such run")
        if r.status != "asking":
            raise ValueError("this run has no open question")
        r.status, r.question = "waiting", None
        s.commit()
    store.say(sf, run_id, "you", "answer", text.strip())


def recover(sf) -> int:
    """After a restart: runs that were working are marked as broken off."""
    with sf() as s:
        rows = s.query(ChiefRun).filter(ChiefRun.status.in_(("waiting", "planning", "running"))).all()
        for r in rows:
            r.status, r.error, r.ended_at = "stopped", "Farocast was closed while this ran. Send the request again.", store.now()
        for x in s.query(ChiefStep).filter(ChiefStep.status.in_(("running", "waiting"))).all():
            x.status, x.detail = "stopped", x.detail or "Farocast was closed while this ran."
        s.commit()
        return len(rows)


def _doctor(sf, run_id: str, entries: List[Dict[str, Any]], step: Optional[int] = None) -> None:
    """Keep what the doctor said on the run, once per cause."""
    if not entries:
        return
    with sf() as s:
        r = store.get_run(s, run_id)
        have = list(r.doctor or [])
        for e in entries:
            e = e | ({"step": step} if step else {})
            if not any(h["code"] == e["code"] and h["say"] == e["say"] for h in have):
                have.append(e)
        r.doctor = have
        s.commit()


def earlier_view(s, r: ChiefRun) -> Dict[str, Any]:
    """An earlier run of the same conversation, as the planner reads it: the request, the steps that worked with the
    files and articles they gave, and the report."""
    res = _results(pathlib.Path(r.folder)) if r.folder else {}
    steps = []
    for x in store.steps(s, str(r.id)):
        if x.status != "ok":
            continue
        got = res.get(x.n) or {}
        steps.append({"n": x.n, "tool": x.tool, "args": x.args, "summary": x.summary, "qa": x.qa or [],
                      "gives": {k: got[k] for k in ("main_article", "texts", "job_id") if got.get(k)}})
    return {"id": str(r.id), "request": r.request, "status": r.status, "report": r.report or "", "steps": steps}


def _set(sf, run_id: str, **kv) -> None:
    with sf() as s:
        r = store.get_run(s, run_id)
        for k, v in kv.items():
            setattr(r, k, v)
        s.commit()


def _done_steps(s, run_id: str) -> List[Dict[str, Any]]:
    return [store.step_view(x) for x in store.steps(s, run_id) if x.status in ("ok", "failed")]


def _steps_md(done: List[Dict[str, Any]]) -> str:
    if not done:
        return "No step ran."
    out = []
    for s in done:
        line = f"{s['n']}. {s['tool']} {json.dumps(s['args'], ensure_ascii=False, default=str)}: {s['status']}"
        if s.get("error_code"):
            line += f" ({s['error_code']}: {T._cut(s.get('detail'), 300)})"
        out.append(line + (f"\n   {T._cut(s['summary'], 600)}" if s.get("summary") else ""))
        out += [f"   - {f}" for f in (s.get("files") or [])[:20]]
    return "\n".join(out)


BLIND = ("team.check", "team.revise")   # without against_path these QA a text against itself, so its facts go unchecked


def qa_stops(done: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Texts whose latest QA verdict is stop. A later check or repair of the same kind of text (platform) counts instead,
    unless it could not see the article: a check without against_path never clears a stop (a
    check without the article said "look" on a post whose numbers QA had just found wrong)."""
    last: Dict[str, Dict[str, Any]] = {}
    for s in done:
        if s["status"] != "ok" and s.get("error_code") != "team_paused":
            continue
        args = s.get("args") or {}
        blind = s.get("tool") in BLIND and not args.get("against_path")
        for q in s.get("qa") or []:
            key = _SAME.get(q.get("platform") or "", q.get("platform")) or q["task"]
            was = last.get(key) or {}
            # a second look at the very text QA stopped is not a repair (the revise said stop, a check of
            # the same file a minute later said look); only a new text, from a repair or from you, clears a stop
            same_text = s.get("tool") == "team.check" and args.get("source_path") and args.get("source_path") == was.get("file")
            if (blind or same_text) and q["verdict"] != "stop" and was.get("verdict") == "stop":
                continue
            last[key] = q | {"step": s["n"]}
    return [q for q in last.values() if q["verdict"] == "stop"]


_SAME = {"xthread": "x", "twitter": "x", "newsletter": "linkedin_newsletter"}   # one kind of text, two names


def _fix_first(stops: List[Dict[str, Any]], said: str = "") -> str:
    out = ["Fix first. QA found serious faults, so nothing goes to Approvals yet:"]
    for q in stops:
        out.append(f"- {q.get('platform') or q['task']} (step {q['step']}): " + ("; ".join(q.get("serious") or []) or "see the QA file"))
        if q.get("file"):
            out.append(f"  text: {q['file']}" + (f", QA: {q['qa_file']}" if q.get("qa_file") else ""))
    if any(str(q.get("file") or "").count("/video/") for q in stops):
        out.append("Video scripts are corrected in Studio > Agents (the producer's job); the chief cannot repair them.")
    if any(not str(q.get("file") or "").count("/video/") for q in stops):
        out.append("Correct the text in Studio > Agents, or ask me to repair it, then send it to Approvals yourself.")
    return "\n".join(out) + (f"\n\n{said.strip()}" if said.strip() else "")


def _finish(sf, run_id: str, status: str, report: str, error: Optional[str] = None) -> str:
    with sf() as s:
        r = store.get_run(s, run_id)
        done = [store.step_view(x) for x in store.steps(s, run_id)]
        request, folder = r.request, pathlib.Path(r.folder)
        notes = list(r.doctor or [])
    md = f"# Chief run {run_id[:8]}: {status}\n\nRequest: {request}\n\n{report.strip()}\n"
    if error:
        md += f"\nError: {error}\n"
    md += f"\n## Steps\n\n{_steps_md(done)}\n"
    if notes:
        md += "\n## Doctor\n\n" + "\n".join(f"- {n['code']}" + (f" (step {n['step']})" if n.get("step") else "") + f": {n['say']} Next: {n['next']}." for n in notes) + "\n"
    store.write_text(folder / "report.md", md)
    _give_back(sf, run_id)
    _set(sf, run_id, status=status, report=report.strip(), error=error, ended_at=store.now(), question=None)
    store.say(sf, run_id, "chief", "report" if status in ("done", "needs_you", "fix_first") else "note", report.strip() + (f"\n\n{error}" if error and error not in report else ""))
    return status


def _give_back(sf, run_id: str) -> None:
    """Queue items this run took and did not finish go back to the queue when it ends, so they wait for nobody."""
    from db.workqueue import WorkItem
    try:
        with sf() as s:
            for row in s.query(WorkItem).filter_by(claimed_by=T.holder(run_id)):
                row.claimed_by, row.lease_until = None, None
            s.commit()
    except Exception:  # noqa: BLE001  (a database without the queue table has nothing to give back)
        pass


def run(sf, cfg: Dict[str, Any], run_id: str, root: Optional[pathlib.Path], catalogue=None) -> str:
    """Work on a run until it asks, ends or is stopped. Returns its status."""
    with _RUN:
        _RUN_OWNER[run_id] = True
        try:
            with sf() as s:
                r = store.get_run(s, run_id)
                if r is None or r.status != "waiting":
                    return r.status if r else "gone"
            if stopped(run_id):
                return _finish(sf, run_id, "stopped", "Stopped by you before it began.")
            return _loop(sf, cfg, run_id, root, catalogue or T.CATALOGUE)
        except Exception as exc:  # the reason belongs in the run, not only in a terminal
            traceback.print_exc()
            return _finish(sf, run_id, "failed", "The run broke off with an error in Farocast itself.", f"{type(exc).__name__}: {str(exc)[:400]}")
        finally:
            _STOP.discard(run_id)
            _JOBS.pop(run_id, None)
            _RUN_OWNER.pop(run_id, None)


def _loop(sf, cfg: Dict[str, Any], run_id: str, root: Optional[pathlib.Path], cat: Dict[str, T.Tool]) -> str:
    conf = cfg.get("chief") or {}
    max_rounds, max_steps = int(conf.get("max_rounds", 6)), int(conf.get("max_steps", 12))
    while True:
        if stopped(run_id):
            return _finish(sf, run_id, "stopped", "Stopped by you.")
        with sf() as s:
            r = store.get_run(s, run_id)
            request, rounds, folder = r.request, r.rounds or 0, pathlib.Path(r.folder)
            talk = [{"kind": m.kind, "text": m.text} for m in store.messages(s, run_id) if m.kind in ("question", "answer")]
            done = _done_steps(s, run_id)
            n_all = len(store.steps(s, run_id))
            earlier = [earlier_view(s, x) for x in store.chain(s, r)]
        if rounds >= max_rounds:
            return _finish(sf, run_id, "failed", "The chief stopped before the model closed the run. What the steps found is listed below.",
                           f"the model took {max_rounds} decisions without a report (chief.max_rounds)")
        _set(sf, run_id, status="planning")
        ctx = T.Ctx(sf=sf, cfg=cfg, root=root, folder=folder / "files" / "plan", stopped=lambda: stopped(run_id))
        entry: Dict[str, Any] = {"round": rounds + 1, "at": store.now().isoformat()}
        try:
            d, attempts = P.decide(request, talk, done, ctx, cat, first=n_all + 1, earlier=earlier)
        except P.PlanError as exc:
            store.add_decision(folder, entry | {"kind": "refused", "error": str(exc), "attempts": exc.attempts})
            _set(sf, run_id, rounds=rounds + 1)
            return _finish(sf, run_id, "failed", "The model's plan could not be used.", str(exc))
        except RuntimeError as exc:  # no model answered
            store.add_decision(folder, entry | {"kind": "no_model", "error": str(exc), "route": getattr(exc, "route", [])})
            _doctor(sf, run_id, doctor.from_route(getattr(exc, "route", []), None) + [doctor.advise("no_model", str(exc))])
            return _finish(sf, run_id, "failed", "No model answered, so nothing was planned.", str(exc)[:600])
        store.add_decision(folder, entry | {"kind": d.kind, "model": d.model, "route": d.route, "text": d.text, "note": d.note, "gated": d.gated,
                                            "steps": [{"tool": x.tool.name, "args": x.args.model_dump(), "why": x.why} for x in d.steps],
                                            "attempts": attempts})
        _set(sf, run_id, rounds=rounds + 1, model=(d.model or "")[:128] or None)
        _doctor(sf, run_id, doctor.from_route(d.route, d.model))
        if stopped(run_id):
            return _finish(sf, run_id, "stopped", "Stopped by you.")
        if d.kind == "ask":
            q = T.plain(d.text, cat)
            _set(sf, run_id, status="asking", question=q)
            store.say(sf, run_id, "chief", "question", q)
            return "asking"
        d.text = T.plain(T.fill_text(d.text, _results(folder), root), cat)
        stops = qa_stops(done)
        if d.kind == "done":
            # the model's own report may call a stopped text ready, so a fix-first report is written by code
            return _finish(sf, run_id, "fix_first", _fix_first(stops) + made(folder)) if stops else _finish(sf, run_id, "done", d.text + wrong_paths(d.text) + made(folder))
        if d.kind == "gate" and stops:  # QA said stop: the faults come before any approval
            return _finish(sf, run_id, "fix_first", _fix_first(stops))
        if d.kind == "gate":
            wants = "; ".join(f"{T.label(x.tool.name, cat)}: {getattr(x.args, 'what', '') or x.why}" for x in d.steps if x.tool.name in d.gated)
            found = "".join(f"\n- {T.label(x['tool'], cat)}: {T._cut(T.plain(x.get('summary') or x.get('detail') or '', cat), 400)}" for x in done)
            return _finish(sf, run_id, "needs_you",
                           f"This needs your approval in Studio ({wants}). The chief does not publish, schedule, upload or put drafts "
                           "on platforms. Read what the steps made in Studio > Agents (QA's verdict included), and send it to "
                           "Approvals yourself when it is ready." + (f"\n\nWhat the steps found:{found}" if found else ""))
        seen = {f"{x['tool']} {json.dumps(x['args'], sort_keys=True, default=str)}" for x in done if x["status"] == "ok"}
        new = [x for x in d.steps if x.key() not in seen]
        if not new:
            return _finish(sf, run_id, "done", "The model planned only steps that had already run, so the chief closed the run. "
                                               "What the steps found is listed below.")
        room = max_steps - len(done)
        if room <= 0:
            return _finish(sf, run_id, "failed", "The run reached its limit of steps.", f"{max_steps} steps (chief.max_steps)")
        new = new[:room]
        with sf() as s:
            rows = []
            for i, x in enumerate(new):
                row = ChiefStep(run_id=uuid.UUID(run_id), n=n_all + i + 1, round=rounds + 1, tool=x.tool.name, risk=x.tool.risk,
                                args=x.args.model_dump(), why=x.why, status="waiting", files=[])
                s.add(row)
                rows.append(row)
            s.commit()
            ids = [r.id for r in rows]
        _set(sf, run_id, status="running")
        for i, (x, sid) in enumerate(zip(new, ids)):
            if stopped(run_id):
                _mark(sf, ids[i:], "stopped")
                return _finish(sf, run_id, "stopped", "Stopped by you.")
            ok = _step(sf, cfg, run_id, root, folder, sid, x)
            if not ok:
                _mark(sf, ids[i + 1:], "skipped")
                if stopped(run_id):
                    return _finish(sf, run_id, "stopped", "Stopped by you.")
                break


def _mark(sf, ids, status: str) -> None:
    with sf() as s:
        for i in ids:
            s.get(ChiefStep, i).status = status
        s.commit()


def wrong_paths(text: str) -> str:
    """A note on files the model's report names that do not exist (a live run put a revised text in the folder of the
    first job). The list `made` writes is the one to trust."""
    bad = sorted({p.rstrip(".,;:)") for p in re.findall(r"(/[\w./-]+\.(?:md|txt|json|srt|mp4|wav|png))", text or "")
                  if not pathlib.Path(p.rstrip(".,;:)")).exists()})
    return ("\n\nThe report above names files that do not exist: " + "; ".join(bad) + ". The list below is right.") if bad else ""


def made(folder: pathlib.Path) -> str:
    """Where the texts of the run's team jobs are, written by code under the model's report (the
    report put the outline "in the project folder"; team files stay in the job's folder until you save them)."""
    lines = []
    for n, r in sorted(_results(folder).items()):
        for f in r.get("texts") or []:
            lines.append(f"- {pathlib.Path(f).name} (step {n}, team job {str(r.get('job_id', ''))[:8]}): {f}")
    return ("\n\nWhat the steps made (open it in Studio > Agents; nothing is in a project folder until you save it there):\n" + "\n".join(lines)) if lines else ""


def _results(folder: pathlib.Path) -> Dict[int, Dict[str, Any]]:
    out = {}
    for f in sorted((folder / "steps").glob("*.json")):
        try:
            got = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if got.get("ok") and isinstance(got.get("result"), dict):
            out[int(got["n"])] = got["result"]
    return out


def _resolved(folder: pathlib.Path, x: P.Step, ctx: T.Ctx) -> Optional[T.ToolResult]:
    """Fill in the references to earlier steps ("$step1.main_article") and check the arguments as they now are. None when
    the step may run (x.args then holds the values), else the failed result."""
    raw = x.args.model_dump()
    if not T.refs_in(raw):
        return None
    try:
        x.args = x.tool.args.model_validate(T.resolve(raw, _results(folder)))
    except ValueError as exc:  # pydantic's ValidationError is a ValueError too
        return T.fail("bad_reference", f"{x.tool.name}: {str(exc)[:600]}")
    try:
        if x.tool.check:
            x.tool.check(ctx, x.args)
    except ValueError as exc:  # the reference was fine; the tool refuses what it names
        return T.fail("bad_input", f"{x.tool.name}: {str(exc)[:600]}")
    return None


def _step(sf, cfg, run_id: str, root, folder: pathlib.Path, sid, x: P.Step) -> bool:
    with sf() as s:
        row = s.get(ChiefStep, sid)
        row.status, row.started_at = "running", store.now()
        n = row.n
        s.commit()
    with sf() as s:
        request = store.get_run(s, run_id).request
    ctx = T.Ctx(sf=sf, cfg=cfg, root=root, folder=folder / "files" / f"{n:02d}", stopped=lambda: stopped(run_id),
                on_job=lambda job: _JOBS.__setitem__(run_id, job), request=request, run_id=run_id)
    t0 = time.time()
    res = _resolved(folder, x, ctx)
    if res is None:
        with sf() as s:
            s.get(ChiefStep, sid).args = x.args.model_dump()  # the values the references named
            s.commit()
        res = T.call(x.tool, x.args, ctx)
    _JOBS.pop(run_id, None)
    out = res.result if isinstance(res.result, dict) else {"value": res.result}
    summary = out.get("summary") or (T._cut(json.dumps(out, ensure_ascii=False, default=str), 600) if out.get("value") is not None else "")
    files = [str(f) for f in (out.get("files") or [])]
    status = "ok" if res.ok else ("stopped" if stopped(run_id) else "failed")
    with sf() as s:
        row = s.get(ChiefStep, sid)
        row.status, row.summary, row.files, row.error_code, row.detail = status, summary, files, res.error_code, res.detail or None
        row.job_id, row.qa = out.get("job_id"), out.get("qa") or None
        n = row.n
        row.seconds, row.ended_at = round(time.time() - t0, 1), store.now()
        s.commit()
        view = store.step_view(row)
    body = json.dumps(out, ensure_ascii=False, default=str)
    limit = int((cfg.get("chief") or {}).get("result_chars", 200000))
    platform = getattr(x.args, "platform", "") or ""
    advice = [] if res.ok or status == "stopped" else [doctor.advise(res.error_code, res.detail, platform=platform)]
    advice += [doctor.advise("qa_stop", "; ".join(q.get("serious") or [])[:300], platform=q.get("platform") or q["task"]) for q in out.get("qa") or [] if q.get("verdict") == "stop"]
    _doctor(sf, run_id, advice, step=n)
    store.write_json(folder / "steps" / f"{n:02d}.json", view | {"ok": res.ok, "doctor": advice, "result": out if len(body) <= limit else body[:limit] + " ...(cut)"})
    return res.ok
