"""The asset finder: pictures and B-roll for a job, local first, then free sources with a clear licence.

Order of the search (setting videokit.sources):
  library    the Farocast library (core/materials); items marked own, granted, free or credit whose file is
             reachable are taken, the rest are listed as suggestions with the reason
  own        your own photos, only the files listed under videokit.own_photos as showing you alone or nobody; never a
             folder at large, so family, pupils and colleagues never slip in
  openverse, wikimedia      openly licensed pictures (Wikimedia Commons also has video)
  pexels, pixabay           photos and video, only when PEXELS_API_KEY or PIXABAY_API_KEY is saved in Settings > Keys

Every found file is saved under sources/ with the record the service gave (title, author, licence, page) before anything
uses it, copied to assets/, and credited in credits.json and credits.md. Licences that forbid changes or commercial use
(ND, NC) are left out; videokit.licences_ok says what is accepted. No face is ever generated here.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import urllib.parse
from typing import Any, Callable, Dict, List, Optional

from videokit.jobs import VideoKitError, add_credit, conf, credits, note_step, sha256, write_json

PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXT = {".mp4", ".webm", ".ogv", ".mov", ".mkv"}
SOURCES = ("library", "own", "openverse", "wikimedia", "pexels", "pixabay")
STOP = {"a", "an", "and", "the", "of", "in", "on", "for", "to", "with", "how", "what", "why", "is", "it", "its", "your", "you",
        "my", "we", "our", "from", "into", "by", "at", "or", "be", "this", "that", "lesson", "video", "b", "roll", "broll"}


def words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9]+", str(text or "").lower()) if w not in STOP and len(w) > 1]


def licence_code(name: Optional[str]) -> str:
    """A short code for a licence name: cc0, pdm, by, by-sa, by-nc, by-nd, pexels, pixabay, own, or the name lowered."""
    s = str(name or "").lower().strip()
    if not s:
        return ""
    if s in ("own", "pexels", "pixabay"):
        return s
    if "pexels" in s:
        return "pexels"
    if "pixabay" in s:
        return "pixabay"
    if "cc0" in s or "zero" in s:
        return "cc0"
    if "public domain" in s or s in ("pd", "pdm", "pd-us", "pd-old") or s.startswith("pd-"):
        return "pdm"
    m = re.search(r"by(?:[- ](nc|nd|sa))?(?:[- ](nd|sa))?", s.replace("cc ", "").replace("cc-", ""))
    if m and ("cc" in s or s.startswith("by")):
        return "-".join(x for x in ("by", m.group(1), m.group(2)) if x)
    return s


def licence_ok(cfg: Dict[str, Any], name: Optional[str]) -> bool:
    ok = conf(cfg).get("licences_ok") or ["own", "cc0", "pdm", "by", "by-sa", "pexels", "pixabay"]
    return licence_code(name) in ok


def topic(item: Dict[str, Any], want: List[str]) -> float:
    """The share of the query's words that stand in the item's title, tags or description."""
    text = " ".join(str(item.get(k) or "") for k in ("title", "tags", "alt", "words")).lower()
    have = set(re.findall(r"[a-z0-9]+", text))
    return sum(1 for w in want if w in have or any(h.startswith(w) for h in have)) / max(len(want), 1)


def score(item: Dict[str, Any], want: List[str]) -> float:
    """How well a found item fits: the query's words first, then size and a wide shape."""
    w, h = int(item.get("width") or 0), int(item.get("height") or 0)
    wide = 0.15 if w and h and w >= h * 1.2 else 0          # B-roll fills a wide frame; an upright picture is cropped hard
    return topic(item, want) + (0.2 if w >= 1920 else 0.1 if w >= 1280 else 0) + wide


# ---------- talking to services ----------

def _ua(cfg: Dict[str, Any]) -> str:
    return str((cfg.get("images") or {}).get("user_agent") or "Farocast-Studio/1.0 (local asset search)")


