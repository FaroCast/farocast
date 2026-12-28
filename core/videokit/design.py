"""Local Canva: covers, thumbnails and post images from HTML templates, rendered to PNG in headless Chromium.

Every design is written as an HTML file in the job's designs/ folder (so it can be opened and changed by hand) and
rendered to a PNG of the exact size. Before a design counts as made, three checks run on the real render:
  text fit     every text shrinks until it fits its box, and a title never needs more lines than its box allows
  safe areas   no text in the parts a platform covers (YouTube's time badge; the top and bottom of a Short; the 3:4 grid crop)
  contrast     each text against the pixels really behind it (rendered once more without the text), at least 4.5:1, or 3:1
               for large text; when a picture spoils it, the plain ground reaches further over it, then a dark veil covers it
Then a person (or an agent that can see) looks at the PNG: the report says "look": "to do" until then.

Look: videokit.brand in the settings (colours, lettering, logo). Pictures come from the job's credits (an id like P01 or
a file under assets/), from the brand folder, or from your own photos listed in videokit.own_photos; any other file is
refused, so nothing unaccounted for lands on a cover.
"""
from __future__ import annotations

import html
import pathlib
import string
from typing import Any, Dict, List, Optional, Tuple

from videokit.jobs import VideoKitError, browser, conf, credits, note_step, read_json, slug, write_json

HERE = pathlib.Path(__file__).parent / "templates"

# name: (width, height, safe box (left, top, right, bottom), parts no text may touch, shape)
FORMATS: Dict[str, Dict[str, Any]] = {
    "thumbnail": {"size": (1280, 720), "safe": (48, 40, 1232, 680), "keepout": [(1280 - 250, 720 - 110, 1280, 720)], "shape": "wide",
                  "label_at": "top", "about": "YouTube thumbnail; the time badge covers the bottom right"},
    "short_cover": {"size": (1080, 1920), "safe": (60, 250, 1020, 1660), "keepout": [], "shape": "tall",
                    "about": "Short, Reel or TikTok cover; text stays inside the 3:4 crop of the profile grid and clear of the buttons"},
    "post_wide": {"size": (1200, 675), "safe": (48, 40, 1152, 635), "keepout": [], "shape": "wide", "about": "LinkedIn or X image"},
    "post_tall": {"size": (1080, 1350), "safe": (64, 64, 1016, 1286), "keepout": [], "shape": "tall", "about": "LinkedIn or Instagram portrait image"},
    "article": {"size": (1456, 816), "safe": (56, 48, 1400, 768), "keepout": [], "shape": "wide", "about": "Substack or Medium cover"},
    "quote": {"size": (1080, 1350), "safe": (72, 72, 1008, 1278), "keepout": [], "shape": "quote", "about": "quote card, Urdu with its English"},
}
COVER_SET = ("thumbnail", "short_cover", "post_wide", "post_tall", "article")

NEUTRAL = {"ground": ["#13243A", "#17304A", "#0E1C2E"], "line": "#9ED9D3", "accent": "#0E7470", "text": "#FFFFFF", "muted": "#D8DEE5",
           "ink": "#081E25", "head_font": "", "head_family": "Public Sans", "body_family": "Public Sans", "urdu_family": "Noto Nastaliq Urdu",
           "logo": "", "portrait": "", "dir": ""}


def brand(cfg: Dict[str, Any]) -> Dict[str, Any]:
    b = {**NEUTRAL, **(conf(cfg).get("brand") or {})}
    base = pathlib.Path(str(b.get("dir") or "")).expanduser()
    for k in ("head_font", "logo", "portrait", "links_file"):
        v = str(b.get(k) or "")
        if v:
            p = pathlib.Path(v).expanduser()
            b[k] = str(p if p.is_absolute() else base / p)
    g = list(b.get("ground") or NEUTRAL["ground"]) + NEUTRAL["ground"]
    b["ground"] = g[:3]
    return b


def _url(p: pathlib.Path) -> str:
    return p.resolve().as_uri()


