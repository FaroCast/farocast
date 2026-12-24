"""GIFs (Studio > Images > Make a GIF): from a few images or a short video clip, made on this computer.

Images are put together with Pillow. A clip goes through ffmpeg in two passes (a palette made from the clip, then the
GIF drawn with it), which keeps colours clean at a small size. Each platform has a size and width limit (images.gif);
a GIF over it is made again with fewer colours, then a smaller width, until it fits or reaches the smallest width. The
result is saved like any other image: into the project's images folder chosen by the user, numbered, with a
provenance file. Nothing is uploaded anywhere.
"""
from __future__ import annotations

import io
import pathlib
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}


def _I():
    from studio_api import images as I
    return I


def _gc(c: Dict[str, Any]) -> Dict[str, Any]:
    return (c.get("images") or {}).get("gif") or {}


class Source(BaseModel):
    where: str = "workspace"   # workspace (a path in the content folder) or unfiled (a name in the unfiled collection)
    path: str


class Clip(BaseModel):
    path: str                  # a video in the content folder
    start: float = Field(0, ge=0)
    seconds: float = Field(4, gt=0)


class GifReq(BaseModel):
    images: List[Source] = []
    clip: Optional[Clip] = None
    fps: Optional[float] = None
    width: Optional[int] = None
    platform: str = "any"
    loop: bool = True
    dest: Dict[str, Any]
    hint: str = "animation"


def _source_file(c: Dict[str, Any], s: Source) -> pathlib.Path:
    Im = _I()
    if s.where == "unfiled":
        d = Im.unfiled_dir(c).resolve()
        f = (d / s.path).resolve()
        if d not in f.parents:
            raise HTTPException(400, "that image is not in the unfiled collection")
    elif s.where == "workspace":
        f = Im._files()._safe(s.path, c)
    else:
        raise HTTPException(400, "an image comes from the workspace or the unfiled collection")
    if not f.is_file() or f.suffix.lower() not in Im.IMAGE_EXT:
        raise HTTPException(400, f"{s.path} is not an image")
    return f


def limits(c: Dict[str, Any], platform: str) -> Dict[str, int]:
    gc = _gc(c)
    p = (gc.get("platforms") or {}).get(platform) or (gc.get("platforms") or {}).get("any") or {}
    return {"max_bytes": int(p.get("max_bytes", 8_000_000)), "max_width": int(p.get("max_width", 800))}