def _get_json(cfg: Dict[str, Any], url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 25) -> Dict[str, Any]:
    from studio_api import images as I
    if not I._public_url_ok(url):
        raise VideoKitError(f"{url}: not a public web address")
    for wait in (8, 20, 0):  # a throttled answer (429) is asked again after a pause, twice at most
        status, body = I._json_call("GET", url, {"user-agent": _ua(cfg), **(headers or {})}, None, timeout)
        if status != 429 or not wait:
            break
        import time
        time.sleep(wait)
    if status >= 400:
        raise VideoKitError(I._api_error(urllib.parse.urlsplit(url).hostname or url, status, body))
    return body


def _download(cfg: Dict[str, Any], url: str, dest: pathlib.Path, max_mb: float, headers: Optional[Dict[str, str]] = None) -> pathlib.Path:
    """A file from a public address into dest, with a size cap; redirects only to public hosts (studio_api.images)."""
    from studio_api import images as I
    h = {"user-agent": _ua(cfg), "accept": "*/*", **(headers or {})}
    limit = int(max_mb * 1_000_000)
    import time
    waited = 0
    for _hop in range(6):
        if not I._public_url_ok(url):
            raise VideoKitError(f"{url}: not a public web address")
        status, hd, data = I._http("GET", url, h, None, 180, limit)
        if status == 429 and waited < 2:  # Wikimedia's file host asks for a slower pace; wait as it says, twice at most
            waited += 1
            time.sleep(min(float(hd.get("retry-after") or 3) if str(hd.get("retry-after") or "").isdigit() else 3, 10))
            continue
        if status in (301, 302, 303, 307, 308) and hd.get("location"):
            url = urllib.parse.urljoin(url, hd["location"])
            continue
        if status != 200:
            raise VideoKitError(f"{url} answered {status}")
        if len(data) > limit:
            raise VideoKitError(f"{url}: larger than {max_mb:.0f} MB (videokit.max_download_mb)")
        dest.write_bytes(data)
        return dest
    raise VideoKitError(f"{url}: too many redirects")


def key(name: str, cfg: Dict[str, Any]) -> str:
    """A key by name from Settings > Keys (secrets.env) or the API keys file; never printed or logged."""
    import cf_config
    v = os.environ.get(name)
    if v:
        return v
    for p in (cf_config.secrets_path(), pathlib.Path(str((cfg.get("api_connections") or {}).get("secrets_file") or "")).expanduser()):
        if str(p) and p.is_file():
            v = cf_config.read_env_file(p).get(name)
            if v:
                return v
    return ""


# ---------- the sources ----------

def from_library(cfg: Dict[str, Any], query: str, kinds, n: int) -> List[Dict[str, Any]]:
    here = pathlib.Path(__file__).resolve().parents[1]
    r = subprocess.run([str(here / "library.sh"), "search", "--json", "--limit", str(max(n * 3, 10)), *query.split()],
                       capture_output=True, text=True, timeout=120)
    try:
        found = json.loads(r.stdout or "[]")
    except ValueError:
        return []
    out = []
    for v in found:
        item = {"source": "library", "id": f"library-{v['key']}", "title": v.get("title"), "tags": " ".join(v.get("topics") or []),
                "words": v.get("shows") or "", "permission": v.get("permission"), "kind": v.get("kind"), "library_key": v["key"],
                "page_url": v.get("url"), "author": ", ".join(v.get("people") or []) or None, "licence": v.get("licence")}
        out.append(item)
    return out


def _library_file(cfg: Dict[str, Any], key_: str) -> Optional[pathlib.Path]:
    """The first reachable file of a library item (places marked seen)."""
    here = pathlib.Path(__file__).resolve().parents[1]
    r = subprocess.run([str(here / "library.sh"), "show", key_], capture_output=True, text=True, timeout=60)
    try:
        places = json.loads(r.stdout or "{}").get("places") or []
    except ValueError:
        return None
    from materials import store
    roots = store.roots(cfg)
    for p in places:
        m = re.match(r"^(\w+): (.+?) \((?:.*, )?seen\)$", p)
        if m and m.group(1) in roots:
            f = roots[m.group(1)] / m.group(2)
            if f.is_file():
                return f
    return None