def picture(cfg: Dict[str, Any], d: pathlib.Path, ref: str) -> Tuple[Optional[pathlib.Path], Optional[Dict[str, Any]]]:
    """(file, its credit) for a picture reference; refuses a file that is not accounted for."""
    ref = str(ref or "").strip()
    if not ref:
        return None, None
    b = brand(cfg)
    if ref in ("portrait", "logo") and b.get(ref):
        return pathlib.Path(b[ref]), {"licence": "own", "source": "brand"}
    for e in credits(d):
        if ref in (e.get("id"), e.get("file"), pathlib.Path(str(e.get("file") or "")).name):
            f = d / e["file"]
            if f.is_file():
                return f, e
    p = pathlib.Path(ref).expanduser()
    if p.is_absolute() and p.is_file():
        bdir = pathlib.Path(str(b.get("dir") or "/nonexistent")).expanduser().resolve()
        if bdir in p.resolve().parents:
            return p, {"licence": "own", "source": "brand"}
        from videokit.assets import from_own
        if any(pathlib.Path(x["file_path"]).resolve() == p.resolve() for x in from_own(cfg, "", ("photo",), 0)):
            return p, {"licence": "own", "source": "own photo"}
    raise VideoKitError(f"{ref}: not a picture of this job (find it with the asset finder first, so its licence is recorded)")


def css(cfg: Dict[str, Any], w: int, h: int, scrim: float) -> str:
    b = brand(cfg)
    face = ""
    if b.get("head_font") and pathlib.Path(b["head_font"]).is_file():
        face = (f'@font-face {{ font-family: "BrandHead"; src: url("{_url(pathlib.Path(b["head_font"]))}"); font-weight: 100 900; }}')
    head = '"BrandHead"' if face else f'"{b["head_family"]}"'
    return string.Template((HERE / "base.css").read_text(encoding="utf-8")).substitute(
        fontface=face, ground1=b["ground"][0], ground2=b["ground"][1], ground3=b["ground"][2], line=b["line"], accent=b["accent"],
        text=b["text"], muted=b["muted"], ink=b["ink"], scrim=f"{scrim:.2f}", head_family=head, body_family=f'"{b["body_family"]}"',
        urdu_family=f'"{b["urdu_family"]}"', w=w, h=h)


def _e(s: Any) -> str:
    return html.escape(str(s or ""))


