"""Motion graphics on this computer: HTML and CSS animation, captured frame by frame in headless Chromium, encoded by ffmpeg.

Kinds and their fields (spec):
  title        title, line?, kicker?                         a full-frame title card that builds in
  lower_third  name, role                                     an overlay (transparent MOV) for a person's first appearance
  jargon       term, meaning (at most 12 words)               an overlay: the term and its plain meaning, 3 to 5 s
  source       kind (quote, person, figure, chart, event), source, url, read (the day it was read), and per kind:
                 quote: quote (word for word), by, image?     person: name, role, facts (up to 3), image
                 figure: value, unit?, text                   chart: title, bars [{label, value}], mark (the bar that counts)
                 event: date, title, place?, text?, image?
               no slide without its source; the line for the description is added to the job's credits
  diagram      title, steps [text, ...] (2 to 6)              boxes that appear one by one, joined by arrows
  closing      title (the question or the next step), links?  the closing slide with the logo and where to follow

Every full-frame piece is an MP4 (H.264, 4:2:0, a silent AAC track, index at the front) that any player shows; overlays are
a MOV with transparency plus a preview MP4 on the brand ground. Renders run at low priority. `shape` is wide (1920x1080) or
upright (1080x1920). Pictures follow the rules of design.picture: only the job's credited assets and the brand's files.
"""
from __future__ import annotations

import html
import pathlib
import subprocess
from typing import Any, Dict, List, Tuple

from videokit import design as D
from videokit.jobs import VideoKitError, add_credit, browser, conf, duration, light, note_step, playable, read_json, slug, write_json

KINDS = ("title", "lower_third", "jargon", "source", "diagram", "closing")
OVERLAY = {"lower_third", "jargon"}
SECONDS = {"title": 4.0, "lower_third": 5.0, "jargon": 4.5, "source": 7.0, "diagram": 6.0, "closing": 3.5}
NEED = {"title": ("title",), "lower_third": ("name", "role"), "jargon": ("term", "meaning"), "diagram": ("title", "steps"),
        "closing": ("title",), "source": ("kind", "source", "url", "read")}
SOURCE_NEED = {"quote": ("quote", "by"), "person": ("name", "role", "image"), "figure": ("value", "text"), "chart": ("title", "bars"),
               "event": ("date", "title")}

ANIM = """
@keyframes up { from { opacity: 0; transform: translateY(40px) } to { opacity: 1; transform: none } }
@keyframes fade { from { opacity: 0 } to { opacity: 1 } }
@keyframes grow { from { transform: scaleX(0) } to { transform: scaleX(1) } }
@keyframes slide { from { transform: translateX(-110%) } to { transform: none } }
@keyframes out { from { opacity: 1 } to { opacity: 0 } }
@keyframes kb { from { transform: scale(1.0) } to { transform: scale(1.08) } }
.a { animation-fill-mode: both; animation-timing-function: cubic-bezier(.2,.7,.2,1); animation-play-state: paused; }
.rule { transform-origin: left center; }
.box { position: absolute; border-radius: 18px; }
.mark { background: linear-gradient(transparent 55%, rgba(88,184,208,.45) 55%); }
"""

SEEK = """(t) => { for (const a of document.getAnimations()) { a.currentTime = t * 1000; }
  for (const el of document.querySelectorAll('[data-count]')) {
    const s = +el.dataset.start, d = +el.dataset.dur, v = +el.dataset.count, k = Math.min(Math.max((t - s) / d, 0), 1);
    const e = 1 - Math.pow(1 - k, 3); el.textContent = (v * e).toLocaleString('en-US', {maximumFractionDigits: +el.dataset.digits || 0}); }
  return true; }"""


def _e(s: Any) -> str:
    return html.escape(str(s or ""))


def _a(name: str, at: float, dur: float = 0.7) -> str:
    return f"animation-name:{name};animation-delay:{at:.2f}s;animation-duration:{dur:.2f}s;"


