"""What each specialist does. Every function takes a checked task and returns a checked result.

A specialist sees its own short prompt, the rules of its platform, the few facts of the writer graph that fit, and the text it
works from. It reaches the model, the web and the profile only through its Toolbox, which refuses what its card does not list.
"""
from __future__ import annotations

import json
import pathlib
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Type

from agent_card import credentials as cred
from pydantic import BaseModel, ValidationError

from materials.agents import SOURCES
from team import writer as W
from team.contracts import ContractError, Draft, Finding, Outline, ResearchNotes, Source
from team.registry import Toolbox

PLATFORM = {"article": "substack", "linkedin": "linkedin", "newsletter": "linkedin_newsletter", "xthread": "x", "captions": "instagram"}


class Stopped(RuntimeError):
    """Somebody pressed stop."""


def _chat(job: str, system: str, user: str, cfg, max_tokens: int) -> Dict[str, Any]:
    from agent.runtime import chat_json
    return chat_json(job, system, user, cfg, max_tokens=max_tokens)


@dataclass
class Ctx:
    """One agent at work in one job."""
    box: Toolbox
    cfg: Dict[str, Any]
    sf: Any
    folder: pathlib.Path
    job_id: str = ""
    project: Optional[str] = None
    stopped: Callable[[], bool] = lambda: False
    models: List[str] = field(default_factory=list)
    tries: int = 1
    facts: List[str] = field(default_factory=list)

    @property
    def settings(self) -> Dict[str, Any]:
        return self.cfg.get("agents") or {}

    def tokens(self, key: str) -> int:
        return int((self.settings.get("max_tokens") or {}).get(key, 2000))

    def ask(self, system: str, user: str, shape: Type[BaseModel], tokens: str, extra: Optional[Dict[str, Any]] = None,
            check: Optional[Callable[[Any], Optional[str]]] = None):
        """One question to the model, answered in a checked shape. A wrong answer is sent back once with the reason."""
        most, why, last = int(self.settings.get("attempts", 2)), "", None
        for n in range(1, most + 1):
            if self.stopped():
                raise Stopped("stopped by you")
            self.box.use("model.chat")
            self.tries = max(self.tries, n)
            try:
                raw = _chat(self.box.model_job, system, user + why, self.cfg, self.tokens(tokens))
            except (RuntimeError, json.JSONDecodeError) as exc:
                last = str(exc)
                continue
            model = raw.pop("_model", None)
            if model and model not in self.models:
                self.models.append(model)
            self.box.note("model_asked", self.job_id, {"model": model, "asked": cred.sha256((system + user).encode()), "answer": cred.sha256(raw), "try": n})
            try:
                out = shape.model_validate({**raw, **(extra or {})})
                fault = check(out) if check else None
            except ValidationError as exc:
                fault = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:4])
            if not fault:
                return out
            last = fault
            why = f"\n\nYour last answer could not be used ({fault}). Answer again with the JSON asked for, and nothing else."
        raise ContractError(f"no usable answer after {most} tries: {last}")

    def library(self, query: str, kinds=()) -> List[Dict[str, Any]]:
        """What the library holds on this. Private, held and refused items never get here."""
        from materials import agents as L
        self.box.use("library.read")
        with self.sf() as s:
            got = L.offer(s, self.cfg, query, kinds, int((self.cfg.get("library") or {}).get("agent_items", 6)))
        self.box.note("library_asked", self.job_id, {"asked": cred.sha256(query.encode()), "found": [x["key"] for x in got]})
        return got

    def profile(self, platform: Optional[str], text: str) -> str:
        """The facts about the writer this text needs, as prompt text. Falls back to the rule files while the graph is empty."""
        self.box.use("profile.read")
        with self.sf() as s:
            c = W.context(s, self.box.agent_id, platform, text, limit=int(self.settings.get("profile_chars", 6000)), projects=[self.project] if self.project else ())
        self.facts += [f for f in c["facts"] if f not in self.facts]
        out = c["text"] or _rule_files(self.cfg, platform)
        return "\n\n".join(x for x in (out, _measured(platform, self.cfg)) if x)


