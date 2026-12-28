"""The chief's decisions: one model call per decision, answered in JSON, checked in code before anything runs.

The model answers one of {"ask": "..."}, {"plan": [{"tool", "args", "why"}]} or {"done": "report"}. Code checks the
form, every tool name, every argument (by the tool's own model and checks) and the risk. An answer that does not fit
is sent back once with the reason; a second refusal stops the run with a plain error. Prompts are short so that a
small model copes.
"""
from __future__ import annotations

import dataclasses
import functools
import json
import pathlib
import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, ValidationError

from chief import doctor, tools as T

JOB = "chief_plan"  # the line in models.yaml

SYSTEM = """You are the chief agent of Farocast, a writer's publishing desk on their own computer. You read the writer's
request and what has happened so far, and decide the next move.

Answer with ONE JSON object and nothing else, in one of these forms:
{{"ask": "<one short question>"}} when the request is unclear or a fact you need is missing
{{"plan": [{{"tool": "<name>", "args": {{...}}, "why": "<a few words>"}}]}} to run at most {steps} tools, in order
{{"done": "<report for the writer>"}} when the results answer the request, or nothing more can be done

Rules:
- Use only the tools below, with only their arguments. "?" marks an optional argument.
- Never repeat a step that already succeeded with the same arguments. A failed step may be tried once more.
- Team jobs keep their files in the job's own folder (Studio > Agents), never in a project folder; say so in a report.
- Do only what the request asks for. An outline is not a draft; posts are not an article. When it is done, answer with done.
- Arguments must be real values you have now, or a reference to what an earlier step gives: "$step1.main_article", "$step2.texts[0]" (a step's number, then a field it gives). Code fills it in when that step has run. A field holding records takes the record's field after it: "$step1.projects[0].name". A project argument takes the project's name.
- Publishing, scheduling, uploads and drafts on a platform: name the tool publish or platform.draft. The writer approves those in Studio.
- When a step failed, try another way once, or ask, or report what failed.
- When QA said stop on a text, do not head for approval: run team.revise on it once (source_path "$stepN.texts[0]", against_path the article), or report what QA found. A team.check needs against_path too, or it cannot check the facts. team.revise checks the repaired text itself: do not run team.check on it afterwards.
- A project is a topic folder of the content folder. Its main article is its newest post on the first of {articles} that it has; workspace.find names it as main_article. Use it as source_path, and the folder name as project, without asking.
- Asked what is left, or to pick up pending work: queue.list, then queue.claim the item before working on it, and queue.done it once its work succeeded. A queue item's tool names the tool that does it.
- Never ask for what a tool can find (a file, a project's article, sources, numbers): run the tool. Ask at most {questions} questions in a run, and only what no tool can know (the writer's choice or intent).
- The report says plainly what was done, what was found, which files were made and what the writer can do next. No emoji.

Tools:
{tools}"""


class PlanError(ValueError):
    """The model's answer could not be used, even after one retry."""

    def __init__(self, msg: str, attempts: Optional[List[Dict[str, Any]]] = None, kind: str = "", ask: str = ""):
        super().__init__(msg)
        self.attempts = attempts or []
        self.kind, self.ask = kind, ask   # kind: "cap" (too many questions) or "findable" (a tool could find it)