def from_own(cfg: Dict[str, Any], query: str, kinds, n: int) -> List[Dict[str, Any]]:
    """Only files named under videokit.own_photos[].alone (you alone) or .nobody (no person in it)."""
    root = pathlib.Path(str((cfg.get("workspace") or {}).get("root") or ".")).expanduser()
    out = []
    for entry in conf(cfg).get("own_photos") or []:
        folder = pathlib.Path(str(entry.get("folder") or "")).expanduser()
        folder = folder if folder.is_absolute() else root / folder
        for group in ("alone", "nobody"):
            for name, about in (entry.get(group) or {}).items():
                f = folder / name
                if not f.is_file() or f.suffix.lower() not in PHOTO_EXT:
                    continue
                out.append({"source": "own", "id": f"own-{re.sub(r'[^a-z0-9]+', '-', f.stem.lower())}", "title": f.stem,
                            "words": f"{about} {f.stem.replace('-', ' ')}", "file_path": str(f), "licence": "own",
                            "author": str(entry.get("owner") or "own photo"), "people": group, "kind": "photo"})
    return out


def from_openverse(cfg: Dict[str, Any], query: str, kinds, n: int) -> List[Dict[str, Any]]:
    if "photo" not in kinds:
        return []
    qs = urllib.parse.urlencode({"q": query, "page_size": max(n * 4, 12), "license_type": "commercial,modification", "mature": "false",
                                "size": "large"})
    body = _get_json(cfg, f"https://api.openverse.org/v1/images/?{qs}")
    out = []
    for r in body.get("results") or []:
        lic = r.get("license")
        name = {"cc0": "CC0", "pdm": "Public Domain Mark"}.get(lic or "", f"CC {str(lic or '').upper()} {r.get('license_version') or ''}".strip())
        host = {"wikimedia": "Wikimedia Commons", "flickr": "Flickr"}.get(r.get("provider") or "", r.get("source") or r.get("provider") or "Openverse")
        out.append({"source": "openverse", "source_label": host, "id": f"openverse-{r.get('id')}", "kind": "photo", "title": r.get("title"), "tags": " ".join(t.get("name", "") for t in r.get("tags") or []),
                    "url": r.get("url"), "page_url": r.get("foreign_landing_url"), "author": r.get("creator"), "licence": name,
                    "licence_url": r.get("license_url"), "width": r.get("width"), "height": r.get("height"), "provider": r.get("provider"), "record": r})
    return out


