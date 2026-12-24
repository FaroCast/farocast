"""The video producer: an article or a post becomes a long script and several short ones, as checked files.

The model answers small questions: which chapters, which spoken lines, what to show. Code does the rest: every time, the limits of
the slides, the titles, the sources on screen, the English lines, and whether a voice or a face may be used at all.

Files in the job's folder under video/: long-script.md, narration-long.md and narration-short-NN.md ("## SLIDE N" blocks with lines
that start "> ", the form the voice script reads), plan.json, and handoff.json for the renderer. The last one is written
only when nothing blocks. Nothing is rendered or spoken here.
"""
from __future__ import annotations

import json
import pathlib
import re
from typing import Any, Dict, List, Literal, Optional

from db.agents import TeamConsent
from pydantic import BaseModel, Field

from team import qa
from materials import agents as L
from materials.agents import PICTURES
from team.contracts import ContractError, _Base

LANGUAGES = {"en": "English"}  # more in the settings, producer.languages; every line not in English carries its English line


def languages(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """English and the languages named in producer.languages ({code: name the model is told})."""
    more = ((cfg or {}).get("producer") or {}).get("languages") or {}
    return {**LANGUAGES, **{str(k): str(v) for k, v in more.items() if str(v).strip()}}


class Line(_Base):
    say: str = Field(min_length=2)
    english: Optional[str] = None         # the translation shown with a line that is not English


class Visual(_Base):
    kind: Literal["picture", "diagram", "screen", "face", "clip"] = "picture"
    shows: str = Field(min_length=3)
    file: Optional[str] = None
    source: Optional[str] = None          # who it belongs to; a borrowed clip always has one
    on_screen: Optional[str] = None       # the source as it stands on the picture
    material: Optional[str] = None        # its name in the library
    people: List[str] = []                # who is seen on a photo or recording from the library; each needs a consent


class Scene(_Base):
    n: int = 0
    heading: str
    point: str = ""
    quote: str = ""                       # the words of the text this scene rests on
    mood: str = "explain"
    lines: List[Line] = []
    visual: Optional[Visual] = None
    starts: float = 0
    seconds: float = 0


class Video(_Base):
    kind: Literal["long", "short"]
    id: str
    title: str
    second_line: str = ""
    question: str = ""                    # on the closing slide
    mood: str = "explain"
    language: str = "en"
    scenes: List[Scene]
    title_slide: float = 0
    closing_slide: float = 0
    seconds: float = 0


class VideoPlan(_Base):
    platform: str = "video"
    source_title: str
    link: Optional[str] = None
    look: Literal["pictures", "face", "podcast"] = "pictures"
    voice: Dict[str, Any] = {}
    people: List[str] = []
    images: List[Dict[str, Any]] = []
    videos: List[Video] = []
    music_ideas: Dict[str, List[Dict[str, Any]]] = {}   # cleared songs of the library for each mood
    credits: List[str] = []               # lines the description must hold


# ---------- rules ----------

_LABEL = re.compile(r"^\W*on [a-z]|\b(talks?|speaks?|explains?|tells?|discusses|shares|says) (about|on|how|why|us|that|what)\b|^\W*(episode|part|clip|video) \d", re.I)
_NAMED = re.compile(r"^\W*(?:Dr\.? )?[A-Z][\w'-]+(?: [A-Z][\w'-]+){0,2} (?:on|about|explains?|talks?|speaks?|says|tells?|shares|discusses)\b")


def label_fault(text: str, people: List[str]) -> Optional[str]:
    """A title says the main thing. This catches the ones that say who talks instead."""
    t = (text or "").strip()
    if not t:
        return "the title is empty"
    if _LABEL.search(t) or _NAMED.search(t) or any(re.match(rf"\W*{re.escape(p.split()[0])}\b", t, re.I) for p in people if p.strip()):
        return f"'{t}' says who talks or what it is about; say the main thing itself"
    if len(t.split()) > 12:
        return f"'{t}' is too long for a slide; twelve words at most"
    return None


def _in_text(quote: str, text: str) -> bool:
    norm = lambda s: re.sub(r"\W+", " ", s).strip().lower()
    q = norm(quote)
    return len(q) >= 12 and q in norm(text)


def words(lines: List[Line]) -> int:
    return sum(len(x.say.split()) for x in lines)


def set_times(v: Video, c: Dict[str, Any]) -> Video:
    """Every second in a plan is counted here from the words. The slides of a short share at most a tenth of its length."""
    rate = float(c.get("words_per_minute", 150)) / 60
    talk = 0.0
    for s in v.scenes:
        s.seconds = round(words(s.lines) / rate + (.6 if v.kind == "long" else .2), 1)
        talk += s.seconds
    if v.kind == "short":
        share = float(c.get("slide_share", .1))
        both = min(6.0, talk * share / (1 - share))
        v.title_slide, v.closing_slide = int(both * .45 * 10) / 10, int(both * .55 * 10) / 10  # rounded down, so the share holds
    else:
        v.title_slide, v.closing_slide = 3.2, 9.0
    t = v.title_slide
    for i, s in enumerate(v.scenes):
        s.n, s.starts = i + 1, round(t, 1)
        t += s.seconds
    v.seconds = round(t + v.closing_slide, 1)
    return v


def check_video(v: Video, plan: VideoPlan, source: str, c: Dict[str, Any]) -> List[str]:
    """Everything that must hold before a script is handed over, as plain sentences."""
    out = []
    for t in [v.title, v.second_line] + [s.heading for s in v.scenes]:
        f = label_fault(t, plan.people) if t or t == v.title else None
        if f:
            out.append(f)
    if not v.question.strip().endswith("?"):
        out.append("the closing slide needs a question")
    moods = c.get("moods") or []
    for s in v.scenes:
        where = f"scene {s.n}" + (f" ({s.heading})" if s.heading else "")
        if not s.lines:
            out.append(f"{where} has no spoken words")
        if moods and s.mood not in moods:
            out.append(f"{where} has no mood for its music")
        if v.language != "en" and any(not (x.english or "").strip() for x in s.lines):
            out.append(f"{where} has a line without its English translation")
        if s.visual and s.visual.kind == "clip" and not (s.visual.source and s.visual.on_screen):
            out.append(f"{where} uses somebody else's film without its source on the screen")
        bad = qa.invented_numbers(" ".join(x.say for x in s.lines), source)
        if bad:
            out.append(f"{where} says a number that is not in the text: {', '.join(bad)}")
    if v.kind == "short":
        lo, hi = c.get("short_seconds") or [15, 175]
        if not lo <= v.seconds <= hi:
            out.append(f"it would run {v.seconds:g} seconds; a short has {lo} to {hi}")
        share = float(c.get("slide_share", .1))
        if v.seconds and (v.title_slide + v.closing_slide) / v.seconds > share + .001:
            out.append("the slides take more than their share")
    return list(dict.fromkeys(out))


# ---------- consent ----------

def has_consent(s, person: str, use: str) -> bool:
    return s.query(TeamConsent).filter(TeamConsent.person.ilike(person.strip()), TeamConsent.use == use, TeamConsent.withdrawn_on.is_(None)).first() is not None


def blocks(s, plan: VideoPlan) -> List[str]:
    """Why this plan may not be handed over. A cloned voice and every face need a recorded yes from that person."""
    out, v = [], plan.voice or {}
    if v.get("engine") == "clone":
        who = str(v.get("person") or "").strip()
        if not who:
            out.append("a cloned voice is asked for, but not whose it is")
        elif not has_consent(s, who, "voice"):
            out.append(f"there is no recorded consent for the voice of {who}")
        if not v.get("sample"):
            out.append("a cloned voice needs a voice sample")
    if plan.look in ("face", "podcast") or any(x.visual and x.visual.kind == "face" for vid in plan.videos for x in vid.scenes):
        if not plan.people:
            out.append("a face is shown, but nobody is named")
        for p in plan.people:
            if not has_consent(s, p, "face"):
                out.append(f"there is no recorded consent for the face of {p}")
    for p in dict.fromkeys(p for vid in plan.videos for x in vid.scenes if x.visual for p in x.visual.people):
        if not has_consent(s, p, "face"):
            out.append(f"a picture from the library shows {p}, and there is no recorded consent")
    for i in plan.images:
        if i.get("person") and not has_consent(s, str(i["person"]), "face"):
            out.append(f"the picture {i.get('file')} shows {i['person']}, and there is no recorded consent")
    return list(dict.fromkeys(out))


# ---------- the model's small questions ----------

class _Chapter(BaseModel):
    heading: str = Field(min_length=3)
    point: str = Field(min_length=8)
    quote: str
    mood: str


class _Plan(BaseModel):
    title: str
    second_line: str = ""
    question: str
    chapters: List[_Chapter] = Field(min_length=2)


class _Idea(BaseModel):
    title: str
    second_line: str = ""
    question: str
    quote: str
    mood: str


class _Ideas(BaseModel):
    shorts: List[_Idea] = Field(min_length=1)


class _Spoken(BaseModel):
    lines: List[Line] = Field(min_length=1)
    show: str = Field(min_length=3)
    show_kind: Literal["picture", "diagram", "screen", "face"] = "picture"
    library: Optional[str] = None


def start(req, title: str, text: str, link: Optional[str]) -> VideoPlan:
    """The plan before any writing: what was asked for, with its slots."""
    o = req.options
    people = [p.strip() for p in o.get("people") or [] if str(p).strip()]
    voice = {k: (o.get("voice") or {}).get(k) for k in ("engine", "person", "sample")}
    voice["engine"] = voice["engine"] or "none"
    return VideoPlan(source_title=title, link=link, look=o.get("look") or "pictures", voice=voice, people=people, images=list(o.get("images") or []))


def repeated(lines: List[Line], before: List[str]) -> List[str]:
    """Lines that share at least three quarters of their words with one line of an earlier chapter."""
    bag = lambda t: set(re.findall(r"\w+", t.lower()))
    old = [bag(b) for b in before]
    return [x.say for x in lines if len(bag(x.say)) > 3 and any(len(bag(x.say) & b) / max(len(bag(x.say)), len(b), 1) >= .75 for b in old)]


def _speak(ctx, system: str, source: str, what: str, count: str, language: str, plan: VideoPlan, people_ok: bool, before: Optional[List[str]] = None,
           have: Optional[List[Dict[str, Any]]] = None) -> _Spoken:
    other = language != "en"
    kinds = "picture, diagram, screen" + (", face" if people_ok else "")

    def ok(o: _Spoken) -> Optional[str]:
        bad = qa.invented_numbers(" ".join(x.say for x in o.lines), source)
        if bad:
            return f"the numbers {bad} are not in the text"
        again = repeated(o.lines, before or [])
        if again:
            return f"this was said in an earlier chapter: '{again[0]}'. Say only what belongs to this chapter"
        if other and any(not (x.english or "").strip() for x in o.lines):
            return "every line needs its English translation"
        if o.library and o.library not in {x["key"] for x in have or []}:
            return f"the library did not offer '{o.library}'"
        return "a face may not be used here" if o.show_kind == "face" and not people_ok else None
    shape = '{"lines": [{"say": "...", "english": "..."}], "show": "...", "show_kind": "..."}' if other else '{"lines": [{"say": "..."}], "show": "...", "show_kind": "..."}'
    if have:
        shape = shape[:-1] + ', "library": null}'
        what += ("\n\nThe writer has these already. If one truly fits what is said, put its name in library; if not, leave it null:\n"
                 + "\n".join(f"- {x['key']}: {x['title']}. {x['text'][:160]}" for x in have))
    return ctx.ask(system, f"{what}\n\nWrite what is said, in {languages(ctx.cfg).get(language, language)}, {count}. One sentence per line, at most 22 words. "
                           f"Then say in one sentence what the viewer sees (show) and its kind ({kinds}). Pictures must not need words on them.\n"
                           f"Answer with JSON only: {shape}\n\nThe text:\n{source}", _Spoken, "producer", check=ok)


def _have(ctx, query: str) -> List[Dict[str, Any]]:
    """Library items the model may choose from: cleared for use, and with a consent for everybody on a photo or recording."""
    with ctx.sf() as s:
        return [x for x in ctx.library(query, PICTURES) if not x["cannot_show"]
                and (x["kind"] not in ("photo", "recording") or all(has_consent(s, p, "face") for p in x["people"]))]


def _visual(ctx, s: _Spoken) -> Visual:
    return _from_library(ctx, s.library) if s.library else Visual(kind=s.show_kind, shows=s.show)


def _from_library(ctx, key: str) -> Visual:
    """File, source and credit line come from the library, never from the model."""
    ctx.box.use("library.read")
    with ctx.sf() as s:
        try:
            v = L.picture(s, ctx.cfg, key)
        except ValueError as exc:
            raise ContractError(str(exc))
    return Visual(**{k: v[k] for k in ("material", "kind", "file", "source", "on_screen", "shows")}, people=v["people"] if v["of"] in ("photo", "recording") else [])


def long_video(ctx, plan: VideoPlan, text: str, language: str, system: str) -> Video:
    c = ctx.cfg.get("producer") or {}
    moods, most = c.get("moods") or ["explain"], int(c.get("max_chapters", 8))
    most = min(most, max(2, len(text.split()) // 80))  # a short text has few chapters; more would only be padding

    def ok(p: _Plan) -> Optional[str]:
        for t in [p.title, p.second_line, *[x.heading for x in p.chapters]]:
            f = label_fault(t, plan.people) if t else None
            if f:
                return f
        bad = [x.heading for x in p.chapters if not _in_text(x.quote, text)]
        if bad:
            return f"the quote of '{bad[0]}' is not in the text word for word"
        return None if p.question.strip().endswith("?") else "question must be a question"
    p = ctx.ask(system, f"Plan a video of about {c.get('long_minutes', 8)} minutes from this text: a title of at most ten words, a second line under it, one question for "
                        f"the last slide, and {'two' if most < 3 else f'three to {most}'} chapters in a good order for a viewer. Each chapter has a heading of at most eight words that states its point, the point, "
                        f"a quote of 5 to 20 words copied exactly from the text, and a mood from this list: {', '.join(moods)}.\n"
                        '{"title": "...", "second_line": "...", "question": "...?", "chapters": [{"heading": "...", "point": "...", "quote": "...", "mood": "..."}]}'
                        f"\n\nThe text:\n{text}", _Plan, "producer", check=ok)
    chapters = p.chapters[:most]
    each = max(40, int(float(c.get("long_minutes", 8)) * float(c.get("words_per_minute", 150)) / len(chapters)))
    each = min(each, max(40, int(len(text.split()) * 1.1 / len(chapters))))  # a short text does not become a long video by padding
    scenes, said = [], []
    for i, ch in enumerate(chapters):
        s = _speak(ctx, system, text, f"This is chapter {i + 1} of {len(chapters)} of the video '{p.title}': {ch.heading}. Its point: {ch.point}. It rests on: \"{ch.quote}\""
                                      + (" It opens the video, so its first line must stand on its own." if i == 0 else "")
                                      + " Keep to this point. These belong to other chapters: " + "; ".join(x.heading for x in chapters if x is not ch) + "."
                                      + ("\nAlready said, do not say it again:\n" + "\n".join(f"- {x}" for x in said) if said else ""),
                   f"about {each} words, fewer if the point is made", language, plan, plan.look != "pictures", said, _have(ctx, f"{ch.heading} {ch.point}"))
        said += [x.say for x in s.lines]
        scenes.append(Scene(heading=ch.heading, point=ch.point, quote=ch.quote, mood=ch.mood if ch.mood in moods else "explain", lines=s.lines,
                            visual=_visual(ctx, s)))
    _place(ctx, scenes, plan)
    return set_times(Video(kind="long", id="long", title=p.title, second_line=p.second_line, question=p.question, mood=scenes[0].mood, language=language, scenes=scenes), c)


def shorts(ctx, plan: VideoPlan, text: str, language: str, system: str, count: int) -> List[Video]:
    c = ctx.cfg.get("producer") or {}
    moods = c.get("moods") or ["explain"]

    def ok(p: _Ideas) -> Optional[str]:
        for x in p.shorts:
            f = label_fault(x.title, plan.people)
            if f:
                return f
            if not _in_text(x.quote, text):
                return f"the quote of '{x.title}' is not in the text word for word"
            if not x.question.strip().endswith("?"):
                return "question must be a question"
        return None if len({x.quote for x in p.shorts}) == len(p.shorts) else "two shorts rest on the same quote"
    got = ctx.ask(system, f"Find {count} different thoughts in this text that each make a short video a stranger would watch to the end and send to a friend. Each has a title of at most "
                          f"eight words, a second line, one question for the last slide, a quote of 5 to 20 words copied exactly from the text, and a mood from this list: {', '.join(moods)}.\n"
                          '{"shorts": [{"title": "...", "second_line": "...", "question": "...?", "quote": "...", "mood": "..."}]}'
                          f"\n\nThe text:\n{text}", _Ideas, "producer", check=ok)
    out = []
    for i, x in enumerate(got.shorts[:count]):
        s = _speak(ctx, system, text, f"This is a short video of its own: {x.title}. It rests on: \"{x.quote}\" The first line is already the claim or the question, with no greeting. "
                                      "Give the reason and one example from the text, and end on the answer.", "70 to 140 words", language, plan, plan.look != "pictures",
                   have=_have(ctx, f"{x.title} {x.second_line}"))
        sc = [Scene(heading=x.title, quote=x.quote, mood=x.mood if x.mood in moods else "explain", lines=s.lines, visual=_visual(ctx, s))]
        out.append(set_times(Video(kind="short", id=f"short-{i + 1:02d}", title=x.title, second_line=x.second_line, question=x.question, mood=sc[0].mood, language=language, scenes=sc), c))
    return out


def _place(ctx, scenes: List[Scene], plan: VideoPlan) -> None:
    """Your own pictures and clips go into the scene you name; the model never claims a file exists. "library:<id>" takes one from the library."""
    for i in plan.images:
        n = int(i.get("scene") or 0)
        if not 1 <= n <= len(scenes):
            continue
        if str(i.get("file") or "").startswith("library:"):
            scenes[n - 1].visual = _from_library(ctx, i["file"][8:].strip())
            continue
        src = str(i.get("source") or "").strip() or None
        kind = "clip" if i.get("kind") == "clip" else "picture"
        scenes[n - 1].visual = Visual(kind=kind, shows=str(i.get("shows") or scenes[n - 1].heading), file=str(i.get("file") or "") or None, source=src, on_screen=f"Source: {src}" if src else None)


# ---------- files ----------

def clock(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def narration(v: Video) -> str:
    """The form the voice script reads: one block per scene, spoken lines starting with '> '. English lines stand beside, not in it."""
    out = [f"# {v.title}", ""]
    for s in v.scenes:
        out += [f"## SLIDE {s.n}", f"<!-- {s.heading}; mood {s.mood} -->", ""] + [f"> {x.say}" for x in s.lines] + [""]
    return "\n".join(out)


def script(v: Video, plan: VideoPlan, problems: List[str]) -> str:
    cell = lambda t: str(t or "").replace("|", "/").replace("\n", " ")
    who = {"none": "voice still open", "recorded": "you read it", "clone": f"cloned voice of {plan.voice.get('person')}"}.get(plan.voice.get("engine"), "voice still open")
    out = [f"# {v.title}", "", v.second_line, "", f"About {clock(v.seconds)} at the set speaking pace. Voice: {who}. Every time here is an estimate from the number of words.", "",
           "| # | Time | Picture | Said | On the screen | Music mood |", "|---|---|---|---|---|---|",
           f"| | 0:00 | Title slide, {v.title_slide:g} s | | {cell(v.title)}. {cell(v.second_line)} | {v.mood} |"]
    for s in v.scenes:
        vis = s.visual
        pic = (f"{vis.kind}: {vis.shows}" + (f" ({vis.file})" if vis.file else " (still to be made or found)")) if vis else "still open"
        said = " ".join(x.say + (f" [{x.english}]" if x.english and v.language != "en" else "") for x in s.lines)
        on = "; ".join(x for x in (s.heading if v.kind == "long" else "", vis.on_screen if vis else "", "English translation under the caption" if v.language != "en" else "") if x)
        out.append(f"| {s.n} | {clock(s.starts)} | {cell(pic)} | {cell(said)} | {cell(on)} | {s.mood} |")
    out += [f"| | {clock(v.seconds - v.closing_slide)} | Closing slide, {v.closing_slide:g} s | | {cell(v.question)} | {v.mood} |", ""]
    if v.kind == "long":
        out += ["## Chapters", "", "0:00 " + v.title] + [f"{clock(s.starts)} {s.heading}" for s in v.scenes[1:]] + [""]
    if problems:
        out += ["## Still to settle", ""] + [f"- {p}" for p in problems] + [""]
    return "\n".join(out)


def handoff(plan: VideoPlan) -> Dict[str, Any]:
    """What the renderer needs, under its own field names. Cut points come from the recorded voice, so they are named as missing."""
    def one(v: Video) -> Dict[str, Any]:
        return {"id": v.id, "shape": "1920x1080" if v.kind == "long" else "1080x1920", "title": {"text": v.title, "context": v.second_line, "seconds": v.title_slide}, "mood": v.mood,
                "language": v.language, "narration": f"narration-{v.id}.md", "marks": [{"slide": s.n, "text": s.heading, "mood": s.mood, "estimate": s.starts} for s in v.scenes],
                "inserts": [{"slide": s.n, **s.visual.model_dump(exclude_none=True)} for s in v.scenes if s.visual],
                "english": [{"slide": s.n, "line": i + 1, "text": x.english} for s in v.scenes for i, x in enumerate(s.lines) if x.english and v.language != "en"],
                "end_card": {"question": v.question, "seconds": v.closing_slide}, "estimated_seconds": v.seconds}
    return {"format": "farocast-video-handoff", "version": 1, "source": plan.source_title, "link": plan.link, "look": plan.look, "voice": plan.voice, "people": plan.people,
            "music_ideas": plan.music_ideas, "credits": plan.credits, "videos": [one(v) for v in plan.videos],
            "still_needed": ["the spoken audio and its word timings (parts and at, in seconds)", "a cleared music track for each mood, with its credit",
                             "every picture that has no file yet"]}


def write_files(folder: pathlib.Path, plan: VideoPlan, problems: Dict[str, List[str]], blocked: List[str]) -> List[str]:
    d = folder / "video"
    d.mkdir(parents=True, exist_ok=True)
    names = []

    def put(name: str, text: str):
        (d / name).write_text(text, encoding="utf-8")
        names.append(f"video/{name}")
    for v in plan.videos:
        put(f"{v.id}-script.md", script(v, plan, problems.get(v.id, [])))
        put(f"narration-{v.id}.md", narration(v))
    put("plan.json", json.dumps({**plan.model_dump(), "problems": problems, "blocked": blocked}, indent=1, ensure_ascii=False))
    f = d / "handoff.json"
    if blocked or any(problems.values()):
        f.unlink(missing_ok=True)  # an older one must not stay behind when a consent was withdrawn
    else:
        put("handoff.json", json.dumps(handoff(plan), indent=1, ensure_ascii=False))
    return names