def check_spec(kind: str, spec: Dict[str, Any]) -> None:
    if kind not in KINDS:
        raise VideoKitError(f"no motion kind {kind}; known are {', '.join(KINDS)}")
    missing = [k for k in NEED[kind] if spec.get(k) in (None, "", [])]
    if kind == "source":
        sk = spec.get("kind")
        if sk not in SOURCE_NEED:
            raise VideoKitError(f"a source slide is one of {', '.join(SOURCE_NEED)}")
        missing += [k for k in SOURCE_NEED[sk] if spec.get(k) in (None, "", [])]
    if missing:
        raise VideoKitError(f"{kind}: {', '.join(missing)} missing" + (" (no slide without its source: who, the address, the day it was read)"
                                                                       if kind == "source" else ""))
    if kind == "jargon" and len(str(spec["meaning"]).split()) > 12:
        raise VideoKitError("jargon: the meaning has more than 12 words; say it shorter")
    if kind == "diagram" and not 2 <= len(spec["steps"]) <= 6:
        raise VideoKitError("diagram: 2 to 6 steps")
    if spec.get("urdu") and not spec.get("english"):
        raise VideoKitError("Urdu always goes with its English")


def scene(cfg: Dict[str, Any], d: pathlib.Path, kind: str, s: Dict[str, Any], w: int, h: int) -> Tuple[str, float]:
    """The HTML of one motion piece and its length in seconds."""
    b = D.brand(cfg)
    secs = float(s.get("seconds") or SECONDS[kind])
    upright = h > w
    u = h / 1080 if not upright else w / 1080        # one unit: 1 px at 1080 lines (wide) or 1080 columns (upright)
    L = round(110 * u)
    logo = (f'<img class="logo a" src="{D._url(pathlib.Path(b["logo"]))}" style="left:{L}px;bottom:{round(70 * u)}px;height:{round(100 * u)}px;{_a("fade", 0.3)}">'
            if b.get("logo") and pathlib.Path(b["logo"]).is_file() else "")
    body: List[str] = []
    transparent = kind in OVERLAY
    if kind == "title":
        if s.get("kicker"):
            body.append(f'<div class="kicker a" style="position:absolute;left:{L}px;top:{round(h * 0.30)}px;font-size:{round(34 * u)}px;{_a("up", 0.1)}">{_e(s["kicker"])}</div>')
        body.append(f'<div class="rule a" style="left:{L}px;top:{round(h * 0.30) + round(60 * u)}px;width:{round(160 * u)}px;height:{round(8 * u)}px;{_a("grow", 0.2, 0.6)}"></div>')
        body.append(f'<div class="fit" data-max="{round(150 * u)}" data-min="{round(70 * u)}" data-lines="3" style="position:absolute;left:{L}px;top:{round(h * 0.30) + round(90 * u)}px;'
                    f'width:{w - 2 * L}px;height:{round(h * 0.36)}px;justify-content:flex-start"><span class="t head a" style="text-wrap:balance;{_a("up", 0.35, 0.8)}">{_e(s["title"])}</span></div>')
        if s.get("line"):
            body.append(f'<div class="line a" style="position:absolute;left:{L}px;top:{round(h * 0.70)}px;width:{w - 2 * L}px;font-size:{round(44 * u)}px;{_a("up", 0.9)}">{_e(s["line"])}</div>')
        body.append(logo)
    elif kind == "lower_third":
        y = h - round(300 * u)
        body.append(f'<div class="box a" style="left:{L}px;top:{y}px;padding:{round(22 * u)}px {round(36 * u)}px;background:rgba(8,30,37,.86);border-left:{round(10 * u)}px solid var(--line);'
                    f'{_a("slide", 0.1, 0.6)}"><div class="head" style="font-size:{round(64 * u)}px">{_e(s["name"])}</div>'
                    f'<div class="line" style="font-size:{round(34 * u)}px;margin-top:{round(6 * u)}px">{_e(s["role"])}</div></div>')
    elif kind == "jargon":
        y = round(h * 0.12)
        body.append(f'<div class="box a" style="right:{L}px;top:{y}px;max-width:{round(w * 0.42)}px;padding:{round(26 * u)}px {round(34 * u)}px;background:rgba(8,30,37,.9);'
                    f'border:{round(3 * u)}px solid var(--line);{_a("up", 0.1, 0.5)}"><div class="head" style="font-size:{round(58 * u)}px;color:var(--line)">{_e(s["term"])}</div>'
                    f'<div class="line" style="font-size:{round(38 * u)}px;margin-top:{round(8 * u)}px;color:#fff">{_e(s["meaning"])}</div></div>')
    elif kind == "diagram":
        steps = [str(x) for x in s["steps"]]
        body.append(f'<div class="head a" style="position:absolute;left:{L}px;top:{round(h * 0.12)}px;font-size:{round(80 * u)}px;{_a("up", 0.1)}">{_e(s["title"])}</div>')
        n = len(steps)
        gap = round(64 * u)
        if upright:
            bw, bh = w - 2 * L, round((h * 0.62 - gap * (n - 1)) / n)
        else:
            bw, bh = round((w - 2 * L - gap * (n - 1)) / n), round(h * 0.34)
        each = max(0.5, (secs - 1.6) / n)
        for i, st in enumerate(steps):
            x, y = (L, round(h * 0.30) + i * (bh + gap)) if upright else (L + i * (bw + gap), round(h * 0.40))
            at = 0.6 + i * each
            body.append(f'<div class="box a fit" data-max="{round(54 * u)}" data-min="{round(28 * u)}" data-lines="5" style="left:{x}px;top:{y}px;width:{bw}px;height:{bh}px;'
                        f'background:rgba(255,255,255,.07);border:{round(3 * u)}px solid var(--line);padding:{round(22 * u)}px;justify-content:center;{_a("up", at, 0.5)}">'
                        f'<span class="t line" style="color:#fff;font-weight:600">{_e(st)}</span></div>')
            if i:
                ax, ay = (x + bw // 2 - round(18 * u), y - gap) if upright else (x - gap + round(8 * u), y + bh // 2 - round(34 * u))
                arrow = "&#x2193;" if upright else "&#x2192;"
                body.append(f'<div class="a" style="position:absolute;left:{ax}px;top:{ay}px;font-size:{round(56 * u)}px;line-height:1;color:var(--line);{_a("fade", at - 0.1, 0.4)}">{arrow}</div>')
        body.append(logo)
    elif kind == "closing":
        body.append(f'<div class="fit" data-max="{round(110 * u)}" data-min="{round(56 * u)}" data-lines="3" style="position:absolute;left:{L}px;top:{round(h * 0.16)}px;'
                    f'width:{w - 2 * L}px;height:{round(h * 0.30)}px;justify-content:flex-start"><span class="t head a" style="text-wrap:balance;{_a("up", 0.1)}">{_e(s["title"])}</span></div>')
        links = s.get("links") if s.get("links") is not None else (b.get("links") or [])
        for i, (where, handle) in enumerate(links[:6]):
            body.append(f'<div class="line a" style="position:absolute;left:{L}px;top:{round(h * 0.50) + i * round(54 * u)}px;font-size:{round(38 * u)}px;{_a("fade", 0.4 + i * 0.12, 0.4)}">'
                        f'<span style="color:var(--line);font-weight:700">{_e(where)}</span>&nbsp;&nbsp;{_e(handle)}</div>')
        body.append(logo)
    else:  # source slide
        sk = s["kind"]
        img_html = ""
        if s.get("image"):
            f, _ = D.picture(cfg, d, s["image"])
            pw = round(w * (0.40 if not upright else 0.84))
            ph = round(h * (0.62 if not upright else 0.34))
            px, py = (w - L - pw, round(h * 0.16)) if not upright else (L, round(h * 0.10))
            img_html = (f'<div class="a" style="position:absolute;left:{px}px;top:{py}px;width:{pw}px;height:{ph}px;overflow:hidden;border-radius:{round(14 * u)}px;{_a("fade", 0.2, 0.8)}">'
                        f'<div class="pic a" style="inset:0;background-image:url(\'{D._url(f)}\');background-position:{_e(s.get("focus") or "center")};{_a("kb", 0, secs)}"></div></div>')
        tw = (w - 2 * L - round(w * 0.43)) if (img_html and not upright) else (w - 2 * L)
        top = round(h * 0.16) if not upright else round(h * 0.48)
        if sk == "quote":
            main = (f'<div class="fit" data-max="{round(72 * u)}" data-min="{round(34 * u)}" data-lines="7" style="position:absolute;left:{L}px;top:{top}px;width:{tw}px;height:{round(h * 0.48)}px;'
                    f'justify-content:flex-start"><span class="t head a" style="text-transform:none;{_a("up", 0.5, 0.8)}">&ldquo;<span class="mark">{_e(s["quote"])}</span>&rdquo;</span></div>'
                    f'<div class="line a" style="position:absolute;left:{L}px;top:{top + round(h * 0.52)}px;width:{tw}px;font-size:{round(36 * u)}px;{_a("fade", 1.2)}">{_e(s["by"])}</div>')
        elif sk == "person":
            facts = "".join(f'<div class="line a" style="font-size:{round(36 * u)}px;margin-top:{round(14 * u)}px;{_a("up", 1.0 + i * 0.4)}">{_e(x)}</div>' for i, x in enumerate((s.get("facts") or [])[:3]))
            main = (f'<div style="position:absolute;left:{L}px;top:{top}px;width:{tw}px"><div class="head a" style="font-size:{round(96 * u)}px;{_a("up", 0.4)}">{_e(s["name"])}</div>'
                    f'<div class="kicker a" style="font-size:{round(32 * u)}px;margin-top:{round(10 * u)}px;{_a("fade", 0.7)}">{_e(s["role"])}</div>{facts}</div>')
        elif sk == "figure":
            v = float(s["value"])
            digits = 0 if v == int(v) else 1
            main = (f'<div style="position:absolute;left:{L}px;top:{top}px;width:{tw}px"><span class="head" style="font-size:{round(220 * u)}px;color:var(--line)" data-count="{v}" '
                    f'data-start="0.4" data-dur="1.6" data-digits="{digits}">0</span><span class="head" style="font-size:{round(90 * u)}px"> {_e(s.get("unit"))}</span>'
                    f'<div class="line a" style="font-size:{round(44 * u)}px;margin-top:{round(20 * u)}px;{_a("up", 1.6)}">{_e(s["text"])}</div></div>')
        elif sk == "chart":
            bars = s["bars"][:6]
            top_v = max(float(x["value"]) for x in bars) or 1
            mark = int(s.get("mark") or 0)
            rows = "".join(
                f'<div style="display:flex;align-items:center;margin-top:{round(18 * u)}px"><div class="line" style="width:{round(tw * 0.28)}px;font-size:{round(32 * u)}px">{_e(x["label"])}</div>'
                f'<div class="a rule" style="position:relative;height:{round(46 * u)}px;width:{max(4, round(tw * 0.6 * float(x["value"]) / top_v))}px;'
                f'background:{"var(--line)" if i + 1 == mark else "rgba(255,255,255,.35)"};{_a("grow", 0.6 + i * 0.15, 0.7)}"></div>'
                f'<div class="line" style="margin-left:{round(14 * u)}px;font-size:{round(30 * u)}px">{_e(x.get("show") or x["value"])}</div></div>' for i, x in enumerate(bars))
            main = (f'<div style="position:absolute;left:{L}px;top:{top}px;width:{tw}px"><div class="head a" style="font-size:{round(68 * u)}px;{_a("up", 0.2)}">{_e(s["title"])}</div>{rows}</div>')
        else:  # event
            main = (f'<div style="position:absolute;left:{L}px;top:{top}px;width:{tw}px"><div class="kicker a" style="font-size:{round(36 * u)}px;{_a("fade", 0.2)}">{_e(s["date"])}'
                    f'{(" &middot; " + _e(s["place"])) if s.get("place") else ""}</div><div class="head a" style="font-size:{round(92 * u)}px;margin-top:{round(12 * u)}px;text-wrap:balance;{_a("up", 0.5)}">'
                    f'{_e(s["title"])}</div><div class="line a" style="font-size:{round(40 * u)}px;margin-top:{round(18 * u)}px;{_a("up", 1.0)}">{_e(s.get("text"))}</div></div>')
        src = (f'<div class="a" style="position:absolute;left:{L}px;bottom:{round(60 * u)}px;width:{w - 2 * L}px;font-size:{round(26 * u)}px;color:var(--muted);font-family:var(--body);'
               f'{_a("fade", 0.6)}">Source: {_e(s["source"])}, read {_e(s["read"])}</div>')
        body += [img_html, main, src]
    css = D.css(cfg, w, h, 0.0) + ANIM
    if transparent:
        css += "html, body { background: transparent !important; } .grain { display: none; }"
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><style>{css}</style></head><body>'
            f'{"" if transparent else "<div class=grain></div>"}{"".join(body)}</body></html>'), secs


