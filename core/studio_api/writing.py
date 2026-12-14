"""Studio writing endpoints: rule files, the idea chat, research briefs, deriving posts from an article, and
sending a topic's post files for approval. Mounted by app.py. Helpers come from app.py at call time.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re
from typing import Any, Dict, List, Optional

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import rulefiles
from rulefiles import packs as rule_packs
from agent.runtime import chat_json, chat_text
from content_lint import lint_text, load_config as lint_config
from content_lint.images import describe as describe_image, spec_for as image_spec
from content_lint.lint import split_thread

router = APIRouter()
_FRONT = re.compile(r"\A---\n(.*?)\n---\n?", re.S)


def _app():
    from studio_api import app as A  # noqa: WPS433 (deferred: app.py imports this module)
    return A


def _rules_dir():
    A = _app()
    return rulefiles.rules_dir(A.workspace_root(), A.cfg().get("workspace_settings"))


def _backups():
    return pathlib.Path(_app().cfg()["storage"]["backups_dir"]).expanduser() / "rules"


def front_matter(text: str):
    m = _FRONT.match(text)
    head = {}
    if m:
        try:
            head = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            head = {}
    return head, text[m.end():] if m else text


# ---------- rule files ----------

@router.get("/api/rules")
def rules_list():
    A = _app()
    folder = _rules_dir()
    lint_rel = ((A.cfg().get("workspace_settings") or {}).get("content") or {}).get("lint_profile") or ".farocast/lint.yaml"
    lint_file = A.workspace_root() / lint_rel
    return {"folder": str(folder), "files": rulefiles.list_rules(folder),
            "lint": {"path": lint_rel, "text": lint_file.read_text(encoding="utf-8") if lint_file.exists() else ""}}


class RuleText(BaseModel):
    text: str


@router.put("/api/rules/{name}")
def rules_save(name: str, body: RuleText):
    A = _app()
    if name == "lint.yaml":  # the machine-checked rules
        try:
            yaml.safe_load(body.text)
        except yaml.YAMLError as exc:
            raise HTTPException(400, f"lint.yaml is not valid YAML: {exc}")
        lint_rel = ((A.cfg().get("workspace_settings") or {}).get("content") or {}).get("lint_profile") or ".farocast/lint.yaml"
        f = A.workspace_root() / lint_rel
        bk = _backups()
        bk.mkdir(parents=True, exist_ok=True)
        if f.exists():
            (bk / f"lint.yaml.{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.bak").write_text(f.read_text(encoding="utf-8"))
        tmp = f.with_suffix(".yaml.tmp")
        tmp.write_text(body.text, encoding="utf-8")
        tmp.replace(f)
        return {"name": name, "saved": True}
    try:
        return rulefiles.save_rule(_rules_dir(), name, body.text, _backups())
    except (ValueError, yaml.YAMLError) as exc:
        raise HTTPException(400, str(exc))


@router.delete("/api/rules/{name}")
def rules_delete(name: str):
    if name == "lint.yaml":
        raise HTTPException(400, "lint.yaml holds the automatic checks; edit it instead of deleting it")
    try:
        r = rulefiles.delete_rule(_rules_dir(), name, _backups())
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except FileNotFoundError:
        raise HTTPException(404, f"{name} does not exist")
    _audit_rule("rule_deleted", name, {"kept_at": r["kept_at"]})
    return r


class PackRequest(BaseModel):
    pack: str = "platforms"


@router.get("/api/rules/packs")
def rules_packs():
    """Starter packs that can be copied into the workspace (folders under examples/rules)."""
    return {"packs": rule_packs.available()}


@router.post("/api/rules/install-pack")
def rules_install_pack(body: PackRequest):
    """Copy a starter pack's rule files into the rules folder. Files you already have are never replaced."""
    try:
        r = rule_packs.install(body.pack, _rules_dir())
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    _audit_rule("rule_pack_installed", body.pack, r)
    return r


class RuleName(BaseModel):
    name: str


@router.post("/api/rules/{name}/rename")
def rules_rename(name: str, body: RuleName):
    try:
        r = rulefiles.rename_rule(_rules_dir(), name, body.name)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except FileNotFoundError:
        raise HTTPException(404, f"{name} does not exist")
    except FileExistsError:
        raise HTTPException(409, f"{body.name} already exists")
    _audit_rule("rule_renamed", body.name, {"from": name})
    return r


def _audit_rule(action: str, name: str, after: Dict[str, Any]) -> None:
    A = _app()
    with A.db() as s:
        s.add(A.ledger.AuditEvent(actor="studio", action=action, entity_type="rule", entity_id=name, after=after))
        s.commit()