def from_wikimedia(cfg: Dict[str, Any], query: str, kinds, n: int) -> List[Dict[str, Any]]:
    from studio_api.images import _strip_html
    out = []
    for kind, ftype in (("photo", "bitmap"), ("video", "video")):
        if kind not in kinds:
            continue
        params = {"action": "query", "format": "json", "generator": "search", "gsrsearch": f"{query} filetype:{ftype}", "gsrnamespace": 6,
                  "gsrlimit": max(n * 4, 12), "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata"}
        body = _get_json(cfg, "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params))
        if body.get("error"):  # the search answers 200 with an error when it is busy
            raise VideoKitError(f"Wikimedia Commons: {(body['error'] or {}).get('info') or body['error']}")
        for p in sorted(((body.get("query") or {}).get("pages") or {}).values(), key=lambda p: p.get("index", 0)):
            ii = (p.get("imageinfo") or [{}])[0]
            if not ii.get("url"):
                continue
            em = ii.get("extmetadata") or {}
            val = lambda k: (em.get(k) or {}).get("value")  # noqa: E731
            out.append({"source": "wikimedia", "source_label": "Wikimedia Commons", "id": f"wikimedia-{p.get('pageid')}", "kind": kind,
                        "title": _strip_html(val("ObjectName")) or re.sub(r"^File:|\.[A-Za-z0-9]+$", "", p.get("title") or ""),
                        "tags": _strip_html(val("ImageDescription")) or "", "url": ii.get("url"), "page_url": ii.get("descriptionurl"),
                        "author": _strip_html(val("Artist")), "licence": val("LicenseShortName"), "licence_url": val("LicenseUrl"),
                        "width": ii.get("width"), "height": ii.get("height"), "bytes": ii.get("size"), "mime": ii.get("mime"),
                        "seconds": ii.get("duration"), "record": {"title": p.get("title"), "imageinfo": ii}})
    return out


def from_pexels(cfg: Dict[str, Any], query: str, kinds, n: int) -> List[Dict[str, Any]]:
    k = key("PEXELS_API_KEY", cfg)
    if not k:
        return []
    out, per = [], max(n * 3, 10)
    if "photo" in kinds:
        body = _get_json(cfg, "https://api.pexels.com/v1/search?" + urllib.parse.urlencode({"query": query, "per_page": per, "orientation": "landscape"}), {"Authorization": k})
        for r in body.get("photos") or []:
            out.append({"source": "pexels", "source_label": "Pexels", "id": f"pexels-{r.get('id')}", "kind": "photo", "title": r.get("alt") or "", "url": (r.get("src") or {}).get("large2x") or (r.get("src") or {}).get("original"),
                        "page_url": r.get("url"), "author": r.get("photographer"), "author_url": r.get("photographer_url"), "licence": "Pexels License",
                        "licence_url": "https://www.pexels.com/license/", "width": r.get("width"), "height": r.get("height"), "record": r})
    if "video" in kinds:
        body = _get_json(cfg, "https://api.pexels.com/videos/search?" + urllib.parse.urlencode({"query": query, "per_page": per, "orientation": "landscape"}), {"Authorization": k})
        for r in body.get("videos") or []:
            files = sorted((f for f in r.get("video_files") or [] if f.get("file_type") == "video/mp4" and (f.get("width") or 0) <= 1920),
                           key=lambda f: f.get("width") or 0)
            if not files:
                continue
            f = files[-1]
            out.append({"source": "pexels", "source_label": "Pexels", "id": f"pexels-v{r.get('id')}", "kind": "video", "title": urllib.parse.unquote(str(r.get("url") or "").rstrip("/").split("/")[-1]).replace("-", " "),
                        "url": f.get("link"), "page_url": r.get("url"), "author": (r.get("user") or {}).get("name"), "author_url": (r.get("user") or {}).get("url"),
                        "licence": "Pexels License", "licence_url": "https://www.pexels.com/license/", "width": f.get("width"), "height": f.get("height"),
                        "seconds": r.get("duration"), "record": r})
    return out


def from_pixabay(cfg: Dict[str, Any], query: str, kinds, n: int) -> List[Dict[str, Any]]:
    k = key("PIXABAY_API_KEY", cfg)
    if not k:
        return []
    out, per = [], max(n * 3, 10)
    if "photo" in kinds:
        body = _get_json(cfg, "https://pixabay.com/api/?" + urllib.parse.urlencode({"key": k, "q": query, "image_type": "photo", "per_page": per, "safesearch": "true"}))
        for r in body.get("hits") or []:
            out.append({"source": "pixabay", "source_label": "Pixabay", "id": f"pixabay-{r.get('id')}", "kind": "photo", "title": r.get("tags") or "", "tags": r.get("tags"), "url": r.get("largeImageURL"),
                        "page_url": r.get("pageURL"), "author": r.get("user"), "licence": "Pixabay Content License", "licence_url": "https://pixabay.com/service/license-summary/",
                        "width": r.get("imageWidth"), "height": r.get("imageHeight"), "record": {x: r.get(x) for x in ("id", "pageURL", "tags", "user", "imageWidth", "imageHeight")}})
    if "video" in kinds:
        body = _get_json(cfg, "https://pixabay.com/api/videos/?" + urllib.parse.urlencode({"key": k, "q": query, "per_page": per, "safesearch": "true"}))
        for r in body.get("hits") or []:
            v = (r.get("videos") or {}).get("large") or (r.get("videos") or {}).get("medium") or {}
            if not v.get("url"):
                continue
            out.append({"source": "pixabay", "source_label": "Pixabay", "id": f"pixabay-v{r.get('id')}", "kind": "video", "title": r.get("tags") or "", "tags": r.get("tags"), "url": v.get("url"),
                        "page_url": r.get("pageURL"), "author": r.get("user"), "licence": "Pixabay Content License", "licence_url": "https://pixabay.com/service/license-summary/",
                        "width": v.get("width"), "height": v.get("height"), "seconds": r.get("duration"),
                        "record": {x: r.get(x) for x in ("id", "pageURL", "tags", "user", "duration")}})
    return out


FINDERS: Dict[str, Callable[..., List[Dict[str, Any]]]] = {"library": from_library, "own": from_own, "openverse": from_openverse,
                                                           "wikimedia": from_wikimedia, "pexels": from_pexels, "pixabay": from_pixabay}
TAKE_FROM_LIBRARY = {"own", "granted", "free", "credit"}


# ---------- taking an asset into the job ----------

def _ext(item: Dict[str, Any]) -> str:
    path = urllib.parse.urlsplit(str(item.get("url") or item.get("file_path") or "")).path
    e = pathlib.Path(path).suffix.lower()
    if e in PHOTO_EXT | VIDEO_EXT:
        return e
    return ".mp4" if item.get("kind") == "video" else ".jpg"


def take(cfg: Dict[str, Any], d: pathlib.Path, item: Dict[str, Any], used_for: str = "") -> Dict[str, Any]:
    """Save the source copy and its record, check it, copy it into assets/ and credit it. Returns the credit entry."""
    max_mb = float(conf(cfg).get("max_download_mb", 60))
    name = re.sub(r"[^a-z0-9-]+", "-", str(item["id"]).lower())[:80]
    src = d / "sources" / f"{name}{_ext(item)}"
    record = {k: v for k, v in item.items() if k != "record"} | {"service_record": item.get("record")}
    write_json(d / "sources" / f"{name}.json", record)                      # the record first: what the service said
    if not src.exists():
        if item.get("file_path"):
            f = pathlib.Path(item["file_path"])
            if f.stat().st_size > max_mb * 1_000_000:
                raise VideoKitError(f"{f.name} is larger than {max_mb:.0f} MB")
            shutil.copy2(f, src)
        else:
            _download(cfg, str(item["url"]), src, max_mb)
    if item.get("kind") == "photo" or src.suffix.lower() in PHOTO_EXT:
        from PIL import Image
        try:
            with Image.open(src) as im:
                w, h = im.size
        except Exception as exc:
            src.unlink(missing_ok=True)
            raise VideoKitError(f"{item['id']}: not a picture that can be read ({type(exc).__name__})")
        kind = "photo"
    else:
        from videokit.jobs import probe
        p = probe(src)
        v = next((s for s in p.get("streams") or [] if s.get("codec_type") == "video"), None)
        if not v:
            src.unlink(missing_ok=True)
            raise VideoKitError(f"{item['id']}: no picture in the file")
        w, h, kind = v.get("width"), v.get("height"), "video"
    dest = d / "assets" / src.name
    if kind == "photo":
        # The source copy stays whole. The job works with a copy that has no camera data (no place, no device) and is at
        # most photo_max_px on its long side; a picture with transparency stays a PNG.
        from PIL import Image, ImageOps
        big = int(conf(cfg).get("photo_max_px", 2560))
        with Image.open(src) as im:
            alpha = im.mode in ("RGBA", "LA", "P") and src.suffix.lower() == ".png"
            dest = dest.with_suffix(".png" if alpha else ".jpg")
            if not dest.exists():
                im = ImageOps.exif_transpose(im).convert("RGBA" if alpha else "RGB")
                im.thumbnail((big, big))
                im.save(dest, **({} if alpha else {"quality": 92}))
                w, h = im.size
    elif not dest.exists():
        shutil.copy2(src, dest)
    label = "" if item.get("licence") == "own" else f"{item.get('source_label') or item['source'].capitalize()} / {item.get('author') or 'unknown'}, {item.get('licence')}"
    return add_credit(d, {"kind": kind, "file": f"assets/{dest.name}", "title": item.get("title"), "author": item.get("author"),
                          "licence": item.get("licence"), "licence_url": item.get("licence_url"), "source": item["source"],
                          "page_url": item.get("page_url"), "source_url": item.get("url") or item.get("file_path"),
                          "saved_copy": f"sources/{src.name}", "sha256": sha256(src), "used_for": used_for or None,
                          "label": _plain_label(label), "note": f"{w}x{h}",
                          **({"source": item.get("source_label")} if item.get("source_label") else {})})


def _plain_label(label: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", label)).strip()[:140]


def find(cfg: Dict[str, Any], d: pathlib.Path, query: str, kinds=("photo", "video"), n: int = 4, sources: Optional[List[str]] = None,
         used_for: str = "", log: Callable[[str], None] = lambda m: None) -> Dict[str, Any]:
    """Search the sources in order and take the n best assets that pass the licence and size checks."""
    want = words(query)
    if not want:
        raise VideoKitError("the search needs a few words about what to show")
    chosen = [s for s in (sources or conf(cfg).get("sources") or SOURCES) if s in FINDERS]
    min_w = int(conf(cfg).get("min_width", 1280))
    have = {e.get("source_url") for e in credits(d)} | {e.get("saved_copy") for e in credits(d)}
    taken: List[Dict[str, Any]] = []
    suggestions: List[Dict[str, Any]] = []
    left_out: Dict[str, int] = {}
    errors: Dict[str, str] = {}
    # the words as given; then shorter forms (a search service may want every word), never fewer than one content word
    variants = list(dict.fromkeys([query, " ".join(want), " ".join(want[:2]), want[0]]))
    judged: set = set()
    for q in variants:
        if len(taken) >= n:
            break
        qwant = words(q)
        for src in chosen:
            if len(taken) >= n:
                break
            if src in errors:  # a service that failed (busy, throttled) is not asked again in this search
                continue
            try:
                found = FINDERS[src](cfg, q, kinds, n)
            except Exception as exc:  # one service down must not stop the others
                errors[src] = f"{type(exc).__name__}: {str(exc)[:200]}"
                continue
            found = sorted(found, key=lambda x: -score(x, qwant))
            for it in found:
                if len(taken) >= n:
                    break
                seen_key = (src, it.get("id") or it.get("url") or it.get("file_path"))
                if seen_key in judged:  # a shorter search found it again; it was judged already
                    continue
                judged.add(seen_key)
                if topic(it, qwant) < (0.5 if src in ("own", "library") else 0.34):
                    left_out["off the topic"] = left_out.get("off the topic", 0) + 1
                    continue
                if src == "library":
                    if it.get("permission") not in TAKE_FROM_LIBRARY:
                        suggestions.append({"key": it["library_key"], "title": it["title"], "why": f"permission is {it.get('permission')}; ask before using it"})
                        continue
                    f = _library_file(cfg, it["library_key"])
                    if not f:
                        suggestions.append({"key": it["library_key"], "title": it["title"], "why": "its file is not reachable now"})
                        continue
                    it = it | {"file_path": str(f), "licence": it.get("licence") or "own", "kind": "video" if f.suffix.lower() in VIDEO_EXT else "photo"}
                    if it["kind"] not in kinds:
                        continue
                elif not licence_ok(cfg, it.get("licence")):
                    left_out["licence " + (licence_code(it.get("licence")) or "unknown")] = left_out.get("licence " + (licence_code(it.get("licence")) or "unknown"), 0) + 1
                    continue
                if it.get("kind") not in kinds:
                    continue
                if src not in ("own", "library") and int(it.get("width") or 0) and int(it.get("width") or 0) < min_w:
                    left_out["too small"] = left_out.get("too small", 0) + 1
                    continue
                if it.get("url") in have or it.get("file_path") in have:
                    continue
                if "upload.wikimedia.org" in str(it.get("url") or "") and taken:
                    import time
                    time.sleep(1.0)  # a polite pace for Wikimedia's file host
                try:
                    e = take(cfg, d, it, used_for)
                    taken.append(e)
                    have |= {it.get("url"), it.get("file_path")}
                    log(f"took {e['file']} from {src} ({e['licence']})")
                except VideoKitError as exc:
                    left_out["could not be taken"] = left_out.get("could not be taken", 0) + 1
                    errors.setdefault(f"{src} file", str(exc)[:200])
    note_step(d, "assets", query=query, taken=[e["file"] for e in taken], errors=errors, left_out=left_out, ok=bool(taken))
    return {"taken": taken, "suggestions": suggestions[:6], "left_out": left_out, "errors": errors, "sources": chosen}
