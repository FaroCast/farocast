"""Render a carousel (Instagram or LinkedIn document) from a small YAML deck into 1080x1350 PNG slides.

Usage: python core/carousel/render.py deck.yaml out_dir
Deck: {title, handle, footer, accent, slides: [{kicker?, text, image?}], last: {text, link}}
Uses wkhtmltoimage (no browser session needed). Text only, no emoji; one point per slide.
"""
from __future__ import annotations

import html
import pathlib
import subprocess
import sys

import yaml
from PIL import Image

W, H = 1080, 1350
CSS = """
body{margin:0;width:%(w)dpx;height:%(h)dpx;background:%(bg)s;font-family:'DejaVu Sans',sans-serif;color:%(fg)s}
.s{box-sizing:border-box;width:%(w)dpx;height:%(h)dpx;padding:110px 96px;position:relative}
.k{font-size:30px;letter-spacing:4px;text-transform:uppercase;color:%(accent)s;margin-bottom:48px}
.t{font-size:%(size)dpx;line-height:1.28;font-weight:bold}
.img{width:100%%;max-height:620px;object-fit:cover;margin-bottom:56px;border-radius:12px}
.f{position:absolute;left:96px;right:96px;bottom:72px;font-size:28px;color:%(muted)s;border-top:2px solid %(accent)s;padding-top:24px}
.n{float:right}
"""


def _page(slide: dict, idx: int, total: int, deck: dict) -> str:
    text = html.escape(slide["text"]).replace("\n", "<br>")
    size = 64 if len(slide["text"]) < 120 else 52 if len(slide["text"]) < 220 else 44
    css = CSS % dict(w=W, h=H, bg=deck.get("bg", "#0f1720"), fg=deck.get("fg", "#f2f4f5"),
                     accent=deck.get("accent", "#4fd1c5"), muted=deck.get("muted", "#9aa7b0"), size=size)
    img = f'<img class="img" src="{html.escape(str(slide["image"]))}">' if slide.get("image") else ""
    kicker = f'<div class="k">{html.escape(slide["kicker"])}</div>' if slide.get("kicker") else ""
    return (f"<html><head><meta charset='utf-8'><style>{css}</style></head><body><div class='s'>{img}{kicker}"
            f"<div class='t'>{text}</div><div class='f'>{html.escape(deck.get('handle', ''))}"
            f"<span class='n'>{idx}/{total}</span></div></div></body></html>")


def render(deck_path: pathlib.Path, out_dir: pathlib.Path) -> list:
    deck = yaml.safe_load(deck_path.read_text(encoding="utf-8"))
    slides = list(deck["slides"])
    if deck.get("last"):
        slides.append({"kicker": deck["last"].get("kicker", "Read the full piece"),
                       "text": deck["last"]["text"] + "\n\n" + deck["last"].get("link", "")})
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, s in enumerate(slides, 1):
        src = out_dir / f"_slide-{i:02d}.html"
        png = out_dir / f"{deck.get('slug', 'carousel')}-{i:02d}.png"
        src.write_text(_page(s, i, len(slides), deck), encoding="utf-8")
        subprocess.run(["wkhtmltoimage", "--quiet", "--enable-local-file-access", "--width", str(W), "--height", str(H),
                        str(src), str(png)], check=True)
        with Image.open(png) as im:  # guard against renderer size drift
            if im.size != (W, H):
                im.convert("RGB").resize((W, H)).save(png)
        src.unlink()
        paths.append(png)
    return paths


if __name__ == "__main__":
    for p in render(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])):
        print(p)