def _rule_files(cfg, platform) -> str:
    import rulefiles
    root = pathlib.Path(str((cfg.get("workspace") or {}).get("root") or ".")).expanduser()
    return rulefiles.rules_for(rulefiles.rules_dir(root, cfg.get("workspace_settings")), platform, "derive")


def _measured(platform, cfg) -> str:
    """The measured style of the Writer profile page. Missing numbers never stop a job."""
    try:
        from studio_api.profile import voice_context
        return voice_context(platform, cfg)
    except Exception:  # no posts measured yet, or no app around (tests, terminal)
        return ""


# ---------- research ----------

class _Queries(BaseModel):
    queries: List[str]


class _Found(BaseModel):
    findings: List[Finding]
    gaps: List[str] = []


PROOF = ("paper", "preprint", "yours")


def research(ctx: Ctx, topic: str, notes: str = "") -> ResearchNotes:
    from studio_api import brainstorm as B
    bc = ctx.cfg.get("brainstorm") or {}
    n = int(ctx.settings.get("research_queries", 3))
    mine = ctx.library(topic, SOURCES)  # what is there already comes before any search
    enough = int((ctx.cfg.get("library") or {}).get("enough_sources", 0))
    web = not enough or sum(x["checked"] for x in mine) < enough
    ask = f"Idea: {topic}\nNotes: {notes or '(none)'}"
    qs = [q.strip() for q in ctx.ask(B.QUERIES.format(n=n), ask, _Queries, "research",
                                     check=lambda o: None if any(q.strip() for q in o.queries) else "no queries").queries if q.strip()][:n] if web else []
    for q in qs:
        mine += [x for x in ctx.library(q, SOURCES) if x["key"] not in {y["key"] for y in mine}]
    found, failed = [_from_library(x) for x in mine], []
    for i, q in enumerate(qs):
        for name in bc.get("sources") or list(B.TOOLS):
            if ctx.stopped():
                raise Stopped("stopped by you")
            ctx.box.use("web.search")
            try:  # every raw answer is kept in the job's folder before it is read
                found += B.TOOLS[name](q, int((bc.get("per_query") or {}).get(name, 3)), ctx.folder, f"q{i + 1}")
            except Exception as exc:  # one service down must not stop the rest
                failed.append(f"{name}: {str(exc)[:100]}")
    from team.relevance import rank
    kept, dropped = rank(found[len(mine):], topic, notes, float(ctx.settings.get("research_min_share", 0.34)))
    if dropped and (kept or mine):  # results on another subject go before the model reads any
        found = found[: len(mine)] + kept
        failed.append(f"{dropped} results left out as off the topic")
    sources, seen = [], set()
    for x in found:
        k = (x.get("url") or x["title"]).lower()
        if x["title"] and k not in seen:
            seen.add(k)
            sources.append(Source(n=len(sources) + 1, title=x["title"], url=x.get("url"), kind=x["kind"], year=_year(x.get("year")), venue=x.get("venue"),
                                  authors=list(x.get("authors") or [])[:6], snippet=(x.get("snippet") or "")[:600], material=x.get("material")))
    sources = sources[: int(bc.get("max_sources", 30))]
    if not sources:
        raise ContractError("the searches found nothing" + (f" ({'; '.join(failed)})" if failed else ""))
    listing = "\n".join(f"[{s.n}] ({s.kind}) {s.title} ({s.year or 'n.d.'}). {s.snippet}" for s in sources)
    got = ctx.ask(ctx.box.prompt, f"Topic: {topic}\n\nSources:\n{listing}", _Found, "research")
    kinds, keep, left = {s.n: s.kind for s in sources}, [], []
    for f in got.findings:
        real = [x for x in dict.fromkeys(f.sources) if x in kinds]
        if real and any(kinds[x] in PROOF for x in real):
            keep.append(Finding(text=f.text, sources=real))
        else:
            left.append(f.text + (" (only background sources)" if real else " (no such source)"))
    if not keep:
        raise ContractError("no finding rests on a paper; give sources of your own or another topic")
    gaps = got.gaps + [x if x.endswith("off the topic") else f"search failed: {x}" for x in failed]
    cited = {x for f in keep for x in f.sources}
    return ResearchNotes(findings=keep, gaps=gaps, sources=sources, left_out=left, web_searched=web, library_used=[s.material for s in sources if s.material and s.n in cited])