# ---------- ideas ----------

IDEAS_SYSTEM = """You are the idea partner of a writer who publishes long articles and short posts derived from them.
Help find strong topics and angles: concrete, evidence-
led, with a clear position. Suggest what would need research, and which of the writer's past topics an idea builds
on. Keep answers short and specific; numbered options when offering several. Do not invent facts or sources; say
what must be checked. Write in plain text.

The writer's rules:
{rules}

Recent topics (newest first):
{topics}"""


class Chat(BaseModel):
    messages: List[Dict[str, str]]


@router.post("/api/ideas/chat")
def ideas_chat(body: Chat):
    A = _app()
    with A.db() as s:
        ts = s.query(A.ledger.Topic).order_by(A.ledger.Topic.updated_at.desc()).limit(40).all()
        topics = "\n".join(f"- {t.title or t.slug} ({t.status})" for t in ts) or "- none yet"
    system = IDEAS_SYSTEM.format(rules=rulefiles.rules_for(_rules_dir(), None, "ideas") or "(none set)", topics=topics)
    msgs = [{"role": "system", "content": system}] + [m for m in body.messages if m.get("role") in ("user", "assistant")][-16:]
    try:
        return chat_text("ideas", msgs, A.cfg(), max_tokens=2500)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))


class Idea(BaseModel):
    title: str
    notes: str = ""
    platforms: List[str] = []