FIT_ONLY = D.FIT


def make(cfg: Dict[str, Any], d: pathlib.Path, kind: str, spec: Dict[str, Any], name: str = "") -> Dict[str, Any]:
    """Render one motion piece into motion/<name>.mp4 (or .mov with a preview .mp4 for overlays) and check that it plays."""
    check_spec(kind, spec)
    upright = spec.get("shape") == "upright"
    w, h = (1080, 1920) if upright else (1920, 1080)
    fps = int(conf(cfg).get("fps", 30))
    name = slug(name or f"{kind}-{spec.get('title') or spec.get('term') or spec.get('name') or spec.get('quote') or spec.get('text') or ''}", 8)
    html_file = d / "motion" / f"{name}.html"
    doc, secs = scene(cfg, d, kind, spec, w, h)
    html_file.write_text(doc, encoding="utf-8")
    overlay = kind in OVERLAY
    out = d / "motion" / (f"{name}.mov" if overlay else f"{name}.mp4")
    frames = int(round(secs * fps))
    if overlay:
        enc = ["ffmpeg", "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "png", "-i", "-", "-c:v", "qtrle", "-pix_fmt", "argb", str(out)]
    else:
        enc = ["ffmpeg", "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "-", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
               "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
               "-shortest", "-movflags", "+faststart", str(out)]
    problems: List[str] = []
    with browser(cfg) as b:
        pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
        pg.goto(html_file.resolve().as_uri())
        fit = pg.evaluate(FIT_ONLY, {"safe": [0, 0, w, h], "keepout": []})
        problems += [p for p in fit["problems"] if "does not fit" in p]
        proc = subprocess.Popen(light(enc, cfg), stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for i in range(frames):
                pg.evaluate(SEEK, i / fps)
                shot = pg.screenshot(type="png", omit_background=True) if overlay else pg.screenshot(type="jpeg", quality=93)
                proc.stdin.write(shot)
            proc.stdin.close()
            err = proc.stderr.read().decode("utf-8", "replace")
            if proc.wait(timeout=600):
                raise VideoKitError(f"the encoder stopped: {err.strip()[-400:]}")
            # the last frame, to look at
            pg.evaluate(SEEK, secs * 0.8)
            pg.screenshot(path=str(d / "motion" / f"{name}-look.png"), omit_background=False)
        finally:
            if proc.poll() is None:
                proc.kill()
    preview = None
    if overlay:
        preview = d / "motion" / f"{name}-preview.mp4"
        bg = D.brand(cfg)["ground"][1].lstrip("#")
        from videokit.jobs import run
        run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x{bg}:s={w}x{h}:r={fps}:d={secs:.2f}", "-i", str(out), "-f", "lavfi", "-i",
             "anullsrc=r=48000:cl=stereo", "-filter_complex", "[0:v][1:v]overlay=0:0:shortest=1,format=yuv420p[v]", "-map", "[v]", "-map", "2:a", "-c:v", "libx264",
             "-crf", "20", "-c:a", "aac", "-shortest", "-movflags", "+faststart", str(preview)], "the overlay preview", cfg)
        problems += playable(out, alpha_ok=True) + [f"preview: {x}" for x in playable(preview)]
    else:
        problems += playable(out)
    got = duration(out)
    if abs(got - secs) > 0.25:
        problems.append(f"the film is {got:.2f} s long, planned {secs:.2f} s")
    if kind == "source":
        add_credit(d, {"kind": "source", "file": f"motion/{out.name}", "title": spec.get("title") or spec.get("quote") or spec.get("name"),
                       "author": spec["source"], "licence": "quoted source", "page_url": spec["url"], "source": spec["source"],
                       "note": f"read {spec['read']}", "used_for": "source slide"})
    rep = {"file": f"motion/{out.name}", "preview": f"motion/{preview.name}" if preview else None, "look_frame": f"motion/{name}-look.png", "kind": kind,
           "seconds": round(got, 2), "size": [w, h], "overlay": overlay, "problems": problems, "spec": spec, "look": "to do"}
    write_json(d / "motion" / f"{name}.json", rep)
    st = read_json(d / "job.json", {}) or {}
    made = {**((st.get("steps") or {}).get("motion") or {}).get("made", {}), name: {"problems": problems, "file": rep["file"]}}
    note_step(d, "motion", made=made, ok=not any(v["problems"] for v in made.values()))
    return rep