def _from_library(x: Dict[str, Any]) -> Dict[str, Any]:
    """A library item as a source. Only one a person has checked may carry a finding on its own."""
    return {"title": x["title"], "url": x["url"], "kind": "yours" if x["checked"] else "library", "year": x["date"], "venue": x["show"] or x["channel"], "authors": x["people"],
            "snippet": x["text"], "material": x["key"]}


def _year(v) -> Optional[int]:
    m = re.search(r"\b(1[5-9]|20)\d{2}\b", str(v or ""))
    return int(m.group(0)) if m else None


# ---------- outline and article ----------

def outline(ctx: Ctx, topic: str, notes: ResearchNotes, wish: str = "") -> Outline:
    ctx.box.use("source.read")
    have = {s.n for s in notes.sources}
    facts = "\n".join(f"- {f.text} {f.sources}" for f in notes.findings)
    o = ctx.ask(f"{ctx.box.prompt}\n\n{ctx.profile('substack', topic)}",
                f"Topic: {topic}\nThe writer's notes: {wish or '(none)'}\n\nFindings:\n{facts}\n\nMissing: {'; '.join(notes.gaps) or 'nothing named'}",
                Outline, "outline")
    for s in o.sections:
        s.sources = [n for n in dict.fromkeys(s.sources) if n in have]
    return o


class _Text(BaseModel):
    text: str


def article(ctx: Ctx, o: Outline, notes: ResearchNotes) -> Draft:
    """Section by section, one after the other, so that a small model keeps to its point and every part knows the plan."""
    ctx.box.use("source.read")
    plan = "\n".join(f"{i + 1}. {s.heading}: {s.point}" for i, s in enumerate(o.sections))
    system = f"{ctx.box.prompt}\n\n{ctx.profile('substack', o.title + ' ' + o.angle)}"
    by_n, out, last = {s.n: s for s in notes.sources}, [], ""
    for i, s in enumerate(o.sections):
        mine = [f for f in notes.findings if set(f.sources) & set(s.sources)] or notes.findings
        allowed = sorted({n for f in mine for n in f.sources})
        facts = "\n".join(f"- {f.text} {''.join(f'[{n}]' for n in f.sources)}" for f in mine)
        src = "\n".join(f"[{n}] {by_n[n].title} ({by_n[n].year or 'n.d.'}). {by_n[n].snippet[:400]}" for n in allowed)

        def ok(t: _Text) -> Optional[str]:
            wrong = sorted({int(n) for n in re.findall(r"\[(\d{1,3})\]", t.text)} - set(allowed))
            return f"source {wrong} was not given to you; use only {allowed}" if wrong else None if len(t.text.split()) >= 40 else "the section is too short"
        t = ctx.ask(system, f"Title: {o.title}\nPosition: {o.angle}\nThe whole plan:\n{plan}\n\nWrite section {i + 1}: {s.heading}\nIts point: {s.point}\n\n"
                            f"Findings you may use:\n{facts}\n\nSources:\n{src}" + (f"\n\nThe section before ended like this:\n{last}" if last else ""), _Text, "section", check=ok)
        body = re.sub(rf"\A#*\s*(?:\d+\.\s*)?{re.escape(s.heading)}\s*\n+", "", t.text.strip(), flags=re.I)
        out.append(f"## {s.heading}\n\n{body}")
        last = body[-500:]
    text = "\n\n".join(out)
    cited = sorted({int(n) for n in re.findall(r"\[(\d{1,3})\]", text)})
    refs = "\n".join(reference(by_n[n]) for n in cited if n in by_n)
    if refs:
        text += f"\n\n## References\n\n{refs}"
    ctx.box.use("draft.write")
    return Draft(platform="substack", parts=[text], title=o.title, written_by=ctx.box.agent_id,
                 notes=[f"Check before you write it: {x}" for x in o.to_check])


