"use client";

// Small, dependency-free SVG charts for Home and Insights. Colour follows the platform (fixed order below, never by
// rank), marks are thin with a 2px surface gap, every chart has a hover readout and a table view.
import { useMemo, useState } from "react";
import { platformName } from "./ui";

// Validated categorical palette (light surface), assigned to platforms in a fixed order. The ninth platform folds
// into the last slot's neighbour only if it ever has data; today TikTok has none.
const ORDER = ["substack", "medium", "linkedin_newsletter", "linkedin", "linkedin_page", "x", "bluesky", "mastodon", "instagram", "facebook", "youtube", "tiktok", "rumble", "vimeo", "peertube", "internet_archive"];
const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647", "#64748B"];
// Colours keep their own order, so a platform added to ORDER never shifts the others; anything else takes the last.
const COLOURED = ["substack", "medium", "linkedin_newsletter", "linkedin", "x", "bluesky", "mastodon", "instagram"];
export const platformColor = (p: string) => SERIES[COLOURED.includes(p) ? COLOURED.indexOf(p) : 8];
const rank = (p: string) => (ORDER.includes(p) ? ORDER.indexOf(p) : ORDER.length);  // unknown platforms last
export const byPlatformOrder = (a: string, b: string) => rank(a) - rank(b);

const fmtWeek = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
const compact = (n: number) => n >= 10000 ? `${Math.round(n / 1000)}k` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);

function niceMax(v: number) {
  if (v <= 4) return 4;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  const m = [1, 2, 2.5, 5, 10].find((x) => x * p >= v) || 10;
  return m * p;
}