def page(cfg: Dict[str, Any], d: pathlib.Path, template: str, f: Dict[str, Any], fix: int = 0) -> str:
    """The HTML of one design. Boxes are fixed; the text inside them is fitted in the browser (FIT below). `fix` is the
    contrast repair round: the plain ground reaches further over the picture, and from the third round on a dark veil
    covers the whole picture."""
    scrim = max(0, fix - 1) * 0.22
    spec = FORMATS[template]
    w, h = spec["size"]
    L, T, R, B = spec["safe"]
    b = brand(cfg)
    img, credit = picture(cfg, d, f.get("image") or "")
    own = bool(credit and credit.get("licence") == "own")
    focus = _e(f.get("focus") or ("72% 30%" if own else "center"))  # a person in one's own photo stays clear of the text
    parts: List[str] = ['<div class="grain"></div>']
    label = ""
    if credit and credit.get("licence") != "own" and credit.get("label"):
        label = credit["label"]
    logo_h = round(h * (0.085 if spec["shape"] == "wide" else 0.06))
    logo = f'<img class="logo" src="{_url(pathlib.Path(b["logo"]))}" style="left:{L}px;bottom:{h - B}px;height:{logo_h}px">' if b.get("logo") and pathlib.Path(b["logo"]).is_file() else ""
    kicker, title, line = f.get("kicker") or "", f.get("title") or "", f.get("line") or ""
    if spec["shape"] == "wide":
        tw = round(w * (0.46 if img else 0.86))
        if img:
            px, solid = round(w * 0.42), round(w * (0.44 + 0.06 * min(fix, 2)))
            parts.append(f'<div class="pic" style="left:{px}px;top:0;width:{w - px}px;height:{h}px;background-image:url(\'{_url(img)}\');background-position:{focus}"></div>')
            parts.append(f'<div class="scrim" style="background:linear-gradient(90deg, var(--g2) {solid}px, rgba(0,0,0,0) {solid + round(w * 0.2)}px),'
                         f'rgba(0,0,0,{scrim:.2f})"></div>')
        top = T
        if kicker:
            parts.append(f'<div class="kicker text" style="position:absolute;left:{L}px;top:{top}px;width:{tw}px;font-size:{round(h * 0.034)}px">{_e(kicker)}</div>')
        title_top, title_h = T + round(h * 0.10), round(h * (0.50 if line else 0.62))
        parts.append(f'<div class="fit" data-max="{round(h * 0.17)}" data-min="{round(h * 0.055)}" data-lines="3" style="position:absolute;left:{L}px;top:{title_top}px;'
                     f'width:{tw}px;height:{title_h}px"><span class="t head text" style="text-wrap:balance">{_e(title)}</span></div>')
        if line:
            parts.append(f'<div class="fit" data-max="{round(h * 0.048)}" data-min="{round(h * 0.03)}" data-lines="2" style="position:absolute;left:{L}px;'
                         f'top:{title_top + title_h + round(h * 0.03)}px;width:{tw}px;height:{round(h * 0.13)}px;justify-content:flex-start">'
                         f'<span class="t line text" style="text-wrap:balance">{_e(line)}</span></div>')
        parts.append(f'<div class="rule" style="left:{L}px;top:{title_top - round(h * 0.025)}px;width:{round(w * 0.08)}px;height:{max(4, round(h * 0.007))}px"></div>')
    elif spec["shape"] == "tall":
        ph = round(h * (0.50 if template == "short_cover" else 0.52))
        if img:
            parts.append(f'<div class="pic" style="left:0;top:0;width:{w}px;height:{ph + round(h * 0.06)}px;background-image:url(\'{_url(img)}\');background-position:{focus}"></div>')
            parts.append(f'<div class="scrim" style="background:linear-gradient(180deg, rgba(0,0,0,0) {round(ph * (0.55 - 0.1 * min(fix, 2)))}px, var(--g2) {ph + round(h * 0.05)}px),'
                         f'rgba(0,0,0,{scrim:.2f})"></div>')
        base_top = max(ph + round(h * 0.02), T) if img else T + round(h * 0.12)
        bottom = (B - logo_h - round(h * 0.03)) if logo else B
        if kicker:
            parts.append(f'<div class="kicker text" style="position:absolute;left:{L}px;top:{base_top}px;width:{R - L}px;font-size:{round(w * 0.032)}px">{_e(kicker)}</div>')
        tt = base_top + round(h * 0.035)
        th = round((bottom - tt) * (0.70 if line else 0.95))
        parts.append(f'<div class="fit" data-max="{round(w * 0.15)}" data-min="{round(w * 0.06)}" data-lines="4" style="position:absolute;left:{L}px;top:{tt}px;'
                     f'width:{R - L}px;height:{th}px;justify-content:flex-start"><span class="t head text" style="text-wrap:balance">{_e(title)}</span></div>')
        if line:
            parts.append(f'<div class="fit" data-max="{round(w * 0.045)}" data-min="{round(w * 0.03)}" data-lines="3" style="position:absolute;left:{L}px;'
                         f'top:{tt + th + round(h * 0.01)}px;width:{R - L}px;height:{bottom - tt - th - round(h * 0.01)}px;justify-content:flex-start">'
                         f'<span class="t line text" style="text-wrap:balance">{_e(line)}</span></div>')
    else:  # quote: Urdu (or another language) large, the English under it, then who said it
        urdu, english, who = f.get("urdu") or "", title, line
        top = T + round(h * 0.06)
        if kicker:
            parts.append(f'<div class="kicker text" style="position:absolute;left:{L}px;top:{T}px;width:{R - L}px;font-size:{round(w * 0.032)}px">{_e(kicker)}</div>')
        if urdu:
            parts.append(f'<div class="fit" data-max="{round(w * 0.075)}" data-min="{round(w * 0.035)}" data-lines="5" style="position:absolute;left:{L}px;top:{top}px;'
                         f'width:{R - L}px;height:{round(h * 0.36)}px;justify-content:center"><span class="t urdu text" lang="ur">{_e(urdu)}</span></div>')
            top += round(h * 0.38)
            parts.append(f'<div class="rule" style="left:{L}px;top:{top}px;width:{round(w * 0.1)}px;height:6px"></div>')
            top += round(h * 0.03)
        parts.append(f'<div class="fit" data-max="{round(w * 0.085)}" data-min="{round(w * 0.04)}" data-lines="6" style="position:absolute;left:{L}px;top:{top}px;'
                     f'width:{R - L}px;height:{B - top - logo_h - round(h * 0.12)}px;justify-content:flex-start"><span class="t head text" lang="en" style="text-wrap:balance">{_e(english)}</span></div>')
        if who:
            parts.append(f'<div class="line text" style="position:absolute;left:{L}px;bottom:{h - B + logo_h + round(h * 0.03)}px;width:{R - L}px;'
                         f'font-size:{round(w * 0.032)}px">{_e(who)}</div>')
    if label:
        at_top = spec.get("label_at") == "top"
        pos = f"right:{w - R}px;" + (f"top:{T}px;" if at_top else f"bottom:{h - B}px;")
        parts.append(f'<div class="text label" style="position:absolute;{pos}max-width:{round(w * 0.42)}px;font-size:{max(14, round(h * 0.02))}px;'
                     f'background:rgba(0,0,0,.62);color:#fff;padding:4px 10px;border-radius:6px;font-family:var(--body)">{_e(label)}</div>')
    parts.append(logo)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{_e(title)}</title><style>{css(cfg, w, h, scrim)}</style></head>'
            f'<body data-template="{template}">{"".join(parts)}</body></html>')


