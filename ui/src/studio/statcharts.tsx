"use client";

// Charts for Insights > Statistics, in the style of charts.tsx: platform colours in their fixed order, thin marks, a
// hover readout and a table view on every chart. Each chart sits beside the plain-language line the API wrote for it.
import { useMemo, useState } from "react";
import { platformColor } from "./charts";
import { platformName } from "./ui";

const fmt = (n: number | null | undefined) => n == null ? "" : Math.abs(n) >= 100 ? Math.round(n).toLocaleString() : Number(n.toFixed(Math.abs(n) >= 1 ? 1 : 2)).toLocaleString();
const shortDate = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function Toggle({ show, set }: { show: boolean; set: (v: boolean) => void }) {
  return <button onClick={() => set(!show)} className="text-xs text-ink-muted underline-offset-2 hover:text-ink hover:underline">{show ? "Show chart" : "Show table"}</button>;
}

export type Spread = { platform: string; metric: string; n: number; median: number | null; q1: number | null; q3: number | null;
  ci_low: number | null; ci_high: number | null; min: number | null; max: number | null };

const metricName = (m: string) => (m === "engaged" ? "reactions, comments, reposts" : m);

/** One row per platform on its own scale: the middle half as a bar, the median as a tick, its likely range as a thin line. */
export function SpreadRows({ rows }: { rows: Spread[] }) {
  const [table, setTable] = useState(false);
  return (
    <div>
      <div className="mb-2 flex justify-end"><Toggle show={table} set={setTable} /></div>
      {table ? (
        <table className="w-full text-xs tabular-nums">
          <thead><tr className="text-left text-ink-muted"><th className="py-1 font-medium">Platform</th><th className="font-medium">Measure</th><th className="font-medium">Posts</th>
            <th className="font-medium">Median</th><th className="font-medium">Middle half</th><th className="font-medium">Median likely in</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.platform} className="border-t border-line"><td className="py-1">{platformName(r.platform)}</td><td>{metricName(r.metric)}</td>
            <td>{r.n}</td><td>{fmt(r.median)}</td><td>{r.q1 != null ? `${fmt(r.q1)} to ${fmt(r.q3)}` : ""}</td><td>{r.ci_low != null ? `${fmt(r.ci_low)} to ${fmt(r.ci_high)}` : ""}</td></tr>)}</tbody>
        </table>
      ) : (
        <ul className="space-y-3">
          {rows.map((r) => {
            const max = Math.max(1, r.max || 0);
            const pc = (v: number | null) => `${((v || 0) / max) * 100}%`;
            return (
              <li key={r.platform} className="grid grid-cols-[8.5rem_1fr_11rem] items-center gap-3 text-sm"
                title={`${platformName(r.platform)}: median ${fmt(r.median)} ${metricName(r.metric)}, ${r.n} posts`}>
                <span className="truncate text-ink-soft">{platformName(r.platform)}</span>
                <span className="relative h-4">
                  <span className="absolute top-1/2 h-px w-full bg-line" />
                  {r.ci_low != null && <span className="absolute top-1/2 h-[3px] -translate-y-1/2 bg-ink-soft/60" style={{ left: pc(r.ci_low), width: `calc(${pc(r.ci_high)} - ${pc(r.ci_low)})` }} />}
                  {r.q1 != null && <span className="absolute top-0.5 h-3 rounded-[3px] opacity-35" style={{ left: pc(r.q1), width: `calc(${pc(r.q3)} - ${pc(r.q1)})`, background: platformColor(r.platform) }} />}
                  {r.median != null && <span className="absolute top-0 h-4 w-[3px] -translate-x-1/2 rounded" style={{ left: pc(r.median), background: platformColor(r.platform) }} />}
                </span>
                <span className="text-xs tabular-nums text-ink-soft">{fmt(r.median)} {metricName(r.metric)} <span className="text-ink-muted">({r.n})</span></span>
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-2 text-[11.5px] text-ink-muted">Each row has its own scale. Tick: the typical post (median). Bar: the middle half of posts. Thin line: where the median likely lies.</p>
    </div>
  );
}

export type Trend = { n: number; verdict?: string; words: string; slope_per_30d?: number | null; p?: number };

/** Each post's number against its date, with Sen's slope drawn through the middle of the points. */
export function TrendChart({ platform, metric, points, trend, height = 150 }:
  { platform: string; metric: string; points: { at: string; value: number }[]; trend: Trend; height?: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const W = 600, H = height, padL = 40, padB = 22, plotH = H - padB - 8;
  const t = useMemo(() => points.map((p) => new Date(p.at).getTime()), [points]);
  if (points.length < 2) return <p className="py-6 text-center text-sm text-ink-muted">{trend.words}</p>;
  const t0 = Math.min(...t), t1 = Math.max(...t), span = Math.max(1, t1 - t0);
  const max = Math.max(1, ...points.map((p) => p.value)) * 1.05;
  const x = (ms: number) => padL + ((ms - t0) / span) * (W - padL - 10);
  const y = (v: number) => 8 + plotH - (v / max) * plotH;
  let line: [number, number, number, number] | null = null;
  if (trend.slope_per_30d != null) {  // intercept as the median of y minus slope times x, as Sen's method has it
    const perMs = trend.slope_per_30d / (30 * 86400000);
    const rest = points.map((p, i) => p.value - perMs * (t[i] - t0)).sort((a, b) => a - b);
    const b = rest[Math.floor(rest.length / 2)];
    line = [x(t0), y(Math.max(0, b)), x(t1), y(Math.max(0, b + perMs * span))];
  }
  const colour = platformColor(platform);
  return (
    <div>
      <div className="mb-1 flex justify-end"><Toggle show={table} set={setTable} /></div>
      {table ? (
        <table className="w-full text-xs tabular-nums">
          <thead><tr className="text-left text-ink-muted"><th className="py-1 font-medium">Published</th><th className="font-medium">{metricName(metric)}</th></tr></thead>
          <tbody>{points.map((p, i) => <tr key={i} className="border-t border-line"><td className="py-1">{shortDate(p.at)}</td><td>{p.value.toLocaleString()}</td></tr>)}</tbody>
        </table>
      ) : (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`${platformName(platform)}: ${trend.words}`} onPointerLeave={() => setHover(null)}>
            {[0, 0.5, 1].map((f) => (
              <g key={f}><line x1={padL} x2={W} y1={y(max * f)} y2={y(max * f)} stroke="#E4E7EC" />
                <text x={padL - 6} y={y(max * f) + 3.5} textAnchor="end" fontSize="10" fill="#5B6B7F">{fmt(max * f)}</text></g>
            ))}
            {line && <line x1={line[0]} y1={line[1]} x2={line[2]} y2={line[3]} stroke="#1F2937" strokeWidth={1.6} strokeDasharray={trend.verdict === "rising" || trend.verdict === "falling" ? undefined : "4 4"} />}
            {points.map((p, i) => (
              <circle key={i} cx={x(t[i])} cy={y(p.value)} r={hover === i ? 5 : 3.5} fill={colour} fillOpacity={0.75} stroke="#fff" strokeWidth={1.5}
                onPointerEnter={() => setHover(i)} />
            ))}
            <text x={padL} y={H - 6} fontSize="10" fill="#5B6B7F">{shortDate(points[0].at)}</text>
            <text x={W - 10} y={H - 6} textAnchor="end" fontSize="10" fill="#5B6B7F">{shortDate(points[points.length - 1].at)}</text>
          </svg>
          {hover !== null && (
            <div className="pointer-events-none absolute top-0 rounded-lg border border-line bg-white px-3 py-2 text-xs shadow-lg" style={{ left: `${Math.min(70, (x(t[hover]) / W) * 100)}%` }}>
              <p className="text-ink-muted">{shortDate(points[hover].at)}</p>
              <p><b className="tabular-nums">{points[hover].value.toLocaleString()}</b> <span className="text-ink-soft">{metricName(metric)}</span></p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export type Group = { group: string; n: number; median: number | null };

/** Groups (weekday, time of day, length) by how their posts did against the typical post of each platform (1 = typical). */
export function GroupBars({ groups, minGroup, best }: { groups: Group[]; minGroup: number; best?: string | null }) {
  const [table, setTable] = useState(false);
  const max = Math.max(1.2, ...groups.map((g) => g.median || 0));
  if (!groups.length) return <p className="py-4 text-sm text-ink-muted">No posts with numbers here yet.</p>;
  return (
    <div>
      <div className="mb-2 flex justify-end"><Toggle show={table} set={setTable} /></div>
      {table ? (
        <table className="w-full text-xs tabular-nums">
          <thead><tr className="text-left text-ink-muted"><th className="py-1 font-medium">Group</th><th className="font-medium">Times typical (median)</th><th className="font-medium">Posts</th></tr></thead>
          <tbody>{groups.map((g) => <tr key={g.group} className="border-t border-line"><td className="py-1">{g.group}</td><td>{g.median?.toFixed(2)}</td><td>{g.n}</td></tr>)}</tbody>
        </table>
      ) : (
        <ul className="space-y-2">
          {groups.map((g) => {
            const few = g.n < minGroup;
            return (
              <li key={g.group} className="grid grid-cols-[8.75rem_1fr_3.5rem] items-center gap-3 text-sm" title={`${g.group}: ${g.median?.toFixed(2)} times typical, ${g.n} posts`}>
                <span className={`truncate ${g.group === best ? "font-semibold text-ink" : "text-ink-soft"}`}>{g.group}</span>
                <span className="relative flex items-center"><span className="absolute -top-1 h-[18px] w-px bg-ink-soft/50" style={{ left: `${100 / max}%` }} aria-hidden />
                  <span className={`h-2.5 rounded-r-[3px] ${few ? "bg-ink-muted/30" : g.group === best ? "bg-sea" : "bg-sea/50"}`}
                  style={{ width: `${Math.max(2, ((g.median || 0) / max) * 100)}%` }} /></span>
                <span className="text-xs tabular-nums text-ink-soft">{g.median?.toFixed(2)} <span className="text-ink-muted">({g.n})</span></span>
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-2 text-[11.5px] text-ink-muted">1.00 is the typical post of its own platform; the line marks it. Grey bars have fewer than {minGroup} posts and are not compared.</p>
    </div>
  );
}