class _Step(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tool: str
    args: Dict[str, Any] = {}
    why: str = ""


class _Decision(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ask: Optional[str] = None
    plan: Optional[List[_Step]] = None
    done: Optional[str] = None


@dataclasses.dataclass
class Step:
    tool: T.Tool
    args: BaseModel
    why: str

    def key(self) -> str:
        return self.tool.name + " " + json.dumps(self.args.model_dump(), sort_keys=True, default=str)


@dataclasses.dataclass
class Decision:
    kind: str                      # ask, plan, done, gate
    text: str = ""                 # the question or the report
    steps: List[Step] = dataclasses.field(default_factory=list)
    gated: List[str] = dataclasses.field(default_factory=list)   # names of tools that need the writer
    note: str = ""
    model: Optional[str] = None
    route: List[str] = dataclasses.field(default_factory=list)   # models skipped, plain answers, errors on the way


def _arg_errors(tool: T.Tool, exc: ValidationError) -> str:
    names = ", ".join(tool.args.model_fields) or "none"
    out = []
    for e in exc.errors()[:4]:
        where = ".".join(str(x) for x in e["loc"]) or "args"
        if e["type"] == "extra_forbidden":
            out.append(f"it has no argument '{where}' (its arguments: {names})")
        elif e["type"] == "missing":
            out.append(f"'{where}' is missing")
        else:
            out.append(f"'{where}': {e['msg']}")
    return f"{tool.name}: " + "; ".join(out)


FINDERS = ("workspace.find", "library.search", "web.search", "clips.list", "insights.read", "queue.list")
_FINDABLE = re.compile(r"\b(which|what|where)\b.*\b(file|path|folder|article|post|project|draft|outline|papers?|sources?|numbers?)\b", re.I)


# What each team tool makes, and the words by which a request asks for it. A tool that makes something the request does
# not ask for is refused when the request does ask for something else (asked for an outline, the
# chief went on to write the whole article). A request that names nothing leaves every tool open.
MAKES = {"team.outline": ("outline",), "team.article": ("article",), "team.article_and_posts": ("article", "posts"),
         "team.posts": ("posts",), "team.video": ("video",)}
_WANTS = {
    "outline": re.compile(r"\boutlin", re.I),
    "article": re.compile(r"\b(write|draft)\s+(?:(?:a|an|the|my|me)\s+)*(?:[\w-]+\s+){0,2}?(article|piece|essay|blog)\b|\b(first|full)\s+draft\b|\bfull article\b", re.I),
    "posts": re.compile(r"\bposts?\b|\bthreads?\b|\btweets?\b|\bcaptions?\b", re.I),
    "video": re.compile(r"\bvideos?\b|\bscripts?\b|\bshorts\b|\breels?\b", re.I),
}


# Words by which a request asks for something to go out (publish, schedule, upload, a draft on a platform). Without
# them a plan never names publish or platform.draft (asked for posts, the chief asked to draft them
# on the platforms).
_GOES_OUT = re.compile(r"\bpublish|\bschedul|\bupload|\bgo(es)? live\b|\bdraft\s+(it|them|this|these)?\s*on\b|\bput\s+(it|them|this|these)\s+on\b"
                       r"|\bpost\s+(it|them|this|these)\b|\bsend\s+(it|them)\s+to approvals?\b", re.I)


def wanted(text: str) -> List[str]:
    """The kinds of piece a request asks for, in the order of _WANTS."""
    return [k for k, rx in _WANTS.items() if rx.search(text or "")]


def _ask(text: str, ctx: T.Ctx, asked: int, done: List[Dict[str, Any]]) -> None:
    """Raises PlanError when a question is one too many, or asks for what a tool finds."""
    most = int((ctx.cfg.get("chief") or {}).get("max_questions", 2))
    if asked >= most:
        raise PlanError(f"you have asked {asked} questions in this run already, the most there may be; plan a step or report with what you have",
                        kind="cap", ask=text)
    looked = any(s.get("tool") in FINDERS and s.get("status") == "ok" for s in done)
    if not looked and _FINDABLE.search(text):
        raise PlanError("a tool can find that: run workspace.find (files, a project's main article), library.search or web.search before asking",
                        kind="findable", ask=text)


_QUESTION_WORDS = {"which", "what", "where", "when", "does", "have", "should", "would", "could", "there", "their", "about",
                   "with", "that", "this", "these", "those", "your", "know", "want", "like", "from", "them", "they", "will"}


def _asked_before(text: str, talk: List[Dict[str, str]]) -> str:
    """The writer's answer to an earlier question that this one repeats (half its longer words or more), else ""."""
    def words(t: str) -> set:
        return set(re.findall(r"[a-z]{4,}", (t or "").lower())) - _QUESTION_WORDS
    new = words(text)
    for q, a in zip(talk, talk[1:]):
        if q["kind"] == "question" and a["kind"] == "answer" and new and len(new & words(q["text"])) >= len(new) / 2:
            return a["text"]
    return ""


def check(raw: Dict[str, Any], ctx: T.Ctx, catalogue: Optional[Dict[str, T.Tool]] = None, asked: int = 0,
          done: Optional[List[Dict[str, Any]]] = None, soft: bool = False, first: Optional[int] = None,
          talk: Optional[List[Dict[str, str]]] = None) -> Decision:
    """The model's answer as a Decision, or PlanError with the reason in a sentence the model can act on. `asked`: questions
    of this run so far; `soft`: a question a tool might answer is let through (the model asked it twice)."""
    cat = catalogue or T.CATALOGUE
    conf = ctx.cfg.get("chief") or {}
    first = first or (max([x.get("n", 0) for x in done or []] or [0]) + 1)   # the number the first new step will get
    body = {k: v for k, v in raw.items() if not k.startswith("_")}
    if isinstance(body.get("tool"), str) and not any(k in body for k in ("ask", "plan", "done")):
        body = {"plan": [body]}   # a model may answer one bare step
    try:
        d = _Decision.model_validate(body)
    except ValidationError as exc:
        raise PlanError(f"the answer does not have the right form ({exc.errors()[0]['msg']}); use ask, plan or done")
    given = [k for k in ("ask", "plan", "done") if getattr(d, k)]
    if len(given) != 1:
        raise PlanError("answer with exactly one of ask, plan or done" + (f", not {' and '.join(given)}" if given else ""))
    model = raw.get("_model")
    route = list(raw.get("_route") or [])
    if d.ask:
        made = {k for x in done or [] if x.get("status") == "ok" for k in MAKES.get(x.get("tool"), ())}
        asks_for = wanted(ctx.request)
        if asks_for and set(asks_for) <= made:  # the outline was ready, and it asked whether to write the article
            raise PlanError(f"the request is answered: it asked for {' and '.join(asks_for)}, and the steps made it. Answer with done and a "
                            "report of what was made and where; an offer of what could come next may close the report", kind="finished", ask=d.ask.strip())
        again = _asked_before(d.ask, talk or [])
        if again:  # told "not known, list it as a check", a small model asked the same thing again
            raise PlanError(f"you asked that already and the writer answered: {again}. Plan a step or report with what you have",
                            kind="repeat", ask=d.ask.strip())
        try:
            _ask(d.ask.strip(), ctx, asked, done or [])
        except PlanError as exc:
            if not (soft and exc.kind == "findable"):
                raise
        return Decision("ask", text=d.ask.strip(), model=model, route=route)
    if d.done:
        return Decision("done", text=d.done.strip(), model=model, route=route)
    most = int(conf.get("plan_steps", 4))
    steps, gated, later = [], [], ""
    asks_for = wanted(ctx.request)
    for s in d.plan or []:
        tool = cat.get(s.tool)
        if tool is None:
            raise PlanError(f"there is no tool '{s.tool}'. The tools are: {', '.join(cat)}")
        if not T.allowed(tool, ctx.cfg) and ctx.request and not _GOES_OUT.search(ctx.request):
            raise PlanError(f"{tool.name} puts something on a platform, and the request did not ask for that. Answer with done and a report; "
                            "the writer sends texts to Approvals from Studio")
        makes = MAKES.get(tool.name, ())
        if asks_for and makes and not set(makes) & set(asks_for):
            raise PlanError(f"{tool.name} makes {' and '.join(makes)}, which the request did not ask for (it asks for {' and '.join(asks_for)}). "
                            "Do only what was asked; when that is done, answer with done")
        if not T.allowed(tool, ctx.cfg):
            gated.append(tool.name)
            try:
                steps.append(Step(tool, tool.args.model_validate(s.args), s.why))
            except ValidationError:
                steps.append(Step(tool, tool.args.model_construct(**s.args), s.why))
            continue
        n = first + len(steps)
        try:
            refs = T.refs_in(s.args)
            for r in refs:
                if not 1 <= r[0] < n:
                    raise ValueError(f"{r[3]} names step {r[0]}, but only steps before this one ({n}) can be named")
                ran = next((x for x in done or [] if x.get("n") == r[0]), None)
                if ran is not None and ran.get("status") != "ok":
                    raise ValueError(f"{r[3]} names step {r[0]}, which did not succeed")
            args = tool.args.model_validate(s.args)
            if tool.check and not refs:  # with a reference the check waits until the step it names has run
                tool.check(ctx, args)
        except (ValidationError, ValueError) as exc:
            why = _arg_errors(tool, exc) if isinstance(exc, ValidationError) else f"{tool.name}: {exc}"
            if steps and not gated:  # it may wait on what the steps before it find: run those first
                later = f"Step {len(steps) + 1} ({why}) was left for the next decision, after the steps before it have run."
                break
            raise PlanError(why)
        steps.append(Step(tool, args, s.why.strip()))
    if gated:
        return Decision("gate", steps=steps, gated=list(dict.fromkeys(gated)), model=model, route=route)
    note = f"The plan had {len(steps)} steps; only the first {most} run now." if len(steps) > most else ""
    return Decision("plan", steps=steps[:most], note=" ".join(x for x in (later, note) if x), model=model, route=route)


def _earlier(earlier: List[Dict[str, Any]], room: int) -> List[str]:
    lines = []
    for e in reversed(earlier or []):  # oldest first
        lines.append(f"Earlier in this conversation (run {e['id'][:8]}, {e['status']}): {T._cut(e['request'], 300)}")
        for s in e.get("steps") or []:
            line = f"  {s['n']}. {s['tool']} {json.dumps(s['args'], ensure_ascii=False, default=str)}: {T._cut(s.get('summary'), room // 2)}"
            gives = s.get("gives") or {}
            if gives:
                line += " Gave: " + "; ".join(f"{k} {v if isinstance(v, str) else ', '.join(map(str, v[:6]))}" for k, v in gives.items())
            lines.append(line)
        if e.get("report"):
            lines.append(f"  Its report: {T._cut(e['report'], room)}")
    return lines


SKILLS = pathlib.Path(__file__).with_name("skills")


@functools.lru_cache(maxsize=8)
def _skill_files(own: str) -> tuple:
    """Every skill file: the shipped ones (chief/skills/*.md), then the writer's own (chief.skills_dir), which replace a
    shipped one of the same name. Each has front matter with name, words (the request words it answers) and tools."""
    import yaml
    found: Dict[str, Dict[str, Any]] = {}
    for d in (SKILLS, pathlib.Path(own).expanduser() if own else None):
        for f in sorted(d.glob("*.md")) if d and d.is_dir() else []:
            raw = f.read_text(encoding="utf-8")
            head, body = ({}, raw)
            if raw.startswith("---"):
                _, fm, body = raw.split("---", 2)
                head = yaml.safe_load(fm) or {}
            name = str(head.get("name") or f.stem)
            found[name] = {"name": name, "words": [str(w).lower() for w in head.get("words") or []], "text": body.strip()}
    return tuple(found.values())


def skills_for(request: str, cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The skills whose words the request uses, most matches first, at most chief.max_skills (2): a short procedure an
    SLM can follow, distilled from the writer's own skills, loaded only when the request needs it."""
    conf = cfg.get("chief") or {}
    said = set(re.findall(r"[a-z0-9-]+", (request or "").lower()))
    scored = [(len(said & set(k["words"])), k) for k in _skill_files(str(conf.get("skills_dir") or ""))]
    return [k for n, k in sorted((x for x in scored if x[0]), key=lambda x: -x[0])][: int(conf.get("max_skills", 2))]


def prompt(request: str, talk: List[Dict[str, str]], done: List[Dict[str, Any]], cfg: Dict[str, Any],
           catalogue: Optional[Dict[str, T.Tool]] = None, first: Optional[int] = None, earlier: Optional[List[Dict[str, Any]]] = None) -> tuple:
    """(system, user) for one decision. `talk`: questions and answers; `done`: steps with tool, args, status, summary."""
    conf = cfg.get("chief") or {}
    system = SYSTEM.format(steps=int(conf.get("plan_steps", 4)), questions=int(conf.get("max_questions", 2)),
                           articles=", ".join((cfg.get("layout") or {}).get("archive_platforms") or ["medium", "substack"]), tools=T.describe(cfg, catalogue))
    for k in skills_for(request, cfg):
        system += f"\n\nSkill {k['name']} (follow it for this request):\n{k['text']}"
    lines = _earlier(earlier or [], int(conf.get("summary_chars", 700)))
    if lines:
        lines.append("The new request follows on from that: use what it made (copy its paths) rather than doing it again.")
    lines.append(f"Request: {request.strip()}")
    if talk:
        lines.append("Conversation:")
        lines += [f"- {'You asked' if m['kind'] == 'question' else 'The writer answered'}: {m['text']}" for m in talk]
    lines.append("Steps so far:" if done else "Steps so far: none")
    room = int(conf.get("summary_chars", 700))
    for s in done:
        head = f"{s['n']}. {s['tool']} {json.dumps(s['args'], ensure_ascii=False, default=str)}: {s['status']}"
        if s.get("error_code"):
            head += f" ({s['error_code']}: {T._cut(s.get('detail'), 300)})"
            doc = doctor.advise(s["error_code"], s.get("detail") or "", platform=(s.get("args") or {}).get("platform") or "")
            head += f". Doctor: {doc['say']} Next: {doc['next']}"
        lines.append(head + (". " + T._cut(s.get("summary"), room) if s.get("summary") else ""))
    first = first or (max([x.get("n", 0) for x in done] or [0]) + 1)
    lines.append(f"Steps you plan now are numbered from {first} on. What is the next move? One JSON object only.")
    return system, "\n".join(lines)


REMIND = ("\n\nYour last answer was plain text. Farocast reads only JSON. Answer with ONE JSON object, for example "
          '{"plan": [{"tool": "workspace.find", "args": {"query": "..."}, "why": "..."}]} or {"ask": "..."} or {"done": "..."}.')


def _plain_question(text: str) -> Optional[str]:
    """A short plain-text answer that is a question to the writer: taken as an ask."""
    t = " ".join((text or "").split())
    if not t or "{" in t or len(t) > 400 or not t.endswith("?"):
        return None
    return t


def _json_in(text: str) -> Optional[Dict[str, Any]]:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        got = json.loads(m.group(0))
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def _chat(job: str, system: str, user: str, cfg, max_tokens: int) -> Dict[str, Any]:
    """One decision along the job's model chain. A model that answers in plain text is asked once more, with a short JSON
    reminder, before the next model is tried. The answer
    carries `_model` and `_route` (what happened on the way: servers skipped, plain answers, errors)."""
    from agent import runtime as RT  # tests replace this function, or RT._each_model
    skipped: List[str] = []
    route: List[str] = []
    last: Optional[Exception] = None
    for p, name in RT._each_model(job, cfg, skipped):
        route += [f"skipped {x}" for x in skipped]
        skipped.clear()
        for attempt in (1, 2):
            try:
                r = p.chat([{"role": "system", "content": system}, {"role": "user", "content": user + (REMIND if attempt == 2 else "")}],
                           max_tokens=max_tokens, temperature=0, extra_body=getattr(p, "options", None))
            except Exception as exc:  # this model failed: the next one
                last = exc
                route.append(f"{name} failed: {type(exc).__name__}: {str(exc)[:200]}")
                break
            got = _json_in(r.text)
            if got is not None:
                return got | {"_model": name, "_route": route}
            q = _plain_question(r.text)
            if q:
                route.append(f"{name} asked in plain text; taken as a question")
                return {"ask": q, "_model": name, "_route": route}
            last = ValueError(f"{name} returned no JSON: {(r.text or '')[:200]!r}")
            route.append(f"{name} answered in plain text" + (", asked again with a JSON reminder" if attempt == 1 else ", twice"))
    route += [f"skipped {x}" for x in skipped]
    err = RuntimeError(f"model call failed for job {job}: {last or '; '.join(skipped) or 'no model configured'}")
    err.route = route  # type: ignore[attr-defined]
    raise err


def decide(request: str, talk: List[Dict[str, str]], done: List[Dict[str, Any]], ctx: T.Ctx,
           catalogue: Optional[Dict[str, T.Tool]] = None, first: Optional[int] = None, earlier: Optional[List[Dict[str, Any]]] = None) -> tuple:
    """(Decision, attempts). Raises PlanError after a second refusal, RuntimeError when no model answers."""
    first = first or (max([x.get("n", 0) for x in done] or [0]) + 1)
    system, user = prompt(request, talk, done, ctx.cfg, catalogue, first=first, earlier=earlier)
    tokens = int((ctx.cfg.get("chief") or {}).get("max_tokens", 2000))
    attempts: List[Dict[str, Any]] = []
    route: List[str] = []
    ask = user
    asked = sum(m["kind"] == "question" for m in talk)
    ctx.request = " ".join([request] + [m["text"] for m in talk if m["kind"] == "answer"])
    last: Optional[PlanError] = None
    for i in range(2):
        raw = _chat(JOB, system, ask, ctx.cfg, tokens)
        route += list(raw.get("_route") or [])
        try:
            d = check(raw, ctx, catalogue, asked=asked, done=done, soft=i == 1, first=first, talk=talk)
            d.route = route
            attempts.append({"answer": raw, "accepted": True})
            return d, attempts
        except PlanError as exc:
            last = exc
            attempts.append({"answer": raw, "accepted": False, "refused_because": str(exc)})
            ask = f"{user}\n\nYour last answer was refused: {exc}. Answer again with one JSON object only."
    if last is not None and last.kind == "finished":  # still asking after the work is done: close the run, keep the offer
        made = "; ".join(f"{x['tool']}: {T._cut(x.get('summary'), 300)}" for x in done if x.get("status") == "ok" and x.get("tool") in MAKES)
        return Decision("done", text=f"Done. {made} If you want more: {last.ask} Say so in a new message.", route=route), attempts
    if last is not None and last.kind == "cap":  # it still wants to ask: end the run with the question, you may follow on
        return Decision("done", text=f"I stopped after {asked} questions. One thing is still open: {last.ask} "
                                     "Send your answer as a new message and I will go on from here.", route=route), attempts
    raise PlanError(f"the model's answer was refused twice; last reason: {attempts[-1]['refused_because']}", attempts)