def from_images(files: List[pathlib.Path], fps: float, width: int, colours: int, loop: bool) -> bytes:
    """Frames from images, all fitted into the first image's shape at the given width, on a white ground."""
    from PIL import Image
    frames = []
    size = None
    for f in files:
        with Image.open(f) as im:
            n = getattr(im, "n_frames", 1)
            for i in range(n):  # an animated input contributes all its frames
                im.seek(i)
                fr = im.convert("RGBA")
                if size is None:
                    w = min(width, fr.width)
                    size = (w, max(1, round(fr.height * w / fr.width)))
                fr.thumbnail(size)
                canvas = Image.new("RGBA", size, (255, 255, 255, 255))
                canvas.alpha_composite(fr, ((size[0] - fr.width) // 2, (size[1] - fr.height) // 2))
                frames.append(canvas.convert("RGB").quantize(colors=colours, method=Image.Quantize.MEDIANCUT))
    if not frames:
        raise HTTPException(400, "no frames to put together")
    out = io.BytesIO()
    frames[0].save(out, "GIF", save_all=True, append_images=frames[1:], duration=max(20, round(1000 / fps)),
                   loop=0 if loop else 1, optimize=True, disposal=2)
    return out.getvalue()


def from_clip(c: Dict[str, Any], video: pathlib.Path, start: float, seconds: float, fps: float, width: int,
              colours: int, loop: bool) -> bytes:
    gc = _gc(c)
    exe = shutil.which(str(gc.get("ffmpeg", "ffmpeg")))
    if not exe:
        raise HTTPException(400, "Making a GIF from a clip needs ffmpeg, which is not installed. Install it (on Ubuntu: "
                                 "sudo apt install ffmpeg; on macOS: brew install ffmpeg), or make the GIF from images.")
    timeout = int(gc.get("timeout_seconds", 120))
    scale = f"fps={fps:g},scale={width}:-2:flags=lanczos"
    cut = ["-ss", f"{start:g}", "-t", f"{seconds:g}", "-i", str(video)]
    with tempfile.TemporaryDirectory(prefix="cf-gif-") as tmp:
        pal, out = pathlib.Path(tmp) / "palette.png", pathlib.Path(tmp) / "out.gif"
        steps = [[exe, "-v", "error", "-y", *cut, "-vf", f"{scale},palettegen=max_colors={colours}:stats_mode=diff", str(pal)],
                 [exe, "-v", "error", "-y", *cut, "-i", str(pal), "-lavfi",
                  f"{scale}[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle",
                  "-loop", "0" if loop else "-1", str(out)]]
        for cmd in steps:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                raise HTTPException(400, f"ffmpeg took longer than {timeout} s; try a shorter clip")
            if r.returncode != 0:
                raise HTTPException(400, f"ffmpeg could not read that clip: {(r.stderr or '').strip()[-300:]}")
        return out.read_bytes()


@router.get("/api/images/gif/limits")
def gif_limits():
    c = _I()._app().cfg()
    gc = _gc(c)
    return {"platforms": {p: limits(c, p) for p in (gc.get("platforms") or {})}, "ffmpeg": bool(shutil.which(str(gc.get("ffmpeg", "ffmpeg")))),
            "default_fps": gc.get("default_fps", 10), "max_fps": gc.get("max_fps", 20), "default_width": gc.get("default_width", 640),
            "max_seconds": gc.get("max_seconds", 15), "max_frames": gc.get("max_frames", 150)}


@router.post("/api/images/gif")
def make_gif(b: GifReq):
    """Make a GIF and save it where the user chose (b.dest, the same destinations as any saved image)."""
    Im = _I()
    c = Im._app().cfg()
    gc = _gc(c)
    if bool(b.images) == bool(b.clip):
        raise HTTPException(400, "choose either images or one clip")
    fps = min(float(b.fps or gc.get("default_fps", 10)), float(gc.get("max_fps", 20)))
    lim = limits(c, b.platform)
    width = max(int(gc.get("min_width", 240)), min(int(b.width or gc.get("default_width", 640)), lim["max_width"]))
    colours = int(gc.get("colours", 128))
    if b.clip:
        if b.clip.seconds > float(gc.get("max_seconds", 15)):
            raise HTTPException(400, f"a GIF clip may be {gc.get('max_seconds', 15)} seconds at most")
        if b.clip.seconds * fps > int(gc.get("max_frames", 150)):
            raise HTTPException(400, f"{round(b.clip.seconds * fps)} frames is more than images.gif.max_frames; lower the frame rate or the length")
        video = Im._files()._safe(b.clip.path, c)
        if not video.is_file() or video.suffix.lower() not in VIDEO_EXT:
            raise HTTPException(400, f"{b.clip.path} is not a video ({', '.join(sorted(VIDEO_EXT))})")
        make = lambda w, k: from_clip(c, video, b.clip.start, b.clip.seconds, fps, w, k, b.loop)  # noqa: E731
        made_from = {"clip": b.clip.path, "start": b.clip.start, "seconds": b.clip.seconds}
    else:
        files = [_source_file(c, s) for s in b.images]
        if len(files) > int(gc.get("max_frames", 150)):
            raise HTTPException(400, "too many images for one GIF")
        make = lambda w, k: from_images(files, fps, w, k, b.loop)  # noqa: E731
        made_from = {"images": [s.path for s in b.images]}
    data = make(width, colours)
    tries = [(width, colours)]
    while len(data) > lim["max_bytes"]:
        if colours > 32:
            colours //= 2
        elif width > int(gc.get("min_width", 240)):
            width = max(int(gc.get("min_width", 240)), int(width * 0.75))
        else:
            raise HTTPException(400, f"the GIF is {len(data) / 1e6:.1f} MB even at {width} px and {colours} colours; "
                                     f"{b.platform} takes {lim['max_bytes'] / 1e6:.0f} MB. Use fewer frames or a shorter clip.")
        data = make(width, colours)
        tries.append((width, colours))
    prov = {"kind": "generated", "provider": "farocast-gif", "provider_label": "Made on this computer (GIF)",
            "made_from": made_from, "fps": fps, "width": width, "colours": colours, "platform": b.platform,
            "tries": len(tries)}
    saved = Im._save_bytes(c, Im.Dest(**b.dest), data, prov, b.hint)
    return {**saved, "bytes": len(data), "width": width, "colours": colours, "fps": fps, "fits": lim}
