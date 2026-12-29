"""The orchestrator: picks the steps of a job from a fixed recipe, runs one agent after the other, and stops for you.

No model plans anything here. Each step stores its checked result, and the next one reads that result. After a text
is written, QA checks it; what needs new words goes back to the agent who wrote it, and the new text is checked again. When a text
that others build on has serious faults, the job pauses there. Nothing is ever published: the end of every job is "needs you".
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re
import threading
import time
import traceback
import uuid
from typing import Any, Dict, List, Optional, Tuple

from agent import heavy
from agent_card import credentials as cred
from db.agents import TeamJob, TeamStep

from materials import agents as L
from team import producer as P, qa, registry, specialists as S
from team.contracts import Draft, JobRequest, Outline, QaReport, ResearchNotes

POSTS = ("linkedin", "newsletter", "xthread", "captions")
RECIPES: Dict[str, Dict[str, Any]] = {
    "article": {"label": "Article from an idea", "from": "idea",
                "help": "Research, outline and a first draft of a long article, checked by QA."},
    "article_and_posts": {"label": "Article and posts from an idea", "from": "idea",
                          "help": "The same, then the posts for the platforms you choose. It pauses if the article has serious faults."},
    "posts": {"label": "Posts from an article", "from": "text", "help": "One text per platform from an article you already have."},
    "outline": {"label": "Research and outline only", "from": "idea", "help": "Sources, findings and a plan for the piece. No draft."},
    "video": {"label": "Video scripts from a text", "from": "text",
              "help": "A long script with chapters and several short ones, with the narration and a file for the renderer. Nothing is rendered."},
    "check": {"label": "Check a text", "from": "text", "help": "Only QA: rules first, then a reading against the writer profile."},
    "revise": {"label": "Repair a text", "from": "text", "chief": True,
               "help": "QA checks a text, the agent who writes that kind of text repairs what QA found, and QA checks it again."},
}
WRITERS = ("linkedin", "newsletter", "xthread", "captions", "article")  # who may repair a text in a revise job
_RUN = threading.Lock()  # one job at a time: the model server is slow and shared
_STOP: set = set()


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def plan(r: JobRequest, cfg: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """The steps of a request. Raises ValueError with a plain sentence when something is missing."""
    if r.recipe not in RECIPES:
        raise ValueError("there is no such kind of job")
    needs = RECIPES[r.recipe]["from"]
    if needs == "idea" and len(r.topic.split()) < 2:
        raise ValueError("say in a few words what the piece is about")
    if r.recipe == "video":
        o = r.options
        if (o.get("language") or "en") not in P.languages(cfg) or (o.get("look") or "pictures") not in ("pictures", "face", "podcast"):
            raise ValueError("choose a language and a look from the list")
        if ((o.get("voice") or {}).get("engine") or "none") not in ("none", "recorded", "clone"):
            raise ValueError("choose a voice from the list")
    if needs == "text" and not (r.source_path or (r.source_text or "").strip()):
        raise ValueError("choose an article or paste a text")
    chosen = [p for p in POSTS if p in (r.options.get("platforms") or POSTS[:3])]
    if r.recipe in ("posts", "article_and_posts") and not chosen:
        raise ValueError("choose at least one platform")
    steps: List[Tuple[str, str]] = []
    if needs == "idea":
        steps += [("research", "research"), ("outline", "outline")]
    if r.recipe in ("article", "article_and_posts"):
        steps += [("article", "article"), ("qa", "check article")]
    if r.recipe in ("posts", "article_and_posts"):
        for p in chosen:
            steps += [(p, p), ("qa", f"check {p}")]
    if r.recipe == "check":
        steps += [("qa", "check text")]
    if r.recipe == "revise":
        if (r.options.get("writer") or "linkedin") not in WRITERS:
            raise ValueError("choose who writes this kind of text: " + ", ".join(WRITERS))
        steps += [("qa", "revise text")]
    if r.recipe == "video":
        steps += [("producer", "long video"), ("producer", "shorts"), ("qa", "check video")]
    return [{"n": i + 1, "agent": a, "task": t} for i, (a, t) in enumerate(steps)]


def _real_link(*urls: Any) -> Optional[str]:
    """The first web address among these; a placeholder such as "[SUBSTACK LINK]" in an unpublished article is no link."""
    return next((str(u).strip() for u in urls if u and str(u).strip().startswith(("https://", "http://"))), None)


def _title(name: str, root: Optional[pathlib.Path]) -> str:
    """A file named as a topic or source reads as its front-matter title or first heading, else its name without date and
    hyphens; any other topic stays."""
    if not re.search(r"\.(md|txt)$", name.strip()):
        return name
    f = pathlib.Path(name).expanduser()
    f = f if f.is_absolute() or root is None else root / f
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[:80]
    except OSError:
        lines = []
    front = lines[1:lines.index("---", 1)] if lines[:1] == ["---"] and "---" in lines[1:] else []
    head = next((x[6:].strip().strip("\"'") for x in front if x.startswith("title:")), "") \
        or next((x.lstrip("# ").strip() for x in lines if x.startswith("# ")), "")
    return head or re.sub(r"^\d{4}-\d{2}-\d{2}-", "", f.stem).replace("-", " ").strip().capitalize()


def create(sf, r: JobRequest, root: Optional[pathlib.Path] = None, cfg: Optional[Dict[str, Any]] = None) -> str:
    steps = plan(r, cfg)
    if r.source_path:
        _source_file(root, r.source_path)
    title = _title(r.topic, root) if r.topic else _title(r.source_path, root) if r.source_path else " ".join((r.source_text or "").split()[:9])
    with sf() as s:
        made = next((m for x in (r.topic, r.source_path, (r.options or {}).get("made_from"), (r.source_text or "")[:300].strip()) if x and (m := re.search(r"/jobs/([0-9a-f-]{36})/([^/]+)\.md$", x))), None)
        if made and (parent := s.get(TeamJob, uuid.UUID(made.group(1)))):  # a draft of another job reads as that job and the draft's name
            title = f"{parent.title}, {made.group(2)}"
        j = TeamJob(recipe=r.recipe, title=title[:255], request=r.model_dump(), plan=steps, status="waiting")
        s.add(j)
        s.commit()
        return str(j.id)


def _source_file(root: Optional[pathlib.Path], rel: str) -> pathlib.Path:
    base = pathlib.Path(root or ".").resolve()
    f = (base / rel).resolve()
    if base not in f.parents or not f.is_file() or f.suffix.lower() not in (".md", ".txt", ".markdown"):
        raise ValueError("choose a text file inside the content folder")
    return f


def folder_for(cfg, job_id: str) -> pathlib.Path:
    import cf_config
    d = (cfg.get("agents") or {}).get("drafts_dir")
    base = pathlib.Path(d).expanduser() if d else pathlib.Path(cf_config.cf_home()) / "agents" / "jobs"
    f = base / job_id
    (f / "sources").mkdir(parents=True, exist_ok=True)
    return f


def stop(job_id: str) -> None:
    _STOP.add(job_id)


def recover(sf) -> int:
    """After a restart: jobs that were running are marked as broken off. They can be taken up again where they stopped."""
    with sf() as s:
        rows = s.query(TeamJob).filter(TeamJob.status == "running").all()
        for j in rows:
            j.status, j.error = "stopped", "Farocast was closed while this ran. Go on takes it up again."
        for st in s.query(TeamStep).filter_by(status="running").all():
            st.status = "failed"
        s.commit()
        return len(rows)


class _Job:
    def __init__(self, sf, cfg, job_id: str, root: pathlib.Path):
        self.sf, self.cfg, self.id, self.root = sf, cfg, job_id, root
        self.folder = folder_for(cfg, job_id)
        self.boss = registry.Toolbox(sf, "orchestrator")
        with sf() as s:
            j = s.get(TeamJob, uuid.UUID(job_id))
            self.request, self.steps = JobRequest.model_validate(j.request), list(j.plan)
            self.done = {st.task: st.output for st in s.query(TeamStep).filter_by(job_id=j.id, status="ok").all()}

    # ---- what the steps read ----

    def source(self) -> Tuple[str, str, Optional[str], int]:
        """(title, text, link, number of sources) of what the posts are written from."""
        self.boss.use("source.read")
        if "article" in self.done:
            d = Draft.model_validate(self.done.get("check article", {}).get("draft") or self.done["article"])
            return d.title or self.request.topic, d.text, self.request.link, len(self.done["research"]["sources"])
        if self.request.source_path:
            from studio_api.writing import front_matter
            head, body = front_matter(_source_file(self.root, self.request.source_path).read_text(encoding="utf-8"))
            link = _real_link(self.request.link, head.get("substack_url"), head.get("medium_url"))
            return str(head.get("title") or pathlib.Path(self.request.source_path).stem), body, link, 0
        text = self.request.source_text or ""
        return self.request.topic or " ".join(text.split()[:9]), text, self.request.link, 0

    def findings(self) -> str:
        n = ResearchNotes.model_validate(self.done["research"])
        return "\n".join([f"{f.text} {f.sources}" for f in n.findings] + [f"[{s.n}] {' '.join(s.authors)} {s.title} {s.year} {s.venue} {s.url} {s.snippet}" for s in n.sources]
                         + [self.request.topic, self.request.notes])

    def ctx(self, agent: str) -> S.Ctx:
        return S.Ctx(box=registry.Toolbox(self.sf, agent), cfg=self.cfg, sf=self.sf, folder=self.folder, job_id=self.id, project=self.request.project,
                     stopped=lambda: self.id in _STOP)

    # ---- the steps ----

    def do(self, agent: str, task: str, c: S.Ctx) -> Any:
        if task == "research":
            return S.research(c, self.request.topic, self.request.notes)
        if task == "outline":
            return S.outline(c, self.request.topic, ResearchNotes.model_validate(self.done["research"]), self.request.notes)
        if task == "article":
            return S.article(c, Outline.model_validate(self.done["outline"]), ResearchNotes.model_validate(self.done["research"]))
        if task in POSTS:
            title, text, link, _ = self.source()
            return S.post(c, title, text, link)
        if task in ("long video", "shorts"):
            return self.video(c, task)
        if task == "check video":
            return self.check_video(c)
        if task == "revise text":
            return self.revise(c)
        if task.startswith("check "):
            return self.check(c, task[6:])
        raise ValueError(f"no agent knows the task {task}")

    def video(self, c: S.Ctx, task: str) -> Dict[str, Any]:
        c.box.use("source.read")
        title, text, link, _ = self.source()
        cut = text[: int(c.settings.get("source_chars", 24000))]
        lang = self.request.options.get("language") or "en"
        system = f"{c.box.prompt}\n\n{c.profile('youtube', title + ' ' + cut[:3000])}"
        plan = P.start(self.request, title, text, link)
        if task == "long video":
            got = [P.long_video(c, plan, cut, lang, system)]
        else:
            got = P.shorts(c, plan, cut, lang, system, max(1, min(8, int(self.request.options.get("shorts") or (self.cfg.get("producer") or {}).get("shorts", 3)))))
        c.box.use("draft.write")
        return {"videos": [v.model_dump() for v in got]}

    def check_video(self, c: S.Ctx) -> Dict[str, Any]:
        """Rules for videos, then the usual QA reading of everything that is said. Nobody rewords it here: QA reports, you decide."""
        c.box.use("library.read")  # credit lines and permissions are looked up as they are now
        plan, problems, blocked, files = finish_video(self)
        _, text, _, _ = self.source()
        said = ["\n".join(x.say for sc in v.scenes for x in sc.lines) for v in plan.videos]  # only what is spoken; slide numbers are ours
        r = review(c, Draft(platform="youtube", parts=said, title=plan.source_title, written_by="producer"), text, None)
        rep = QaReport.model_validate(r["report"])
        rep.problems = [qa.Problem(kind="rule", what=x, serious=True, part=i) for i, v in enumerate(plan.videos) for x in problems[v.id]] + rep.problems
        rep.verdict = "stop" if blocked or any(p.serious for p in rep.problems) else rep.verdict
        return {"draft": r["draft"], "report": rep.model_dump(), "plan": plan.model_dump(), "blocked": blocked, "files": files, "library_used": _used(plan)}

    def revise(self, c: S.Ctx) -> Dict[str, Any]:
        """QA on a text you name, with its kind of writer to repair what QA finds (the chief asks for this when QA said stop)."""
        title, text, link, _ = self.source()
        writer = self.request.options.get("writer") or "linkedin"
        parts = [p for p in re.split(r"\n\s*\n", text) if p.strip()] if writer == "xthread" else [text]
        d = Draft(platform=S.PLATFORM[writer], parts=parts, link=link, title=title, written_by=writer)
        return review(c, d, str(self.request.options.get("against") or text), self.ctx(writer))

    def check(self, c: S.Ctx, what: str) -> Dict[str, Any]:
        if what == "text":
            title, text, link, _ = self.source()
            d = Draft(platform=self.request.options.get("platform") or "substack", parts=[text], link=link, title=title, written_by="you")
            return review(c, d, str(self.request.options.get("against") or text), None)
        d = Draft.model_validate(self.done[what])
        if what == "article":
            return review(c, d, self.findings(), self.ctx("article"), sources=len(self.done["research"]["sources"]))
        return review(c, d, self.source()[1], self.ctx(d.written_by))


def finish_video(job: _Job) -> Tuple[P.VideoPlan, Dict[str, List[str]], List[str], List[str]]:
    """Put the stored videos together, check them, look up the consents as they are now, and write the files."""
    title, text, link, _ = job.source()
    plan, conf = P.start(job.request, title, text, link), job.cfg.get("producer") or {}
    plan.videos = [P.Video.model_validate(v) for t in ("long video", "shorts") for v in (job.done.get(t) or {}).get("videos", [])]
    problems = {v.id: P.check_video(v, plan, text, conf) for v in plan.videos}
    with job.sf() as s:
        blocked = P.blocks(s, plan)
        for v in plan.videos:
            seen = [sc.visual.model_dump() for sc in v.scenes if sc.visual]
            for x in seen:  # a borrowed clip that was typed in as a path is known by its file
                x["material"] = x["material"] or L.by_file(s, job.cfg, x["file"])
            problems[v.id] += L.credit_faults(s, [x for x in seen if x["material"]])
        plan.credits = L.credits(s, _used(plan))
        plan.music_ideas = L.songs(s, job.cfg, {sc.mood for v in plan.videos for sc in v.scenes})
    return plan, problems, blocked, P.write_files(job.folder, plan, problems, blocked)


def _used(plan: P.VideoPlan) -> List[str]:
    return list(dict.fromkeys(sc.visual.material for v in plan.videos for sc in v.scenes if sc.visual and sc.visual.material))


def review(c: S.Ctx, d: Draft, source: str, author: Optional[S.Ctx], sources: int = 0) -> Dict[str, Any]:
    """One full QA pass. `author` is the agent who wrote the text and may repair it; None means nobody rewrites it."""
    words = (c.cfg.get("writer") or {}).get("private_words") or {}
    lint_cfg = _lint_cfg(c.cfg)
    c.box.use("qa.check")

    def rules(x: Draft):
        return qa.check(x, source, lint_cfg, source_count=sources, private_words=words) + _style(x, c.cfg)

    def reading(x: Draft):
        try:
            got, dropped = qa.keep_real(S.read_as_qa(c, x, source), x, source)
            return got, True, f"{dropped} remarks of the model were left out because their quote is not in the text." if dropped else ""
        except S.ContractError as exc:
            return [], False, f"No model could read this text, so only the rules were checked ({str(exc)[:160]})."
    d, fixes = _safe(c, d)
    found, (seen, read, note) = rules(d), reading(d)
    notes = [note]
    if author:
        for _ in range(int(c.settings.get("qa_fix_rounds", 1))):
            todo = [p for p in found + seen if p.kind != "style"]
            if not todo:
                break
            try:
                new, more = _safe(c, S.revise(author, d, todo, source))
            except (S.ContractError, ValueError) as exc:
                notes.append(f"The {author.box.card['display_name']} could not repair it ({str(exc)[:120]}).")
                break
            nf, (ns, nread, nnote) = rules(new), reading(new)
            def weigh(ps):
                return sum(p.serious for p in ps), len(ps)
            if not nread and read or weigh(nf + ns) >= weigh(found + seen):
                notes.append("A repair was tried and did not make the text better, so the first version stays.")
                break
            for i, (a, b) in enumerate(zip(d.parts, new.parts)):
                if a != b:
                    fixes += [qa.Fix(what=f"reworded by the {author.box.card['display_name']}", part=i, **x) for x in S.W.changes(a, b, 6)]
            d, found, seen, read, fixes = new, nf, ns, nread, fixes + more
            notes.append(nnote)
        both = set(author.models) & set(c.models)
        if read and both:
            notes.append(f"The same model wrote and checked this text ({', '.join(sorted(both))}), so the model's reading counts for less.")
    r = qa.report(d, found + seen, fixes, model_read=read, note=" ".join(n for n in notes if n))
    c.box.note("text_checked", c.job_id, {"platform": d.platform, "verdict": r.verdict, "text": r.sha256, "problems": len(r.problems)})
    return {"draft": d.model_dump(), "report": r.model_dump()}


def _safe(c: S.Ctx, d: Draft):
    c.box.use("qa.fix")
    return qa.repair(d, strip_emojis=bool(c.settings.get("strip_emojis")))


def _lint_cfg(cfg):
    from content_lint import load_config
    root = pathlib.Path(str((cfg.get("workspace") or {}).get("root") or ".")).expanduser()
    return load_config(root)


def _style(d: Draft, cfg) -> List[qa.Problem]:
    """The measured habits of the writer against this text. Only said when most of them lie outside."""
    try:
        from studio_api.profile import Check, _style_cached, check
        if len(d.text.split()) < 80 or not _style_cached(cfg):
            return []
        out = [r for r in check(Check(text=d.text, platform=d.platform))["rows"] if r["state"] in ("below", "above")]
    except Exception:  # the style page has nothing yet
        return []
    if len(out) < 5:
        return []
    return [qa.Problem(kind="style", what="unlike your published posts in: " + ", ".join(f"{r['label'].lower()} ({r['state']} your usual range)" for r in out[:6]))]


def run(sf, cfg, job_id: str, root: pathlib.Path) -> str:
    """Run a job from the first step without a result. Returns its status."""
    with _RUN, heavy.gate(cfg, f"agent job {job_id[:8]}"):
        with sf() as s:
            j = s.get(TeamJob, uuid.UUID(job_id))
            if j is None or j.status not in ("waiting", "stopped", "failed", "paused"):
                return j.status if j else "gone"
            if job_id in _STOP:
                _STOP.discard(job_id)
                j.status, j.error = "stopped", "stopped by you"
                s.commit()
                return j.status
            go_on = j.status == "paused"
            j.status, j.error, j.ended_at = "running", None, None
            s.commit()
        status, error = "needs_you", None
        try:
            registry.ensure(sf)
            job = _Job(sf, cfg, job_id, root)
            job.boss.use("job.run")
            job.boss.note("job_started", job_id, {"recipe": job.request.recipe, "steps": len(job.steps), "request": cred.sha256(job.request.model_dump())})
            with sf() as s:
                s.get(TeamJob, uuid.UUID(job_id)).folder = str(job.folder)
                s.commit()
            for st in job.steps:
                if st["task"] in job.done:
                    continue
                if job_id in _STOP:
                    raise S.Stopped("stopped by you")
                error = _step(job, st)
                if error:
                    status = "failed"
                    break
                later = [x for x in job.steps if x["n"] > st["n"]]
                if st["task"] == "check article" and later and job.done["check article"]["report"]["verdict"] == "stop" and not go_on:
                    status, error = "paused", "QA found serious faults in the article, and the posts would carry them on. Read it, then go on or stop here."
                    break
            job.boss.note("job_ended", job_id, {"status": status})
        except S.Stopped as exc:
            status, error = "stopped", str(exc)
        except Exception as exc:  # the reason belongs in the job, not only in a terminal
            traceback.print_exc()
            status, error = "failed", f"{type(exc).__name__}: {str(exc)[:300]}"
        _STOP.discard(job_id)
        with sf() as s:
            j = s.get(TeamJob, uuid.UUID(job_id))
            j.status, j.error, j.ended_at = status, error, _now()
            s.commit()
        return status


def _step(job: _Job, st: Dict[str, Any]) -> Optional[str]:
    """Run one step and store it. Returns the reason when it failed."""
    c = job.ctx(st["agent"])
    with job.sf() as s:
        row = s.query(TeamStep).filter_by(job_id=uuid.UUID(job.id), n=st["n"]).first() or TeamStep(job_id=uuid.UUID(job.id), n=st["n"])
        row.agent_id, row.did, row.task, row.status, row.error, row.output, row.attempts = st["agent"], c.box.did, st["task"], "running", None, None, 1
        s.add(row)
        s.commit()
        row_id = row.id
    c.box.note("step_started", job.id, {"task": st["task"]})
    t0, out, error, stopped = time.time(), None, None, None
    try:
        got = job.do(st["agent"], st["task"], c)
        out = got if isinstance(got, dict) else got.model_dump()
        out["profile_facts"] = c.facts
    except S.Stopped as exc:
        stopped, error = exc, str(exc)
    except Exception as exc:
        if not isinstance(exc, (S.ContractError, registry.NotAllowed)):
            traceback.print_exc()
        error = str(exc)[:500] or type(exc).__name__
    with job.sf() as s:
        row = s.get(TeamStep, row_id)
        row.status, row.output, row.error, row.attempts = ("failed" if error else "ok"), out, error, c.tries
        row.model, row.seconds = ", ".join(c.models)[:128] or None, round(time.time() - t0, 1)
        s.commit()
    c.box.note("step_failed" if error else "step_done", job.id, {"task": st["task"], "result": cred.sha256(out) if out else None, "error": error})
    if stopped:
        raise stopped
    if error:
        return f"{c.box.card['display_name']}: {error}"
    job.done[st["task"]] = out
    if out.get("library_used"):
        with job.sf() as s:
            L.note_use(s, out["library_used"], f"draft: {job.request.topic or job.source()[0]} (job {job.id[:8]})", _now().date().isoformat())
            s.commit()
    _write(job, st["task"], out)
    return None


def _write(job: _Job, task: str, out: Dict[str, Any]) -> None:
    """The result as a file beside its sources, so that a job can be read without the app."""
    name = re.sub(r"[^a-z0-9]+", "-", task.removeprefix("check "))
    if task == "check video" and out.get("report"):  # the scripts are written by finish_video; QA's findings beside them
        r = QaReport.model_validate(out["report"])
        lines = [f"# QA on the video scripts: {r.verdict}", "", r.note, ""] + [f"- {'SERIOUS ' if p.serious else ''}{p.kind}: {p.what}" + (f' ("{p.quote}")' if p.quote else "") for p in r.problems]
        (job.folder / "video").mkdir(parents=True, exist_ok=True)
        (job.folder / "video" / "qa.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return
    if task in ("long video", "shorts", "check video"):
        return  # written by finish_video
    if "draft" in out and "report" in out:
        d, r = Draft.model_validate(out["draft"]), QaReport.model_validate(out["report"])
        (job.folder / f"{name}.md").write_text(d.text + "\n", encoding="utf-8")
        lines = [f"# QA on {name}: {r.verdict}", "", r.note, ""] + [f"- {'SERIOUS ' if p.serious else ''}{p.kind}: {p.what}" + (f' ("{p.quote}")' if p.quote else "") for p in r.problems]
        (job.folder / f"{name}-qa.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    elif "parts" in out:
        (job.folder / f"{name}.md").write_text(Draft.model_validate(out).text + "\n", encoding="utf-8")
    elif task == "research":  # an outline job keeps its notes as a file, not only the raw search answers
        n = ResearchNotes.model_validate(out)
        lines = ["# Research notes", ""] + [f"- {f.text} [{', '.join(map(str, f.sources))}]" for f in n.findings]
        lines += (["", "## Gaps", ""] + [f"- {g}" for g in n.gaps]) if n.gaps else []
        lines += ["", "## Sources", ""] + [f"{s.n}. {s.title} ({s.year or 'n.d.'}, {s.kind})" + (f" {s.url}" if s.url else "") for s in n.sources]
        (job.folder / "research.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    elif task == "outline":
        o = Outline.model_validate(out)
        lines = [f"# {o.title}", "", f"Angle: {o.angle}"] + ([f"Audience: {o.audience}"] if o.audience else []) + [""]
        for x in o.sections:
            cite = f"[{', '.join(map(str, x.sources))}]" if x.sources else ""
            lines += [f"## {x.heading}", "", x.point + (f" {cite}" if cite and cite not in x.point else ""), ""]  # the writer may have cited already
        lines += (["## To check", ""] + [f"- {c}" for c in o.to_check]) if o.to_check else []
        (job.folder / "outline.md").write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def maintain(sf, cfg, root: pathlib.Path, files: List[Tuple[pathlib.Path, str]]) -> List[Dict[str, Any]]:
    """QA over drafts that already exist: rules only, no model, and nothing is changed. Returns what it found per file."""
    registry.ensure(sf)
    box = registry.Toolbox(sf, "qa")
    box.use("qa.check")
    from studio_api.writing import front_matter
    words, lint_cfg, out = (cfg.get("writer") or {}).get("private_words") or {}, _lint_cfg(cfg), []
    for f, platform in files[: int((cfg.get("agents") or {}).get("maintenance_posts", 40))]:
        head, body = front_matter(f.read_text(encoding="utf-8"))
        link = _real_link(head.get("substack_url"), head.get("medium_url"))
        # its own text is the source: numbers and links cannot be judged here, everything else can
        found = [p for p in qa.check(Draft(platform=platform, parts=[body or " -"], written_by="you"), body, lint_cfg, private_words=words)
                 if not (p.kind == "link" and not link)]
        _, fixes = qa.repair(Draft(platform=platform, parts=[body or " -"]), strip_emojis=bool((cfg.get("agents") or {}).get("strip_emojis")))
        if found or fixes:
            out.append({"path": str(f.relative_to(root)), "platform": platform, "problems": [p.model_dump() for p in found], "repairs": [x.model_dump() for x in fixes]})
    box.note("maintenance_check", None, {"files": len(files), "with_problems": len(out)})
    return out
