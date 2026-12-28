"""Publish runs: one recorded, step-by-step attempt to publish a queued post.

Steps: rules check (code) -> model review (local model) -> [dry run, if safety.dry_run_first] -> post (browser worker,
with its log lines streamed into the step while it works) -> record (ledger). Every step keeps its start, end,
duration, a one-line detail and its log, so Studio can show where a run is and why it stopped. A failed browser step
saves a screenshot of the tab. One run per post at a time: the lock against double posting.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import pathlib
import re
import threading
import time
import traceback
import urllib.request
import uuid
from typing import Any, Dict, Optional

from agent import override
from agent import review as review_prompt
from agent.runtime import chat_json, session_factory, settings
from content_lint import lint_text, load_config as lint_config
from content_lint.images import image_findings
from db import ledger

_LOCK = threading.Lock()
_REVIEWS: Dict[str, dict] = {}  # prompt and text hash -> model review; the same check is not asked twice


def review(text: str, cfg, platform: Optional[str] = None, source: Optional[str] = None) -> dict:
    """Model review of a post (prompt from agent.review), cached so Compose and the publish run do not ask twice."""
    import hashlib
    system = review_prompt.build_prompt(cfg, platform)
    user = review_prompt.user_message(text, source)
    key = hashlib.sha256((system + "\0" + user).encode()).hexdigest()
    if key not in _REVIEWS:
        r = chat_json("lint_rewrite", system, user, cfg)
        if len(_REVIEWS) > 200:
            _REVIEWS.clear()
        _REVIEWS[key] = r
    return dict(_REVIEWS[key])


def runs_dir(cfg) -> pathlib.Path:
    st = cfg.get("storage") or {}
    return pathlib.Path(st.get("runs_dir") or (pathlib.Path(st["backups_dir"]).parent / "runs")).expanduser()


def now():
    return dt.datetime.now(dt.timezone.utc)


def _plain(msg: str) -> str:
    msg = re.sub(r"\x1b\[[0-9;]*m", "", msg or "")
    first = next((l.strip() for l in msg.splitlines() if l.strip()), "")
    hints = [
        (r"page\.goto: Timeout", "The page did not open in time. Check that Chrome is open, online and logged in."),
        (r"ERR_ABORTED|ERR_NAME_NOT_RESOLVED|ERR_INTERNET", "The page could not be reached. Check the internet connection."),
        (r"locator\.(click|waitFor).*Timeout", "A button or box did not appear in time. The site may have changed its layout or shown a pop-up; see the screenshot."),
        (r"Connection refused|urlopen error", "The browser worker is not running. Start it with: ./farocast start --browser"),
        (r"refusing to publish without approval", "This post has no approval."),
    ]
    for rx, hint in hints:
        if re.search(rx, msg):
            return f"{hint} ({first[:160]})"
    return first[:300]


class Recorder:
    """Writes the run row after every change so a polling UI sees progress."""

    def __init__(self, Session, run_id):
        self.Session, self.id = Session, run_id
        self.label = "Publish run"  # "Posting to linkedin" or "Rehearsal on x", set by execute()

    def _say(self, kind, title, detail="", level="debug", notify=None):
        from agent import activity
        activity.emit(f"publish.{kind}", title, detail, level=level, source="publish", data={"run": str(self.id)},
                      notify=notify)

    def _update(self, fn):
        with self.Session() as s:
            r = s.get(ledger.PublishRun, self.id)
            fn(r)
            s.commit()

    def begin(self, name: str):
        step = {"name": name, "status": "running", "started_at": now().isoformat(), "log": []}
        self._say("step", f"{self.label}: {name}")
        self._update(lambda r: (setattr(r, "steps", [*copy.deepcopy(r.steps or []), step]), setattr(r, "current_step", name)))

    def _last(self, fn):
        def apply(r):
            steps = copy.deepcopy(r.steps or [])  # a new object, so the database sees the change
            fn(steps[-1])
            r.steps = steps
        self._update(apply)

    def log(self, lines):
        self._last(lambda st: st.__setitem__("log", list(lines)))

    def end(self, status: str, detail: str = "", data: Any = None):
        self._say("step_end", f"{self.label}: step {status}", detail)

        def fin(st):
            st["status"], st["detail"], st["ended_at"] = status, detail, now().isoformat()
            st["ms"] = int((now() - dt.datetime.fromisoformat(st["started_at"])).total_seconds() * 1000)
            if data is not None:
                st["data"] = data
        self._last(fin)

    def finish(self, status: str, error: Optional[str] = None, result: Optional[dict] = None):
        url = (result or {}).get("url") if isinstance(result, dict) else None
        self._say("finished" if status == "ok" else status, f"{self.label}: " + {"ok": "done", "failed": "FAILED"}.get(status, status),
                  error or url or "", level={"ok": "info", "failed": "error"}.get(status, "warn"))

        def fin(r):
            r.status, r.error, r.result, r.ended_at, r.current_step = status, error, result, now(), None
        self._update(fin)


def _worker_url(cfg, path):
    return f'http://{cfg["browser"]["worker_host"]}:{cfg["browser"]["worker_port"]}{path}'


def worker_tasks(cfg) -> list:
    try:
        with urllib.request.urlopen(_worker_url(cfg, "/health"), timeout=5) as r:
            return json.loads(r.read()).get("tasks", [])
    except Exception:
        return []


def _call_worker(cfg, rec: Recorder, task: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Run a worker task, streaming its progress lines into the current step every second."""
    box: Dict[str, Any] = {}

    def call():
        try:
            req = urllib.request.Request(_worker_url(cfg, "/run"), data=json.dumps({"task": task, "args": args}).encode(),
                                         headers={"content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=900) as r:
                box["res"] = json.loads(r.read())
        except Exception as exc:
            box["res"] = {"ok": False, "error": str(exc), "log": []}

    t = threading.Thread(target=call, daemon=True)
    t.start()
    seen = 0
    while t.is_alive():
        time.sleep(1)
        try:
            with urllib.request.urlopen(_worker_url(cfg, "/progress"), timeout=3) as r:
                prog = json.loads(r.read())
            if prog.get("run") == args.get("_run", {}).get("id") and len(prog.get("lines", [])) != seen:
                seen = len(prog["lines"])
                rec.log(prog["lines"])
        except Exception:
            pass
    res = box["res"]
    rec.log(res.get("log") or [])
    return res


def in_quiet_hours(cfg, at: Optional[dt.datetime] = None) -> bool:
    """True inside safety.quiet_hours (local time, may wrap past midnight)."""
    q = (cfg.get("safety") or {}).get("quiet_hours") or {}
    if not q.get("start") or not q.get("end"):
        return False
    t = (at or dt.datetime.now()).astimezone().strftime("%H:%M")
    a, b = str(q["start"]).zfill(5), str(q["end"]).zfill(5)
    return a <= t < b if a <= b else (t >= a or t < b)


def cap_reached(platform: str, cfg, Session) -> Optional[str]:
    """A reason when today's posts on this platform already reached safety.daily_caps, else None."""
    cap = int(((cfg.get("safety") or {}).get("daily_caps") or {}).get(platform) or 0)
    if not cap:
        return None
    start_of_day = dt.datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(dt.timezone.utc)
    with Session() as s:
        n = s.query(ledger.PublishRun).filter(ledger.PublishRun.platform == platform, ledger.PublishRun.status == "ok",
                                              ledger.PublishRun.trigger != "rehearsal",
                                              ledger.PublishRun.started_at >= start_of_day.replace(tzinfo=None)).count()
    return f"{platform} already had {n} post(s) today; the daily cap is {cap} (Settings > Safety and schedule)." if n >= cap else None


def start(entry_id: str, trigger: str = "manual", background: bool = True) -> Dict[str, Any]:
    """Start a run for an approved entry, or return the run already going for it.
    trigger "rehearsal": every step runs but the browser step only types and reads back; nothing is posted and the
    post needs no approval."""
    cfg = settings()
    Session = session_factory(cfg)
    with _LOCK, Session() as s:
        e = s.get(ledger.ScheduleEntry, uuid.UUID(entry_id))
        if e is None:
            raise ValueError("post not found")
        if not e.approved_by and trigger != "rehearsal":
            raise ValueError("this post is not approved")
        if e.status == "posted":
            raise ValueError("this post is already live")
        if trigger != "rehearsal":
            why = cap_reached(e.platform, cfg, Session)
            if why:
                raise ValueError(why)
        running = s.query(ledger.PublishRun).filter_by(schedule_entry_id=e.id, status="running").first()
        if running:
            return {"run": str(running.id), "already_running": True}
        run = ledger.PublishRun(schedule_entry_id=e.id, platform=e.platform, trigger=trigger, status="running", steps=[])
        s.add(run)
        s.add(ledger.AuditEvent(actor=f"agent:publish ({trigger})", action="run_started", entity_type="schedule_entry",
                                entity_id=entry_id))
        s.commit()
        run_id = run.id
    if background:
        threading.Thread(target=execute, args=(run_id,), name=f"run-{run_id}", daemon=True).start()
    else:
        execute(run_id)
    return {"run": str(run_id), "already_running": False}


def _attached(images, root: pathlib.Path):
    """Images stored with a queued post ({"path", "alt"}, paths inside the workspace) in the image check's shape."""
    out = []
    for im in images or []:
        rel = str(im.get("path") or "")
        p = (root / rel).resolve() if rel else None
        ok = p is not None and p.is_file() and root.resolve() in p.parents
        out.append({"src": rel, "alt": im.get("alt"), "path": str(p) if ok else None})
    return out


def _video_roots(cfg, root: pathlib.Path) -> list:
    """Where a video to upload may lie: the workspace, then api.video_roots from settings."""
    extra = ((cfg.get("api") or {}).get("video_roots")) or []
    return [root] + [pathlib.Path(str(r)).expanduser() for r in extra]


AUTH_REFUSALS = ("token_expired", "scope_missing", "not_connected")   # the API said no before anything was posted


def _browser_instead(cfg, platform: str, extra: Dict[str, Any], exc: Exception) -> bool:
    """API first, then the browser: when the API refuses the sign-in or a permission, nothing was posted, so a text
    post goes through the browser worker instead, where it has a post task (api.browser_fallback). Videos never do (no
    browser task uploads them), nor any other error, which could come after the post was made. The browser route still
    needs your browser consent for the platform."""
    from chief import doctor
    from platform_api._http import NotConnected
    if extra.get("video") or not (cfg.get("api") or {}).get("browser_fallback", True):
        return False
    code = "not_connected" if isinstance(exc, NotConnected) else doctor.classify(str(exc))
    if code not in AUTH_REFUSALS:
        return False
    try:
        return f"{platform}.post" in worker_tasks(cfg)
    except Exception:  # noqa: BLE001  (no worker: the API's own stop stands)
        return False


def execute(run_id) -> None:
    cfg = settings()
    Session = session_factory(cfg)
    rec = Recorder(Session, run_id)
    with Session() as s:
        run = s.get(ledger.PublishRun, run_id)
        e = s.get(ledger.ScheduleEntry, run.schedule_entry_id)
        item = s.get(ledger.ContentItem, e.content_item_id)
        entry_id, platform, by, rehearsal = e.id, e.platform, e.approved_by, run.trigger == "rehearsal"
        text, general = (item.extra or {}).get("text", ""), (item.extra or {}).get("general", False)
        ov = override.active(item.extra, text)  # "approve anyway", only while the text is unchanged
        attached = list((item.extra or {}).get("images") or [])
        extra = dict(item.extra or {})
    shots = runs_dir(cfg) / str(run_id)
    shots.mkdir(parents=True, exist_ok=True)
    rec.label = f"Rehearsal on {platform} (nothing is posted)" if rehearsal else f"LIVE posting to {platform}"
    rec._say("start", f"{rec.label}: started", f"{text[:120]}{'...' if len(text) > 120 else ''}",
             level="info" if rehearsal else "warn")

    def fail(msg: str, raw: Optional[str] = None, data=None):
        rec.end("failed", msg, data)
        rec.finish("failed", msg, {"raw": raw} if raw else None)
        if rehearsal:  # a failed rehearsal says what to fix; the post itself is untouched
            return
        with Session() as s:
            e = s.get(ledger.ScheduleEntry, entry_id)
            e.status, e.error = "failed", msg
            s.add(ledger.AuditEvent(actor="agent:publish", action="run_failed", entity_type="schedule_entry",
                                    entity_id=str(entry_id), note=msg))
            s.commit()

    try:
        rec.begin("Rules check")
        root = pathlib.Path(cfg["workspace"]["root"]).expanduser()
        errors = [f for f in lint_text(text, platform, lint_config(root), general=general) if f.severity == "error"]
        imgs = image_findings(text, platform, cfg, [root], _attached(attached, root))
        errors += [f for f in imgs if f.severity == "error"]
        img_warn = [f.message for f in imgs if f.severity != "error"]
        if errors and ov and ov.get("lint"):
            rec.end("ok", "Your automatic checks found: " + "; ".join(f.message for f in errors) + ". Sent on because it was "
                    + override.describe(ov), {"overridden": [f.__dict__ for f in errors], "override": ov})
        elif errors:
            return fail("Your writing rules stopped it: " + "; ".join(f.message for f in errors), data=[f.__dict__ for f in errors])
        else:
            rec.end("ok", "Passes your writing rules." + (" Image check: " + "; ".join(img_warn) + "." if img_warn else ""),
                    {"image_warnings": img_warn} if img_warn else None)

        rec.begin("Model review")
        if ov and ov.get("review"):
            rec.end("skipped", "Skipped: " + override.describe(ov), {"override": ov})
        else:
            rv = review(text, cfg, platform)
            if not rv.get("ok", False):
                return fail(f'{rv.get("_model")} found: ' + "; ".join(rv.get("issues") or ["a problem"]), data=rv)
            rec.end("ok", f'{rv.get("_model")} found no typos or stray characters.', rv)

        pc = (cfg.get("platforms") or {}).get(platform) or {}
        method = pc.get("method", "manual")

        def record(r):
            rec.begin("Record")
            with Session() as s:
                e = s.get(ledger.ScheduleEntry, entry_id)
                it = s.get(ledger.ContentItem, e.content_item_id)
                e.status, e.live_url, e.error = "posted", r.get("url"), None
                it.status = "published"
                if r.get("url") and not s.query(ledger.Publication).filter_by(platform=platform, url=r["url"]).first():
                    s.add(ledger.Publication(content_item_id=it.id, platform=platform, url=r["url"], published_at=now(),
                                             platform_post_id=r["url"].rstrip("/").split("/")[-1]))
                s.add(ledger.AuditEvent(actor="agent:publish", action="posted", entity_type="schedule_entry",
                                        entity_id=str(entry_id), after=r, note=f"approved by {by}"))
                s.commit()
            rec.end("ok", "Saved the link in the ledger.")
            rec.finish("ok", result=r)

        if method == "manual" or pc.get("enabled") is False:
            rec.begin("Post")
            msg = (f"{platform} is set to manual posting. Copy the text, post it yourself, then use Mark as posted with "
                   "the link." if method == "manual" else f"{platform} is turned off in Settings > Platforms.")
            acc = ((cfg.get("workspace_settings") or {}).get("accounts") or {}).get(platform) or {}
            if method == "manual" and isinstance(acc, dict) and (acc.get("admin_url") or acc.get("page_url")):
                msg += f' Start the post here: {acc.get("admin_url") or acc["page_url"]}.'  # a LinkedIn page
            if method == "manual" and pc.get("manual_note"):
                msg += " " + pc["manual_note"]
            rec.end("skipped", msg)
            rec.finish("stopped", msg)
            with Session() as s:
                e = s.get(ledger.ScheduleEntry, entry_id)
                e.method, e.error = "manual", msg
                s.commit()
            return

        def by_api() -> Optional[str]:
            """method: api. Posts through the official API and records it. Returns "browser" when the API refused the
            sign-in or a permission before anything was posted, so the browser route below takes the post instead."""
            from platform_api import get as api_adapter
            from platform_api._http import ApiError
            from platform_api._video import meta as video_meta, video_file
            ad = api_adapter(platform)
            if ad is None:
                return fail(f"There is no API publisher for {platform}; choose manual or browser in Settings > Platforms.")
            video = extra.get("video")
            if video and not hasattr(ad, "upload"):
                return fail(f"{platform} takes no video through its API; post it yourself.")
            if not video and not hasattr(ad, "post"):
                return fail(f"{platform} takes only videos through its API; attach the video file, or post it yourself.")
            try:
                if rehearsal:
                    rec.begin("Rehearsal through the API")
                    who = ad.check(pc)
                    vf = video_file(video, _video_roots(cfg, root)) if video else None
                    rec.end("ok", f"Signed in as {who.get('account')}." + (f" Video {vf.name} found." if vf else "")
                            + " Nothing was posted.", who)
                    return rec.finish("ok", result={"rehearsal": True, **who})
                if video:  # a read-only check first, so a wrong account never receives a long upload
                    rec.begin("Connection check")
                    who = ad.check(pc)
                    vf = video_file(video, _video_roots(cfg, root))
                    rec.end("ok", f"Signed in as {who.get('account')}; {vf.name}, {vf.stat().st_size / 1e6:.1f} MB.", who)
                    rec.begin("Upload through the API")
                    r = ad.upload(vf, video_meta(text, video, vf), pc)
                else:
                    rec.begin("Post through the API")
                    r = ad.post(text, pc)
                rec.end("ok", "Posted: " + (r.get("url") or r.get("id") or "link not returned")
                        + (f" ({r['privacy']})" if r.get("privacy") else ""), r)
            except (ApiError, OSError) as exc:
                if not rehearsal and _browser_instead(cfg, platform, extra, exc):
                    rec.end("skipped", f"The API refused it before anything was posted ({str(exc)[:200]}). The browser route takes it instead.")
                    return "browser"
                return fail(str(exc))
            if video and platform == "youtube" and r.get("id"):
                from agent import youtube_steps
                if youtube_steps.wanted(video):  # the video is up: a step that fails is reported, not a failed post
                    rec.begin("Thumbnail and captions")
                    shot = str(shots / "youtube-studio-failed.png")
                    studio = youtube_steps.studio_route(  # experimental and off unless experimental.youtube_studio
                        cfg, lambda task, args: _call_worker(cfg, rec, task, {**args, "_run": {"id": str(run_id), "screenshot": shot}}),
                        lambda: worker_tasks(cfg))
                    rows = youtube_steps.finish(pc, r["id"], video, _video_roots(cfg, root), studio)
                    rec.end("ok" if all(x["ok"] for x in rows) else "skipped", youtube_steps.summary(rows), rows)
                    r = {**r, "steps": rows}
            if not r.get("url") and r.get("id"):
                r = {**r, "url": f"{platform}:{r['id']}"}
            return record(r)

        if method == "api" and by_api() != "browser":
            return

        if not ((cfg.get("safety") or {}).get("browser_consent") or {}).get(platform):
            rec.begin("Browser")
            return fail(f"Browser automation for {platform} is off. Read and accept the warning in Settings > Platforms "
                        "first, or switch the platform to manual posting.")

        tasks = worker_tasks(cfg)
        if not tasks:
            rec.begin("Browser")
            return fail("The browser worker is not running. Start it with: ./farocast start --browser")
        if rehearsal:
            rec.begin("Rehearsal in the browser")
            if f"{platform}.dry_run" not in tasks:
                rec.end("skipped", f"No browser rehearsal for {platform} yet.")
                return rec.finish("ok", result={"rehearsal": True})
            res = _call_worker(cfg, rec, f"{platform}.dry_run",
                               {"text": text, "_run": {"id": str(run_id), "screenshot": str(shots / "rehearsal-failed.png")}})
            if not (res.get("ok") and res["result"].get("verified")):
                return fail(_plain(res.get("error") or "the text could not be typed cleanly"), res.get("error"),
                            {"screenshot": res.get("screenshot"), "result": res.get("result")})
            rec.end("ok", "Typed, read back and matched, then removed again. Nothing was posted.", res["result"])
            return rec.finish("ok", result={"rehearsal": True, **res["result"]})
        if f"{platform}.post" not in tasks:
            rec.begin("Post")
            msg = f"Posting to {platform} is not automated yet. Post it yourself, then use Mark as posted with the link."
            pc = (cfg.get("platforms") or {}).get(platform) or {}
            if pc.get("upload_url"):
                msg += f' Upload page: {pc["upload_url"]}'
            if pc.get("manual_note"):
                msg += " " + pc["manual_note"]
            rec.end("skipped", msg)
            rec.finish("stopped", msg)
            with Session() as s:
                e = s.get(ledger.ScheduleEntry, entry_id)
                e.method, e.error = "manual", msg
                s.commit()
            return

        run_args = {"id": str(run_id)}
        if cfg["safety"].get("dry_run_first"):
            rec.begin("Dry run")
            res = _call_worker(cfg, rec, f"{platform}.dry_run",
                               {"text": text, "_run": {**run_args, "screenshot": str(shots / "dry-run-failed.png")}})
            if not (res.get("ok") and res["result"].get("verified")):
                return fail(_plain(res.get("error") or "the text could not be typed cleanly"), res.get("error"),
                            {"screenshot": res.get("screenshot")})
            rec.end("ok", "Typed and read back correctly, then cleared.")

        rec.begin("Post")
        res = _call_worker(cfg, rec, f"{platform}.post",
                           {"text": text, "approved": True, "_run": {**run_args, "screenshot": str(shots / "post-failed.png")}})
        if not res.get("ok"):
            return fail(_plain(res.get("error", "")), res.get("error"), {"screenshot": res.get("screenshot")})
        r = res["result"]
        rec.end("ok", ("Already live, not posted again: " if r.get("already_live") else "Posted: ") + (r.get("url") or "link not found yet"), r)
        record(r)
    except Exception as exc:
        fail(_plain(str(exc)), traceback.format_exc())


def recover_stale() -> int:
    """Runs left 'running' by a restart cannot finish; mark them stopped so the post can be tried again."""
    Session = session_factory(settings())
    with Session() as s:
        rows = s.query(ledger.PublishRun).filter_by(status="running").all()
        for r in rows:
            r.status, r.ended_at, r.error = "stopped", now(), "Studio restarted while this run was going. Check the platform before trying again."
        s.commit()
        return len(rows)
