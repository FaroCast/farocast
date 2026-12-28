"use client";

// Images > Make a GIF: pick a few images (in the order they should play) or a short clip from the content folder, set the
// frame rate, width and the platform it is for, then choose where it is saved. Made on this computer; nothing is uploaded.
import { useState } from "react";
import { Button, Notice, useApi } from "@/studio/ui";
import { abs, CollectionItem } from "./lib";

type Limits = { platforms: Record<string, { max_bytes: number; max_width: number }>; ffmpeg: boolean; default_fps: number;
  max_fps: number; default_width: number; max_seconds: number; max_frames: number };
export type GifRequest = { images?: { where: string; path: string }[]; clip?: { path: string; start: number; seconds: number };
  fps: number; width: number; platform: string; loop: boolean; hint: string };

const field = "mt-1 w-full rounded-md border border-line bg-white px-2.5 py-1.5 text-sm focus:border-sea focus:outline-none";

export default function GifTab({ onMake }: { onMake: (r: GifRequest, what: string) => void }) {
  const lim = useApi<Limits>("/api/images/gif/limits");
  const col = useApi<{ items: CollectionItem[] }>("/api/images/collection?limit=200");
  const [mode, setMode] = useState<"images" | "clip">("images");
  const [picked, setPicked] = useState<CollectionItem[]>([]);
  const [clip, setClip] = useState({ path: "", start: 0, seconds: 4 });
  const [fps, setFps] = useState<number | null>(null);
  const [width, setWidth] = useState<number | null>(null);
  const [platform, setPlatform] = useState("any");
  const [q, setQ] = useState("");
  const L = lim.data;
  const f = fps ?? L?.default_fps ?? 10;
  const w = width ?? L?.default_width ?? 640;
  const toggle = (it: CollectionItem) => setPicked((p) => (p.some((x) => x.path === it.path) ? p.filter((x) => x.path !== it.path) : [...p, it]));
  const items = (col.data?.items || []).filter((x) => !q || x.path.toLowerCase().includes(q.toLowerCase()));
  const ready = mode === "images" ? picked.length >= 2 : !!clip.path.trim() && clip.seconds > 0 && !!L?.ffmpeg;
  const go = () => {
    const base = { fps: f, width: w, platform, loop: true };
    if (mode === "images") onMake({ ...base, images: picked.map((p) => ({ where: p.where, path: p.where === "unfiled" ? p.name : p.path })),
      hint: picked[0].name.replace(/\.[^.]+$/, "") + "-gif" }, `A GIF of ${picked.length} images`);
    else onMake({ ...base, clip: { ...clip, path: clip.path.trim() }, hint: (clip.path.split("/").pop() || "clip").replace(/\.[^.]+$/, "") + "-gif" },
      `A GIF of ${clip.seconds} s from ${clip.path}`);
  };
  return (
    <div className="grid gap-8 lg:grid-cols-[minmax(300px,380px)_1fr]">
      <div className="h-fit rounded-lg border border-line bg-white p-4">
        <fieldset className="flex gap-4 text-sm">
          <legend className="sr-only">Make it from</legend>
          <label className="flex items-center gap-1.5"><input type="radio" className="accent-sea" checked={mode === "images"} onChange={() => setMode("images")} /> Images</label>
          <label className="flex items-center gap-1.5"><input type="radio" className="accent-sea" checked={mode === "clip"} onChange={() => setMode("clip")} /> A video clip</label>
        </fieldset>
        {mode === "clip" && (
          <div className="mt-3 grid grid-cols-2 gap-3">
            <label className="col-span-2 text-[13px] font-medium text-ink-soft">Video in the content folder
              <input value={clip.path} onChange={(e) => setClip({ ...clip, path: e.target.value })} placeholder="topic/youtube/videos/demo.mp4" className={field} /></label>
            <label className="text-[13px] font-medium text-ink-soft">Start (seconds)
              <input type="number" min={0} step={0.1} value={clip.start} onChange={(e) => setClip({ ...clip, start: Number(e.target.value) })} className={field} /></label>
            <label className="text-[13px] font-medium text-ink-soft">Length (at most {L?.max_seconds ?? 15} s)
              <input type="number" min={0.5} max={L?.max_seconds ?? 15} step={0.5} value={clip.seconds} onChange={(e) => setClip({ ...clip, seconds: Number(e.target.value) })} className={field} /></label>
            {L && !L.ffmpeg && <p className="col-span-2 text-[13px] text-signal-wait-ink">A clip needs ffmpeg, which is not installed on this computer. Images work without it.</p>}
          </div>
        )}
        <div className="mt-3 grid grid-cols-2 gap-3">
          <label className="text-[13px] font-medium text-ink-soft">Frames per second
            <input type="number" min={1} max={L?.max_fps ?? 20} value={f} onChange={(e) => setFps(Number(e.target.value))} className={field} /></label>
          <label className="text-[13px] font-medium text-ink-soft">Width (px)
            <input type="number" min={240} step={10} value={w} onChange={(e) => setWidth(Number(e.target.value))} className={field} /></label>
          <label className="col-span-2 text-[13px] font-medium text-ink-soft">For
            <select value={platform} onChange={(e) => setPlatform(e.target.value)} className={field}>
              {Object.entries(L?.platforms || { any: { max_bytes: 8e6, max_width: 800 } }).map(([p, x]) => (
                <option key={p} value={p}>{p === "any" ? "Any platform" : p} (up to {(x.max_bytes / 1e6).toFixed(0)} MB, {x.max_width} px wide)</option>))}
            </select></label>
        </div>
        <p className="mt-3 text-[12px] text-ink-muted">Made on this computer. A GIF over the platform&apos;s limit is made again with fewer colours, then narrower, until it fits.</p>
        {mode === "clip" && clip.seconds * f > (L?.max_frames ?? 150) && <div className="mt-2"><Notice kind="error">{Math.round(clip.seconds * f)} frames is too many; lower the frame rate or the length.</Notice></div>}
        <div className="mt-4 flex items-center justify-between gap-3">
          <span className="text-[12px] text-ink-muted">{mode === "images" ? `${picked.length} picked${picked.length < 2 ? ", pick at least two" : ""}` : ""}</span>
          <Button onClick={go} disabled={!ready}>Make the GIF</Button>
        </div>
      </div>
      {mode === "images" && (
        <section aria-label="Pick images">
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by project or file name" aria-label="Filter images"
            className="mb-3 w-72 rounded-md border border-line px-3 py-1.5 text-sm" />
          {col.error && <Notice kind="error">{col.error}</Notice>}
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(140px,1fr))] gap-3">
            {items.map((it) => {
              const n = picked.findIndex((x) => x.path === it.path);
              return (
                <li key={it.path}>
                  <button type="button" onClick={() => toggle(it)} aria-pressed={n >= 0}
                    className={`relative block w-full overflow-hidden rounded-md border-2 ${n >= 0 ? "border-sea" : "border-transparent"}`}>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={abs(it.thumb)} alt={it.name} className="aspect-[4/3] w-full bg-paper object-cover" loading="lazy" />
                    {n >= 0 && <span className="absolute left-1 top-1 rounded bg-sea px-1.5 text-xs font-medium text-white">{n + 1}</span>}
                  </button>
                  <span className="block truncate text-[11.5px] text-ink-muted" title={it.path}>{it.name}</span>
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
}