function Legend({ keys }: { keys: string[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-soft">
      {keys.map((k) => (
        <li key={k} className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-[3px]" style={{ background: platformColor(k) }} />{platformName(k)}
        </li>
      ))}
    </ul>
  );
}

function TableToggle({ show, set }: { show: boolean; set: (v: boolean) => void }) {
  return <button onClick={() => set(!show)} className="text-xs text-ink-muted underline-offset-2 hover:text-ink hover:underline">{show ? "Show chart" : "Show table"}</button>;
}

export type WeekRow = { week: string; posts: Record<string, number>; impressions: number };

/** Posts per week, stacked by platform. */
export function PostsPerWeek({ weeks, height = 168 }: { weeks: WeekRow[]; height?: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const keys = useMemo(() => Array.from(new Set(weeks.flatMap((w) => Object.keys(w.posts)))).sort(byPlatformOrder), [weeks]);
  const totals = weeks.map((w) => Object.values(w.posts).reduce((a, b) => a + b, 0));
  const max = niceMax(Math.max(1, ...totals));
  const W = 600, H = height, padL = 26, padB = 22, plotH = H - padB - 6, step = (W - padL) / weeks.length, bw = Math.min(30, step * 0.62);
  const y = (v: number) => (v / max) * plotH;
  if (!keys.length) return <p className="py-8 text-center text-sm text-ink-muted">Nothing went live in these weeks.</p>;
  return (
    <div>
      <div className="mb-3 flex items-center justify-between gap-3"><Legend keys={keys} /><TableToggle show={table} set={setTable} /></div>
      {table ? (
        <div className="overflow-x-auto">
          <table className="w-full text-xs tabular-nums">
            <thead><tr className="text-left text-ink-muted"><th className="py-1 pr-3 font-medium">Week of</th>{keys.map((k) => <th key={k} className="pr-3 font-medium">{platformName(k)}</th>)}<th className="font-medium">All</th></tr></thead>
            <tbody>{weeks.map((w, i) => <tr key={w.week} className="border-t border-line"><td className="py-1 pr-3">{fmtWeek(w.week)}</td>{keys.map((k) => <td key={k} className="pr-3">{w.posts[k] || 0}</td>)}<td>{totals[i]}</td></tr>)}</tbody>
          </table>
        </div>
      ) : (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Posts per week by platform">
            {[0, 0.5, 1].map((f) => (
              <g key={f}>
                <line x1={padL} x2={W} y1={6 + plotH - f * plotH} y2={6 + plotH - f * plotH} stroke="#E4E7EC" strokeWidth={1} />
                <text x={padL - 6} y={6 + plotH - f * plotH + 3.5} textAnchor="end" fontSize="10" fill="#5B6B7F">{max * f}</text>
              </g>
            ))}
            {weeks.map((w, i) => {
              const x = padL + i * step + (step - bw) / 2;
              let base = 6 + plotH;
              const segs = keys.filter((k) => w.posts[k]).map((k) => {
                const h = y(w.posts[k]);
                base -= h;
                return { k, y: base, h };
              });
              return (
                <g key={w.week} onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)} onFocus={() => setHover(i)} onBlur={() => setHover(null)} tabIndex={0}
                  aria-label={`Week of ${fmtWeek(w.week)}: ${totals[i]} posts`}>
                  <rect x={padL + i * step} y={0} width={step} height={plotH + 6} fill={hover === i ? "#0E7470" : "transparent"} opacity={0.05} />
                  {segs.map((s, j) => (
                    <rect key={s.k} x={x} y={s.y + (j < segs.length - 1 ? 1 : 0)} width={bw} height={Math.max(0, s.h - (j < segs.length - 1 ? 2 : 0))}
                      rx={j === segs.length - 1 ? 3 : 0} fill={platformColor(s.k)} />
                  ))}
                  {(i % Math.ceil(weeks.length / 6) === 0 || i === weeks.length - 1) &&
                    <text x={padL + i * step + step / 2} y={H - 6} textAnchor="middle" fontSize="10" fill="#5B6B7F">{fmtWeek(w.week)}</text>}
                </g>
              );
            })}
          </svg>
          {hover !== null && (
            <div className="pointer-events-none absolute top-0 z-10 min-w-[9rem] rounded-lg border border-line bg-white px-3 py-2 text-xs shadow-lg"
              style={{ left: `${Math.min(70, ((padL + hover * step) / W) * 100)}%` }}>
              <p className="mb-1 text-ink-muted">Week of {fmtWeek(weeks[hover].week)}</p>
              {keys.filter((k) => weeks[hover].posts[k]).map((k) => (
                <p key={k} className="flex items-center gap-2"><span className="h-0.5 w-3" style={{ background: platformColor(k) }} /><b className="tabular-nums">{weeks[hover].posts[k]}</b><span className="text-ink-soft">{platformName(k)}</span></p>
              ))}
              {!totals[hover] && <p className="text-ink-soft">No posts</p>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** One measure over time as a line with a light fill; a crosshair snaps to the nearest week. */
export function WeeklyLine({ weeks, label, height = 150, xLabel = fmtWeek }:
  { weeks: { week: string; value: number }[]; label: string; height?: number; xLabel?: (w: string) => string }) {
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const W = 600, H = height, padL = 34, padB = 22, plotH = H - padB - 8;
  const max = niceMax(Math.max(1, ...weeks.map((w) => w.value)));
  const x = (i: number) => padL + (i * (W - padL - 8)) / Math.max(1, weeks.length - 1);
  const y = (v: number) => 8 + plotH - (v / max) * plotH;
  const d = weeks.map((w, i) => `${i ? "L" : "M"}${x(i)},${y(w.value)}`).join(" ");
  return (
    <div>
      <div className="mb-2 flex justify-end"><TableToggle show={table} set={setTable} /></div>
      {table ? (
        <table className="w-full text-xs tabular-nums">
          <thead><tr className="text-left text-ink-muted"><th className="py-1 font-medium">{xLabel === fmtWeek ? "Week of" : "Period"}</th><th className="font-medium">{label}</th></tr></thead>
          <tbody>{weeks.map((w) => <tr key={w.week} className="border-t border-line"><td className="py-1">{xLabel(w.week)}</td><td>{w.value.toLocaleString()}</td></tr>)}</tbody>
        </table>
      ) : (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={label}
            onPointerMove={(e) => {
              const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
              const px = ((e.clientX - r.left) / r.width) * W;
              setHover(Math.max(0, Math.min(weeks.length - 1, Math.round(((px - padL) / (W - padL - 8)) * (weeks.length - 1)))));
            }}
            onPointerLeave={() => setHover(null)}>
            {[0, 0.5, 1].map((f) => (
              <g key={f}>
                <line x1={padL} x2={W} y1={y(max * f)} y2={y(max * f)} stroke="#E4E7EC" />
                <text x={padL - 6} y={y(max * f) + 3.5} textAnchor="end" fontSize="10" fill="#5B6B7F">{compact(max * f)}</text>
              </g>
            ))}
            <path d={`${d} L${x(weeks.length - 1)},${8 + plotH} L${x(0)},${8 + plotH} Z`} fill="#0E7470" opacity={0.08} />
            <path d={d} fill="none" stroke="#0E7470" strokeWidth={2} strokeLinejoin="round" />
            {weeks.map((w, i) => { // the last label ends at the edge instead of being cut off, and a tick just before it gives way
              const every = Math.ceil(weeks.length / 6), last = i === weeks.length - 1;
              return (last || (i % every === 0 && weeks.length - 1 - i >= every)) &&
                <text key={w.week} x={x(i)} y={H - 6} textAnchor={last && i ? "end" : "middle"} fontSize="10" fill="#5B6B7F">{xLabel(w.week)}</text>; })}
            {hover !== null && <>
              <line x1={x(hover)} x2={x(hover)} y1={8} y2={8 + plotH} stroke="#5B6B7F" strokeWidth={1} strokeDasharray="3 3" />
              <circle cx={x(hover)} cy={y(weeks[hover].value)} r={4.5} fill="#0E7470" stroke="#fff" strokeWidth={2} />
            </>}
          </svg>
          {hover !== null && (
            <div className="pointer-events-none absolute top-0 rounded-lg border border-line bg-white px-3 py-2 text-xs shadow-lg"
              style={{ left: `${Math.min(72, (x(hover) / W) * 100)}%` }}>
              <p className="text-ink-muted">{xLabel === fmtWeek ? "Week of " : ""}{xLabel(weeks[hover].week)}</p>
              <p><b className="tabular-nums">{weeks[hover].value.toLocaleString()}</b> <span className="text-ink-soft">{label.toLowerCase()}</span></p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** Horizontal bars, one per platform, value labelled at the end (the bar is identity, the number is text). */
export function PlatformBars({ rows, unit }: { rows: { platform: string; value: number; note?: string }[]; unit: string }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="space-y-2.5">
      {rows.map((r) => (
        <li key={r.platform} className="grid grid-cols-[8.5rem_1fr] items-center gap-3 text-sm" title={`${platformName(r.platform)}: ${r.value.toLocaleString()} ${unit}`}>
          <span className="truncate text-ink-soft">{platformName(r.platform)}</span>
          {r.note ? <span className="text-xs text-ink-muted">{r.note}</span> : (
            <span className="flex items-center gap-2">
              <span className="h-2.5 rounded-r-[3px]" style={{ width: `${Math.max(2, (r.value / max) * 100)}%`, background: platformColor(r.platform) }} />
              <span className="shrink-0 text-xs tabular-nums text-ink">{r.value.toLocaleString()}</span>
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

/** A headline number with the change against the period before it. */
export function StatTile({ label, now, before, span, hint }: { label: string; now: number; before: number; span: number; hint?: string }) {
  const diff = now - before;
  const pct = before ? Math.round((diff / before) * 100) : null;
  const up = diff > 0, flat = diff === 0;
  return (
    <div className="rounded-xl border border-line bg-white px-4 py-3.5">
      <p className="text-[13px] text-ink-soft">{label}</p>
      <p className="mt-1 text-[28px] font-semibold leading-none tracking-tight tabular-nums">{now.toLocaleString()}</p>
      <p className="mt-2 text-xs text-ink-muted">
        <span className={`font-medium ${flat ? "text-ink-soft" : up ? "text-signal-live" : "text-signal-fail"}`}>
          {flat ? "Same" : `${up ? "Up" : "Down"} ${pct !== null ? `${Math.abs(pct)}%` : Math.abs(diff).toLocaleString()}`}
        </span>{" "}
        on the {span} days before ({before.toLocaleString()}){hint ? `. ${hint}` : ""}
      </p>
    </div>
  );
}