FIT = """async (spec) => {
  await document.fonts.ready;
  await Promise.all([...document.images].map(i => i.complete ? null : new Promise(r => { i.onload = i.onerror = r; })));
  const bgs = [...document.querySelectorAll('.pic')].map(e => getComputedStyle(e).backgroundImage.slice(5, -2)).filter(Boolean);
  await Promise.all(bgs.map(u => new Promise(r => { const i = new Image(); i.onload = i.onerror = r; i.src = u; })));
  const problems = [];
  for (const box of document.querySelectorAll('.fit')) {
    const t = box.querySelector('.t'); if (!t) continue;
    const max = +box.dataset.max, min = +box.dataset.min, lines = +(box.dataset.lines || 99);
    let size = max, ok = false;
    for (; size >= min; size -= 2) {
      t.style.fontSize = size + 'px';
      const lh = parseFloat(getComputedStyle(t).lineHeight) || size * 1.1;
      const n = Math.round(t.getBoundingClientRect().height / lh);
      if (t.scrollWidth <= box.clientWidth + 1 && t.getBoundingClientRect().height <= box.clientHeight + 1 && n <= lines) { ok = true; break; }
    }
    if (!ok) problems.push('the text "' + t.textContent.slice(0, 40) + '" does not fit its box even at ' + min + ' px; shorten it');
  }
  const boxes = [];
  const [L, T, R, B] = spec.safe;
  for (const el of document.querySelectorAll('.text')) {
    if (!el.textContent.trim()) continue;
    const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    const rr = {x: r.left, y: r.top, w: r.width, h: r.height};
    boxes.push({text: el.textContent.slice(0, 60), rect: rr, colour: cs.color, size: parseFloat(cs.fontSize), weight: +cs.fontWeight || 400,
                label: el.classList.contains('label')});
    if (r.left < L - 1 || r.top < T - 1 || r.right > R + 1 || r.bottom > B + 1)
      problems.push('"' + el.textContent.slice(0, 40) + '" leaves the safe area');
    for (const [a, b, c, d] of spec.keepout)
      if (r.left < c && r.right > a && r.top < d && r.bottom > b) problems.push('"' + el.textContent.slice(0, 40) + '" sits where the platform covers the picture');
  }
  return {problems, boxes};
}"""