def reference(s: Source) -> str:
    who = ", ".join(s.authors[:3]) + (" et al." if len(s.authors) > 3 else "")
    return f"{s.n}. " + " ".join(x for x in (f"{who} ({s.year or 'n.d.'}).", f"{s.title.rstrip('.')}.", f"{s.venue}." if s.venue else "", s.url or "") if x).lstrip(". ")


# ---------- one platform ----------

class _Parts(BaseModel):
    parts: List[str]


def post(ctx: Ctx, title: str, source: str, link: Optional[str]) -> Draft:
    """One platform's text from the article. Used by the LinkedIn, newsletter, X and caption agents; the card makes the difference."""
    ctx.box.use("source.read")
    platform = PLATFORM[ctx.box.agent_id]
    text = source[: int(ctx.settings.get("source_chars", 24000))]
    system = f"{ctx.box.prompt}\n\n{ctx.profile(platform, title + ' ' + text[:3000])}"
    d = ctx.ask(system, f"Title: {title}\nLink to the article: {link or '(not published yet; write no link)'}\n\nThe article:\n{text}", Draft, "post",
                extra={"platform": platform, "link": link, "title": title, "written_by": ctx.box.agent_id, "notes": []},
                check=lambda d: None if platform == "x" or len(d.parts) == 1 else "give one text, not several")
    if platform == "x":
        d.parts = [re.sub(r"\A\s*\d+\s*/\s*\d*\s*", "", p) for p in d.parts]
    if len(source) > len(text):
        d.notes.append(f"Only the first {len(text):,} characters of the article were read.")
    ctx.box.use("draft.write")
    return d


REVISE = """You wrote the text below. A colleague found problems in it. Repair each one and change nothing else. Keep the meaning, the facts
and the links. If a claim or a number is not supported by the source, take it out; never put another in its place.
Answer with JSON only: {"parts": ["<text>"]} with the same number of parts."""


def revise(ctx: Ctx, d: Draft, problems: List[Any], source: str) -> Draft:
    """The writer of a text repairs what QA found. QA itself never rewords."""
    ctx.box.use("source.read")
    listing = "\n".join(f"- part {p.part + 1}: {p.what}" + (f' ("{p.quote}")' if p.quote else "") for p in problems)
    system = f"{REVISE}\n\n{ctx.profile(d.platform, d.text[:3000])}"
    parts = json.dumps({"parts": d.parts}, ensure_ascii=False)
    long = d.platform in ("substack", "medium", "linkedin_newsletter")
    new = ctx.ask(system, f"Problems:\n{listing}\n\nThe source:\n{source[: int(ctx.settings.get('source_chars', 24000))]}\n\nYour text:\n{parts}",
                  _Parts, "post", check=lambda o: None if len(o.parts) == len(d.parts) else f"give {len(d.parts)} parts")
    if long and len(" ".join(new.parts)) < .7 * len(d.text):  # a model that was asked to repair and shortened the piece instead
        raise ContractError("the repaired text lost more than a third of the piece")
    ctx.box.use("draft.write")
    return d.model_copy(update={"parts": [p for p in new.parts if p.strip()] or d.parts, "written_by": ctx.box.agent_id})


class _Problems(BaseModel):
    problems: List[Dict[str, Any]] = []


def read_as_qa(ctx: Ctx, d: Draft, source: str) -> List[Dict[str, Any]]:
    """The model half of QA: what it thinks is wrong. The caller keeps only problems whose quote stands in the text."""
    ctx.box.use("qa.check")
    cap = int(ctx.settings.get("source_chars", 24000))
    parts = "\n\n".join(f"(part {i + 1}) {p}" for i, p in enumerate(d.parts)) if len(d.parts) > 1 else d.parts[0]
    return ctx.ask(f"{ctx.box.prompt}\n\n{ctx.profile(d.platform, d.text[:3000])}", f"Platform: {d.platform}\n\nThe source:\n{source[:cap]}\n\nThe text to check:\n{parts[:cap]}",
                   _Problems, "qa").problems
