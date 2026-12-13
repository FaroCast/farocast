"""Image check: compares a post's images with what its platform takes.

The specs live in config (`platforms.<name>.images`, see config/defaults.yaml). The check reads each local image with
Pillow (size, format) and its alt text from the post (`![alt](path)` or `<img alt=...>`). No network: an image on a
web address is counted and its alt text checked, but its size and format are not.

Findings are warnings by default, since a platform's own figures are advice as often as limits. Set
`platforms.<name>.images.check` to `error` to block approval, or `off` to skip the check for that platform.
"""

from __future__ import annotations

import pathlib
import re
from typing import Dict, Iterable, List, Optional

from .lint import Finding

_MD_IMG = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_HTML_IMG = re.compile(r"<img\b[^>]*>", re.I)
_ATTR = re.compile(r"""(\w+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.S)
_COMMENT = re.compile(r"<!--.*?-->", re.S)

# Pillow's format names, as the file extensions used in the specs.
_FORMATS = {"JPEG": "jpg", "MPO": "jpg", "PNG": "png", "GIF": "gif", "WEBP": "webp", "AVIF": "avif", "HEIF": "heif",
            "BMP": "bmp", "TIFF": "tiff"}
_SUFFIX = {"jpeg": "jpg", "jpe": "jpg", "heic": "heif", "tif": "tiff"}


def ratio(value) -> Optional[float]:
    """"4:5" -> 0.8, "1.91:1" -> 1.91, 1.5 -> 1.5; None when empty or unreadable."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = re.fullmatch(r"\s*([\d.]+)\s*[:x/]\s*([\d.]+)\s*", str(value))
    try:
        return float(m.group(1)) / float(m.group(2)) if m else float(value)
    except (ValueError, ZeroDivisionError):
        return None


def find_images(text: str, base_dirs: Iterable[pathlib.Path] = ()) -> List[Dict]:
    """Images referenced in a post, in order: {"src", "alt", "path"}; path is set when the file exists locally."""
    body = _COMMENT.sub("", _FRONTMATTER.sub("", text or ""))
    found = []
    for m in _MD_IMG.finditer(body):
        found.append((m.start(), m.group(2), m.group(1)))
    for m in _HTML_IMG.finditer(body):
        attrs = {a.group(1).lower(): a.group(2) if a.group(2) is not None else a.group(3) for a in _ATTR.finditer(m.group())}
        if attrs.get("src"):
            found.append((m.start(), attrs["src"], attrs.get("alt")))
    out = []
    bases = [pathlib.Path(b) for b in base_dirs]
    for _, src, alt in sorted(found):
        path = None
        if not re.match(r"[a-z]+:", src, re.I):
            for b in bases:
                p = (b / src).resolve()
                if p.is_file():
                    path = p
                    break
        out.append({"src": src, "alt": alt, "path": str(path) if path else None})
    return out


def _fmt(path: pathlib.Path, pil_format: Optional[str]) -> str:
    if pil_format and pil_format.upper() in _FORMATS:
        return _FORMATS[pil_format.upper()]
    s = path.suffix.lower().lstrip(".")
    return _SUFFIX.get(s, s)


def _inspect(path: str) -> Dict:
    p = pathlib.Path(path)
    info = {"bytes": p.stat().st_size, "width": None, "height": None, "format": _fmt(p, None)}
    try:
        from PIL import Image
        with Image.open(p) as im:
            info.update(width=im.width, height=im.height, format=_fmt(p, im.format))
    except Exception:  # a format Pillow cannot read (AVIF, HEIF without plug-ins): keep size and suffix
        pass
    return info


def _mb(n: int) -> str:
    return f"{n / 1_000_000:.1f} MB"


def check_images(images: List[Dict], platform: str, spec: Optional[Dict]) -> List[Finding]:
    """Findings for one post's images against one platform's spec (`platforms.<name>.images`)."""
    spec = spec or {}
    mode = str(spec.get("check", "warn")).lower()
    if not spec or mode == "off":
        return []
    sev = "error" if mode == "error" else "warn"
    out: List[Finding] = []
    need = str(spec.get("image", "optional")).lower()
    n = len(images)
    if n == 0:
        if need in ("required", "recommended"):
            word = "needs" if need == "required" else "usually carries"
            out.append(Finding("image-missing", sev, f"{platform} {word} an image and none is attached{_hint(spec)}"))
        return out
    lo, hi = spec.get("min_count"), spec.get("max_count")
    if hi and n > int(hi):
        out.append(Finding("image-count", sev, f"{n} images; {platform} takes {hi} per post"))
    if lo and n < int(lo):
        out.append(Finding("image-count", sev, f"{n} images; {platform} needs at least {lo}"))
    formats = [_SUFFIX.get(f.lower(), f.lower()) for f in spec.get("formats") or []]
    alt = spec.get("alt") or {}
    a_lo, a_hi = ratio(spec.get("aspect_min")), ratio(spec.get("aspect_max"))
    for k, im in enumerate(images, 1):
        name = pathlib.Path(im.get("src") or im.get("path") or f"image {k}").name
        text = (im.get("alt") or "").strip()
        if alt.get("wanted") and not text:
            out.append(Finding("image-alt", sev, f"{name} has no alt text"))
        if alt.get("max_chars") and len(text) > int(alt["max_chars"]):
            out.append(Finding("image-alt", sev, f"alt text of {name} is {len(text)} characters; {platform} takes {alt['max_chars']}"))
        if not im.get("path"):
            continue  # a web address or a missing file: nothing to measure
        info = _inspect(im["path"])
        if formats and info["format"] not in formats:
            out.append(Finding("image-format", sev, f"{name} is {info['format'].upper()}; {platform} takes {', '.join(f.upper() for f in formats)}"))
        if spec.get("max_bytes") and info["bytes"] > int(spec["max_bytes"]):
            out.append(Finding("image-size", sev, f"{name} is {_mb(info['bytes'])}; {platform} takes up to {_mb(int(spec['max_bytes']))}"))
        w, h = info["width"], info["height"]
        if not (w and h):
            continue
        if (spec.get("min_width") and w < int(spec["min_width"])) or (spec.get("min_height") and h < int(spec["min_height"])):
            want = f"{spec.get('min_width') or '?'} x {spec.get('min_height') or '?'}".replace(" x ?", " wide")
            out.append(Finding("image-dimensions", sev, f"{name} is {w} x {h}; {platform} wants at least {want}"))
        r = w / h
        if (a_lo and r < a_lo * 0.99) or (a_hi and r > a_hi * 1.01):
            span = spec.get("aspect_min") if spec.get("aspect_min") == spec.get("aspect_max") else \
                f"{spec.get('aspect_min') or 'any'} to {spec.get('aspect_max') or 'any'}"
            out.append(Finding("image-aspect", sev, f"{name} is {w} x {h} (ratio {r:.2f}); {platform} keeps {span} and crops the rest"))
    return out


def spec_for(settings: Optional[Dict], platform: str) -> Dict:
    """The image spec of one platform: `platforms.<name>.images`, or `image_specs.<name>` for a kind of post that is
    not a platform of its own (a LinkedIn newsletter edition, say). {} when neither is set."""
    s = settings or {}
    return ((s.get("platforms") or {}).get(platform) or {}).get("images") or (s.get("image_specs") or {}).get(platform) or {}


def image_findings(text: str, platform: str, settings: Optional[Dict], base_dirs: Iterable[pathlib.Path] = (),
                   attached: Optional[List[Dict]] = None) -> List[Finding]:
    """Image findings for a post: the images its text references plus any attached separately ({"path", "alt"})."""
    spec = spec_for(settings, platform)
    if not spec:
        return []
    ims = find_images(text, base_dirs)
    for a in attached or []:
        p = a.get("path")
        ims.append({"src": a.get("src") or p, "alt": a.get("alt"), "path": p if p and pathlib.Path(p).is_file() else None})
    return check_images(ims, platform, spec)


def _hint(spec: Dict) -> str:
    rec = spec.get("recommended") or []
    if not rec:
        return ""
    r = rec[0]
    return f" (for example {r.get('width')} x {r.get('height')}, {r.get('use')})"


def describe(platform: str, spec: Optional[Dict]) -> str:
    """One plain sentence on the image a post for this platform needs, for the derive instructions and its output."""
    spec = spec or {}
    if not spec:
        return ""
    need = str(spec.get("image", "optional")).lower()
    head = {"required": "An image is required", "recommended": "An image is recommended"}.get(need, "An image is optional")
    parts = []
    if spec.get("max_count"):
        parts.append(f"up to {spec['max_count']} per post")
    rec = spec.get("recommended") or []
    if rec:
        parts.append(" or ".join(f"{r.get('width')} x {r.get('height')} ({r.get('use')})" for r in rec[:2]))
    if spec.get("aspect_min") or spec.get("aspect_max"):
        a, b = spec.get("aspect_min"), spec.get("aspect_max")
        parts.append(f"ratio {a}" if a == b else f"ratio {a or 'any'} to {b or 'any'}")
    if spec.get("formats"):
        parts.append("/".join(f.upper() for f in spec["formats"]))
    if spec.get("max_bytes"):
        parts.append(f"under {_mb(int(spec['max_bytes']))}")
    alt = spec.get("alt") or {}
    if alt.get("wanted"):
        parts.append(f"alt text up to {alt['max_chars']:,} characters" if alt.get("max_chars") else "alt text")
    return f"{head} on {platform}" + (": " + ", ".join(parts) if parts else "") + "."