def _lum(rgb) -> float:
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def ratio(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _rgb(css_colour: str) -> Tuple[int, int, int]:
    import re
    n = [float(x) for x in re.findall(r"[\d.]+", css_colour)[:3]]
    return (int(n[0]), int(n[1]), int(n[2])) if len(n) == 3 else (255, 255, 255)


def contrast(bg_png: pathlib.Path, boxes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """For each text: the contrast against the pixels behind it, at the 10th percentile (the worst tenth of its area)."""
    from PIL import Image
    out = []
    with Image.open(bg_png) as im:
        im = im.convert("RGB")
        for bx in boxes:
            if bx.get("label"):
                continue  # a source label has its own dark box behind it
            r = bx["rect"]
            box = (max(0, int(r["x"])), max(0, int(r["y"])), min(im.width, int(r["x"] + r["w"])), min(im.height, int(r["y"] + r["h"])))
            if box[2] - box[0] < 2 or box[3] - box[1] < 2:
                continue
            crop = im.crop(box).resize((max(1, (box[2] - box[0]) // 6), max(1, (box[3] - box[1]) // 6)))
            col = _rgb(bx["colour"])
            vals = sorted(ratio(col, px) for px in crop.getdata())
            worst = vals[len(vals) // 10]
            large = bx["size"] >= 32 or (bx["size"] >= 24 and bx["weight"] >= 700)
            out.append({"text": bx["text"], "ratio": round(worst, 2), "need": 3.0 if large else 4.5, "ok": worst >= (3.0 if large else 4.5)})
    return out


def render(cfg: Dict[str, Any], d: pathlib.Path, template: str, fields: Dict[str, Any], name: str = "", look_ok: bool = False) -> Dict[str, Any]:
    """Render one design to designs/<name>.png with its HTML and a check report. Raises VideoKitError when it cannot pass."""
    if template not in FORMATS:
        raise VideoKitError(f"no template {template}; known are {', '.join(FORMATS)}")
    if not str(fields.get("title") or "").strip():
        raise VideoKitError("a design needs a title (for a quote card: the English line)")
    if template == "quote" and fields.get("urdu") and not str(fields.get("title") or "").strip():
        raise VideoKitError("Urdu always goes with its English")
    spec = FORMATS[template]
    w, h = spec["size"]
    name = slug(name or f"{template}-{fields.get('title')}", 10)
    out_png, out_html, out_bg = d / "designs" / f"{name}.png", d / "designs" / f"{name}.html", d / "designs" / f".{name}-behind.png"
    fix, rounds, last = 0, int(conf(cfg).get("contrast_rounds", 3)), {}
    _, credit = picture(cfg, d, fields.get("image") or "")
    with browser(cfg) as b:
        pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
        for k in range(rounds + 1):
            fix = k
            out_html.write_text(page(cfg, d, template, fields, fix), encoding="utf-8")
            pg.goto(out_html.resolve().as_uri())
            got = pg.evaluate(FIT, {"safe": list(spec["safe"]), "keepout": [list(x) for x in spec["keepout"]]})
            pg.add_style_tag(content=".text{visibility:hidden !important}")
            pg.screenshot(path=str(out_bg), full_page=False)
            cons = contrast(out_bg, got["boxes"])
            last = {"problems": got["problems"], "contrast": cons}
            if all(c["ok"] for c in cons) or not fields.get("image") or k == rounds:
                break
        pg.goto(out_html.resolve().as_uri())
        pg.evaluate(FIT, {"safe": list(spec["safe"]), "keepout": [list(x) for x in spec["keepout"]]})
        pg.screenshot(path=str(out_png), full_page=False)
    out_bg.unlink(missing_ok=True)
    problems = list(last["problems"]) + [f'contrast of "{c["text"][:30]}" is {c["ratio"]}:1, needs {c["need"]}:1' for c in last["contrast"] if not c["ok"]]
    report = {"file": f"designs/{out_png.name}", "html": f"designs/{out_html.name}", "template": template, "size": [w, h], "fields": fields,
              "image_credit": (credit or {}).get("id"), "contrast_repairs": fix, "contrast": last["contrast"], "problems": problems,
              "look": "done" if look_ok else "to do", "about": spec["about"]}
    write_json(d / "designs" / f"{name}.json", report)
    st = read_json(d / "job.json", {}) or {}
    made = {**((st.get("steps") or {}).get("design") or {}).get("made", {}), name: {"problems": problems, "look": report["look"]}}
    note_step(d, "design", made=made, ok=not any(v["problems"] for v in made.values()))
    return report


def covers(cfg: Dict[str, Any], d: pathlib.Path, fields: Dict[str, Any], which=COVER_SET) -> Dict[str, Any]:
    """The usual set: YouTube thumbnail, Short cover, LinkedIn/X wide and portrait images, article cover."""
    made, failed = [], {}
    for t in which:
        try:
            made.append(render(cfg, d, t, fields, name=f"{t}"))
        except VideoKitError as exc:
            failed[t] = str(exc)
    return {"made": made, "failed": failed}


def look(d: pathlib.Path, name: str, ok: bool, note: str = "") -> Dict[str, Any]:
    """Record that someone looked at a rendered design (ok, or what is wrong with it)."""
    p = d / "designs" / f"{slug(name, 10)}.json"
    rep = read_json(p)
    if not rep:
        raise VideoKitError(f"no design {name} in {d.name}")
    rep["look"] = "done" if ok else f"redo: {note}"
    write_json(p, rep)
    st = read_json(d / "job.json", {}) or {}
    made = ((st.get("steps") or {}).get("design") or {}).get("made", {})
    if p.stem in made:
        made[p.stem]["look"] = rep["look"]
        note_step(d, "design", made=made, ok=not any(v["problems"] for v in made.values()))
    return rep