def _slug(t: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", t.lower())).strip("-")[:80] or "idea"


@router.post("/api/ideas")
def idea_save(body: Idea):
    """An idea becomes a project: its own folder for research, images, videos and every platform's post."""
    from studio_api.library import create_project
    return {"slug": create_project(body.title, body.notes)}


@router.get("/api/ideas")
def ideas_list():
    A = _app()
    with A.db() as s:
        rows = s.query(A.ledger.Topic).filter(A.ledger.Topic.status.in_(["idea", "outline", "research"])) \
            .order_by(A.ledger.Topic.updated_at.desc()).all()
        return [{"slug": t.slug, "title": t.title, "status": t.status, "notes": t.notes,
                 "updated": A.iso(t.updated_at)} for t in rows]


class Brief(BaseModel):
    platforms: List[str] = []
    extra: str = ""


@router.post("/api/ideas/{slug}/brief")
def idea_brief(slug: str, body: Brief):
    """Write a research brief into the workspace for an outside research agent (for now Claude Code)."""
    A = _app()
    c = A.cfg()
    with A.db() as s:
        t = s.query(A.ledger.Topic).filter_by(slug=slug).first()
        if not t:
            raise HTTPException(404, "idea not found")
        title, notes = t.title or slug, t.notes or ""
        t.status = "outline"
        s.add(A.ledger.AuditEvent(actor="studio", action="brief_written", entity_type="topic", entity_id=slug))
        s.commit()
    rel = pathlib.Path(c["briefs"]["dir"].format(slug=slug)) / f"{dt.date.today().isoformat()}-research-brief.md"
    f = A.workspace_root() / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    plats = ", ".join(body.platforms) or "the usual set for this folder"
    f.write_text(f"""---
topic: {slug}
title: "{title.replace('"', "'")}"
status: brief
created: {dt.date.today().isoformat()}
platforms: [{", ".join(body.platforms)}]
---

# Research brief: {title}

## The idea
{notes or "(no notes yet)"}

{body.extra}

## What to produce
- Research the topic properly: primary sources first, every figure checked, sources saved and logged as this folder's rules require.
- Write the main article and the platform versions for: {plats}. Use this folder's own writing workflow and rules.
- Put the files in `{slug}/<platform>/posts/` with front matter (platform, date, status, and the article links once live).
- When done, Farocast Studio picks the files up from Library > {slug}, where they are sent for approval and posted.
""", encoding="utf-8")
    return {"path": str(rel), "command": c["briefs"]["command"].format(path=rel)}


# ---------- topic files: what is ready to post ----------

def _platform_of(post: pathlib.Path, topic_dir: pathlib.Path, c) -> str:
    """The platform of <topic>/<folder>[/<sub>]/posts/<file>: a nested folder such as linkedin/newsletter is matched
    as a whole first, then the folder's own name."""
    maps = (c.get("layout") or {}).get("platform_folders") or {}
    folder = post.parent.parent
    try:
        rel = folder.relative_to(topic_dir).as_posix()
    except ValueError:
        rel = folder.name
    return maps.get(rel) or maps.get(folder.name, folder.name)


@router.get("/api/topics/{slug}/files")
def topic_files(slug: str):
    A = _app()
    c = A.cfg()
    root = A.workspace_root()
    d = (root / slug).resolve()
    if root.resolve() not in d.parents or not d.is_dir():
        raise HTTPException(404, "no folder for this topic in the workspace")
    out = []
    for f in sorted(d.glob((c.get("layout") or {}).get("posts_glob", "*/posts/*.md"))):
        text = f.read_text(encoding="utf-8")
        head, body = front_matter(text)
        platform = _platform_of(f, d, c)
        parts = split_thread(text) if platform == "x" else [body.strip()]
        out.append({"path": str(f.relative_to(root)), "platform": platform, "status": str(head.get("status") or "draft"),
                    "title": head.get("title") or f.stem, "words": len(body.split()), "parts": len(parts),
                    "preview": body.strip()[:280], "links": {k: v for k, v in head.items() if str(k).endswith("_url")}})
    return out


class QueueFiles(BaseModel):
    paths: List[str]
    scheduled_for: Optional[str] = None


@router.post("/api/topics/{slug}/queue")
def topic_queue(slug: str, body: QueueFiles):
    """Send post files for approval. An X file with numbered parts becomes one post per part."""
    A = _app()
    c = A.cfg()
    root = A.workspace_root().resolve()
    posts = []
    for rel in body.paths:
        f = (root / rel).resolve()
        if root not in f.parents or not f.exists():
            raise HTTPException(400, f"not a workspace file: {rel}")
        text = f.read_text(encoding="utf-8")
        platform = _platform_of(f, (root / slug).resolve(), c)
        parts = split_thread(text) if platform == "x" else [front_matter(text)[1].strip()]
        posts += [A.PlatformPost(platform=platform, text=p.strip()) for p in parts if p.strip()]
    if not posts:
        raise HTTPException(400, "nothing to send")
    return A.queue(A.QueueRequest(posts=posts, general=False, topic=slug, scheduled_for=body.scheduled_for))


# ---------- derive: write the other platforms from one article ----------

class Derive(BaseModel):
    source: str  # workspace-relative path of the main article
    targets: List[str]


DERIVE_SYSTEM = """You write one platform's posts from the author's own article, in the author's voice.
Use only facts that are in the article. Follow the rules below exactly. Keep every link exactly as written: when a
post runs long, cut words, never a link.{fold_note}

{rules}

Task: {task}{image_task}
Answer with JSON only: {{"posts": ["<post 1>", "<post 2>"]{image_shape}}}"""

IMAGE_TASK = """
Image: {needs} Suggest the one image these posts should carry, following any image rules above: its type (diagram,
chart, screenshot, photo or generated illustration), what it shows, a draft alt text, and for a generated image a short
prompt that asks for no text in the image."""
IMAGE_SHAPE = ', "image": {"type": "<type>", "shows": "<what it shows>", "alt": "<alt text>", "prompt": "<prompt or empty>"}'


REPAIR_SYSTEM = """Fix the post so none of the listed problems remain. Keep its meaning, facts, link and voice; change
as little as possible. Every link stays exactly as written; to shorten, cut words or whole sentences, never a link.
When a post is over its limit, aim about a tenth under the limit, since you cannot count characters reliably and
the checker measures the result again. Follow these rules:

{rules}

Answer with JSON only: {{"text": "<the fixed post>"}}"""


@router.get("/api/derive/targets")
def derive_targets():
    """Platforms Write can draft for: those you turned on (all of them while none is on yet), and a LinkedIn page only
    once the workspace names it."""
    A = _app()
    c = A.cfg()
    on = {k for k, v in (c.get("platforms") or {}).items() if v.get("enabled")}
    return [{"platform": k, "label": v.get("label", k), "count": v.get("count", 1)}
            for k, v in ((c.get("derive") or {}).get("targets") or {}).items() if (not on or k in on) and A.offered(k, c)]


@router.post("/api/derive")
def derive(body: Derive):
    A = _app()
    c = A.cfg()
    root = A.workspace_root().resolve()
    f = (root / body.source).resolve()
    if root not in f.parents or not f.exists():
        raise HTTPException(400, "choose a file from the workspace")
    head, article = front_matter(f.read_text(encoding="utf-8"))
    article = article[: int(c["derive"]["max_source_chars"])]
    lcfg = lint_config(A.workspace_root())
    out = {}
    for target in body.targets:
        spec = (c["derive"]["targets"] or {}).get(target)
        if not spec:
            out[target] = {"error": f"no derive settings for {target} (Settings > derive.targets)"}
            continue
        pc = (c.get("platforms") or {}).get(target) or {}
        link = next((head.get(k) for k in spec.get("link_key") or [] if head.get(k)), None)
        task = spec["instructions"].format(count=spec.get("count", 1), link=link or "{article link}",
                                           char_limit=pc.get("char_limit", ""), link_length=pc.get("link_length", ""))
        ispec = image_spec(c, target)
        needs = describe_image(target, ispec)
        fold = lcfg.fold.get(target)
        fold_note = (f" The {spec.get('label', target)} feed shows only about {fold['chars']} characters before "
                     "'...more', so the first sentence must finish inside that and stand on its own.") if fold else ""
        system = DERIVE_SYSTEM.format(rules=rulefiles.rules_for(_rules_dir(), target, "derive"), task=task,
                                      fold_note=fold_note,
                                      image_task=IMAGE_TASK.format(needs=needs) if needs else "",
                                      image_shape=IMAGE_SHAPE if needs else "")
        try:
            r = chat_json("derive", system, f"Article title: {head.get('title', '')}\n\n{article}", c, max_tokens=4000)
        except RuntimeError as exc:
            out[target] = {"error": str(exc)[:300]}
            continue
        # Models sometimes wrap each post as {"text": ...}; accept both shapes.
        posts = [p.get("text", "") if isinstance(p, dict) else p for p in (r.get("posts") or [])]
        posts = [p for p in posts if isinstance(p, str) and p.strip()][: int(spec.get("count", 1)) or None]
        wants_link = link and "{link}" in spec["instructions"]
        done = []
        for p in posts:
            p, fixed = p.strip(), 0
            found = lint_text(p, target, lcfg)
            for _ in range(int(c["derive"].get("repair_rounds", 0))):
                if not found:
                    break
                try:
                    rr = chat_json("derive", REPAIR_SYSTEM.format(rules=rulefiles.rules_for(_rules_dir(), target, "derive")),
                                   "Problems:\n" + "\n".join(f"- {x.message}" for x in found) + f"\n\nPost:\n{p}", c,
                                   max_tokens=2000)
                except RuntimeError:
                    break
                new = (rr.get("text") or "").strip()
                if not new:
                    break
                new_found = lint_text(new, target, lcfg)
                if len(new_found) <= len(found):
                    p, found, fixed = new, new_found, fixed + 1
            if wants_link and link not in p:  # small models drop the link now and then; the post needs it
                p = f"{p.rstrip()}\n\n{link}"
            done.append({"text": p, "fixed": fixed, "findings": [x.__dict__ for x in found]})
        out[target] = {"label": spec.get("label", target), "model": r.get("_model"), "link": link,
                       "warning": None if link else "The article has no live link yet; add it before posting.",
                       "posts": done}
        if needs:  # what the platform takes (from settings) plus the model's suggestion for this piece
            sug = r.get("image") if isinstance(r.get("image"), dict) else {}
            out[target]["image"] = {"needs": needs, "required": ispec.get("image", "optional"),
                                    "sizes": ispec.get("recommended") or [],
                                    **{k: str(sug.get(k) or "").strip() for k in ("type", "shows", "alt", "prompt")}}
    return out


class SaveDerived(BaseModel):
    topic: str
    platform: str
    texts: List[str]
    source: str


@router.post("/api/derive/save")
def derive_save(body: SaveDerived):
    """Keep derived posts as files in the topic folder, so the content folder stays the record."""
    A = _app()
    c = A.cfg()
    root = A.workspace_root().resolve()
    folders = {v: k for k, v in ((c.get("layout") or {}).get("platform_folders") or {}).items()}
    d = root / body.topic / folders.get(body.platform, body.platform) / "posts"
    if root not in d.resolve().parents:
        raise HTTPException(400, "bad topic")
    d.mkdir(parents=True, exist_ok=True)
    head, _ = front_matter((root / body.source).read_text(encoding="utf-8"))
    name = f"{dt.date.today().isoformat()}-{body.topic}-{body.platform}-derived.md"
    f = d / name
    k = 2
    while f.exists():
        f = d / name.replace(".md", f"-{k}.md")
        k += 1
    links = {key: v for key, v in head.items() if str(key).endswith("_url")}
    sep = "\n\n" if body.platform != "x" else ""
    texts = [f"{i + 1}/\n{t}" for i, t in enumerate(body.texts)] if body.platform == "x" and len(body.texts) > 1 else body.texts
    f.write_text("---\n" + yaml.safe_dump({"platform": body.platform, "date": dt.date.today().isoformat(),
                                            "derived_from": body.source, "status": "draft", **links},
                                           sort_keys=False, allow_unicode=True) + "---\n\n" + (sep or "\n\n").join(texts) + "\n",
                 encoding="utf-8")
    return {"path": str(f.relative_to(root))}
