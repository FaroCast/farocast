"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { api } from "@/studio/api";
import { PlatformBars, PostsPerWeek, StatTile, WeekRow, WeeklyLine } from "@/studio/charts";
import FilterMenu, { FilterValue, passes } from "@/studio/FilterMenu";
import { Icon } from "@/studio/icons";
import { GroupBars, Spread, SpreadRows, Trend, TrendChart } from "@/studio/statcharts";
import PlatformLogo, { PlatformTag } from "@/studio/PlatformLogo";
import { ago } from "@/studio/TopBar";
import { Button, fmtDate, Notice, PageHeader, platformName, useApi } from "@/studio/ui";

type Row = { id: string; platform: string; url: string; published_at: string | null; title: string; topic: string | null;
  topic_title: string | null; read_at: string | null; impressions: number | null; reactions: number | null; comments: number | null;
  reposts: number | null; saves: number | null; impressions_before: number | null; views: number | null; source: string | null; kind: string | null };
type Point = { point?: string; action?: string; evidence?: string; why?: string };
type Advice = { summary: string; working: Point[]; not_working: Point[]; next: Point[]; at: string; posts: number; _model?: string };
type Status = { running: boolean; started: string | null; ended: string | null; result: Record<string, { read: number; failed: number; error?: string }> | null; error: string | null };
type Pair = { now: number; before: number };
type Summary = { stats: { span_days: number; posts: Pair; impressions: Pair; engaged: Pair; comments: Pair }; weeks: WeekRow[];
  platforms: { platform: string; posts: number; impressions: number; engaged: number; read: number }[];
  by_project: { topic: string; title: string; posts: number; platforms: string[]; impressions: number; engaged: number; comments: number; last: string | null }[] };
type Coverage = { platform: string; live: number; read: number; fields: string[]; last: string | null; reader: string; enabled: boolean;
  method: string | null; via: Record<string, number>; api_reader: boolean; browser_reader: boolean };
type Found = { words: string; verdict?: string; test?: string; p?: number; effect?: number; effect_name?: string; size?: string; best?: string;
  supported?: boolean; groups?: { group: string; n: number; median: number | null }[]; left_out?: string[]; min_group?: number; no_time?: number };
type Stats = { posts: number; headline: { platform: string | null; words: string }[];
  platforms: (Spread & { words: string; rate: { n: number; median: number | null; q1: number | null; q3: number | null }; points: { at: string; value: number }[]; trend: Trend })[];
  topics: { topic: string; title: string; n: number; median: number; q1: number | null; q3: number | null; words: string }[];
  comparisons: { platforms: Found; kinds: (Found & { platform: string; metric: string })[] };
  forecasts: { platform: string; kind: string; metric: string; n: number; low: number | null; high: number | null; coverage: number | null; typical?: number; words: string }[];
  when: { weekday: Found; hour: Found; length: Found; timezone: string }; options: Record<string, number> };
type Labels = { labelled: number; sentiment: Record<"positive" | "neutral" | "negative", number>; themes: { theme: string; comments: number }[];
  open_questions: { id: string; author: string; platform: string; url: string | null; text: string }[] };
type Writer = { months: { month: string; platform: string; posts: number; engaged: number | null; impressions: number | null }[] };
type Audience = { labels: Labels; comments: number; people: number; returning: number; answered: number; per_platform: Record<string, number>;
  per_week: Record<string, number>; top: { name: string; url: string | null; comments: number; posts: number; platforms: string[]; last: string | null }[];
  themes: { summary: string; themes: { theme: string; comments: number; example?: string }[]; questions: string[]; objections: string[];
    follow_ups: { idea: string; why: string }[]; at: string } | null };
type Plan = { summary: string; topics: { title: string; angle: string; why: string; platforms: string[]; evidence?: number[] }[];
  trends: { trend: string; evidence?: number[] }[]; sources: { n: number; title: string; url: string | null; via: string; year: number | null }[]; at: string };

const TABS = ["Overview", "Statistics", "Posts", "Audience", "Plan"] as const;
const VIA: Record<string, string> = { api: "API", browser: "browser", manual: "by hand" };
const n = (v: number | null) => (v == null ? "" : v.toLocaleString());
const rate = (r: Row) => { const d = r.impressions || r.views; return d ? ((r.reactions || 0) + (r.comments || 0) + (r.reposts || 0)) / d : null; };
const FIELD: Record<string, string> = { views: "views", impressions: "impressions", reactions: "reactions", comments: "comments", reposts: "reposts", shares: "sends", saves: "saves", clicks: "clicks", followers_gained: "followers gained" };

type ProjDetail = { topic: string; title: string; first: string | null; last: string | null; missing: string[];
  posts: Row[]; platforms: { platform: string; posts: number; read: number; impressions: number; engaged: number; comments: number; rate: number | null }[];
  comments: { author: string; platform: string; text: string; mine: boolean; at: string | null; status: string }[];
  advice: { summary: string; strongest?: string; readers?: string; recommendations?: { action: string; why: string }[];
    follow_ups?: { idea: string; why: string }[]; at: string; _model?: string } | null };

function ProjectDetails({ slug, onClose }: { slug: string; onClose: () => void }) {
  const d = useApi<ProjDetail>(`/api/insights/project/${slug}`, [slug]);
  const [advice, setAdvice] = useState<ProjDetail["advice"]>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setAdvice(d.data?.advice || null); }, [d.data]);
  useEffect(() => { const k = (e: KeyboardEvent) => e.key === "Escape" && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [onClose]);
  const ask = async () => {
    setBusy(true); setErr(null);
    try { setAdvice(await api(`/api/insights/project/${slug}/advice`, { method: "POST" })); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const x = d.data;
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-ink/30" onClick={onClose}>
      <aside role="dialog" aria-modal="true" aria-label="Project details" onClick={(e) => e.stopPropagation()}
        className="flex h-full w-full max-w-2xl flex-col overflow-hidden bg-white shadow-xl">
        <div className="flex items-start justify-between gap-3 border-b border-line px-6 py-4">
          <div className="min-w-0">
            <p className="text-xs text-ink-muted">Project insights</p>
            <h2 className="text-[17px] font-semibold leading-snug">{x?.title || slug}</h2>
            {x && <p className="text-xs text-ink-muted">{x.posts.length} posts{x.first ? `, ${fmtDate(x.first)}` : ""}{x.last && x.last !== x.first ? ` to ${fmtDate(x.last)}` : ""}</p>}
          </div>
          <button onClick={onClose} aria-label="Close" className="rounded p-1 text-ink-muted hover:bg-paper hover:text-ink"><Icon name="close" size={18} /></button>
        </div>
        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          {d.error && <Notice kind="error">{d.error}</Notice>}
          {x && (<>
            <section>
              <h3 className="mb-2 text-sm font-semibold">By platform</h3>
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-ink-muted"><tr><th className="py-1 font-medium">Platform</th><th className="py-1 text-right font-medium">Impressions</th>
                  <th className="py-1 text-right font-medium">Engaged</th><th className="py-1 text-right font-medium">Comments</th><th className="py-1 text-right font-medium">Rate</th></tr></thead>
                <tbody className="divide-y divide-line">
                  {x.platforms.map((p) => (
                    <tr key={p.platform}>
                      <td className="py-1.5"><PlatformTag platform={p.platform} /></td>
                      {p.read ? (<>
                        <td className="py-1.5 text-right tabular-nums">{p.impressions.toLocaleString()}</td>
                        <td className="py-1.5 text-right tabular-nums">{p.engaged}</td>
                        <td className="py-1.5 text-right tabular-nums">{p.comments}</td>
                        <td className="py-1.5 text-right tabular-nums text-ink-soft">{p.rate != null ? `${(p.rate * 100).toFixed(1)}%` : ""}</td>
                      </>) : <td colSpan={4} className="py-1.5 text-right text-xs text-ink-muted">Live, numbers not read</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
              {x.missing.length > 0 && <p className="mt-2 text-xs text-ink-muted">Not published on {x.missing.map(platformName).join(", ")}. <Link href={`/studio/project?slug=${encodeURIComponent(slug)}`} className="text-sea-dark hover:underline">Open the project</Link></p>}
            </section>
            <section>
              <h3 className="mb-2 text-sm font-semibold">Posts</h3>
              <ul className="space-y-2">
                {x.posts.map((r) => (
                  <li key={r.id} className="flex items-start gap-2 text-sm">
                    <PlatformLogo platform={r.platform} size={16} className="mt-0.5" />
                    <span className="min-w-0 flex-1"><a href={r.url} target="_blank" rel="noreferrer" className="line-clamp-1 hover:text-sea-dark">{r.title}</a>
                      <span className="block text-xs text-ink-muted">{r.published_at ? fmtDate(r.published_at) : ""}{r.read_at ? `, ${n(r.impressions) || 0} impressions, ${n(r.reactions) || 0} reactions, ${n(r.comments) || 0} comments` : ""}</span></span>
                  </li>
                ))}
              </ul>
            </section>
            <section className="rounded-lg bg-paper/70 p-4">
              <div className="flex items-start justify-between gap-3">
                <h3 className="text-sm font-semibold">What to make of it</h3>
                <Button variant="quiet" onClick={ask} disabled={busy}>{busy ? "Thinking" : advice ? "Ask again" : "Ask"}</Button>
              </div>
              {err && <div className="mt-2"><Notice kind="error">{err}</Notice></div>}
              {!advice && !busy && <p className="mt-1 text-sm text-ink-muted">The local model reads this project&apos;s numbers and comments and suggests what to do next. It takes about a minute.</p>}
              {busy && <p className="mt-1 text-sm text-ink-muted" aria-live="polite">Reading the numbers and comments. This takes about a minute, longer when the model is busy with another job.</p>}
              {advice && (
                <div className="mt-2 space-y-3 text-sm">
                  <p className="text-xs text-ink-muted">{ago(advice.at)}{advice._model ? `, ${advice._model}` : ""}</p>
                  <p className="leading-relaxed">{advice.summary}</p>
                  {advice.strongest && <p><span className="font-medium">Did best. </span>{advice.strongest}</p>}
                  {advice.readers && <p><span className="font-medium">Readers. </span>{advice.readers}</p>}
                  {!!advice.recommendations?.length && <div><h4 className="text-xs font-semibold text-ink-soft">Recommendations</h4>
                    <ul className="mt-1 space-y-1.5">{advice.recommendations.map((r, i) => <li key={i}>{r.action}<span className="block text-xs text-ink-muted">{r.why}</span></li>)}</ul></div>}
                  {!!advice.follow_ups?.length && <div><h4 className="text-xs font-semibold text-ink-soft">Next posts it suggests</h4>
                    <ul className="mt-1 space-y-1.5">{advice.follow_ups.map((f, i) => <li key={i}>{f.idea}<span className="block text-xs text-ink-muted">{f.why}</span>
                      <Link href={`/studio/brainstorm?idea=${encodeURIComponent(f.idea)}&notes=${encodeURIComponent(f.why)}`} className="text-xs font-medium text-sea-dark hover:underline">Research this</Link></li>)}</ul></div>}
                </div>
              )}
            </section>
            <section>
              <h3 className="mb-2 text-sm font-semibold">Comments <span className="font-normal text-ink-muted">{x.comments.filter((c) => !c.mine).length}</span></h3>
              {!x.comments.length && <p className="text-sm text-ink-muted">No comments read on this project.</p>}
              <ul className="space-y-2.5">
                {x.comments.slice(0, 20).map((c, i) => (
                  <li key={i} className={`rounded-lg px-3 py-2 text-sm ${c.mine ? "ml-6 bg-sea-tint/60" : "bg-paper"}`}>
                    <p className="text-xs text-ink-muted"><span className="font-medium text-ink">{c.mine ? "You" : c.author}</span>, {platformName(c.platform)}, {ago(c.at)}</p>
                    <p className="mt-0.5 whitespace-pre-line">{c.text}</p>
                  </li>
                ))}
              </ul>
            </section>
          </>)}
        </div>
      </aside>
    </div>
  );
}

function Evidence({ ids, sources }: { ids?: number[]; sources: Plan["sources"] }) {
  if (!ids?.length) return null;
  return <span className="text-xs text-ink-muted"> [{ids.map((i, j) => { const s = sources.find((x) => x.n === i);
    return <span key={i}>{j > 0 && ", "}{s?.url ? <a href={s.url} target="_blank" rel="noreferrer" title={s.title} className="text-sea-dark hover:underline">{i}</a> : i}</span>; })}]</span>;
}

function Said({ children }: { children: React.ReactNode }) {
  return <p className="text-[13.5px] leading-relaxed text-ink-soft">{children}</p>;
}

function Statistics({ st }: { st: Stats }) {
  const [trendOf, setTrendOf] = useState(st.platforms[0]?.platform || "");
  const cur = st.platforms.find((p) => p.platform === trendOf) || st.platforms[0];
  const card = "rounded-xl border border-line bg-white px-5 py-4";
  if (!st.platforms.length) return <Notice>No post has numbers yet. Read the numbers first; the statistics follow from them.</Notice>;
  const testLine = (f: Found) => f.test && f.p != null ? `${f.test}, p ${f.p < 0.001 ? "< 0.001" : `= ${f.p.toFixed(3)}`}, ${f.effect_name} ${f.effect?.toFixed(2)} (${f.size})` : null;
  return (
    <div className="space-y-6">
      <p className="text-[13px] text-ink-muted">From {st.posts} posts with numbers, computed by plain code (the same every time). A finding is called one only when its test clears p &lt; {st.options.alpha}; with fewer than {st.options.min_group} posts in a group nothing is compared.</p>
      <section className={card}>
        <h2 className="text-[16px] font-semibold">Typical post per platform</h2>
        <div className="mt-1 grid gap-5 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <SpreadRows rows={st.platforms} />
          <ul className="space-y-2">{st.platforms.map((p) => (
            <li key={p.platform} className="flex items-start gap-2"><PlatformLogo platform={p.platform} size={16} className="mt-0.5" /><Said>{p.words}
              {p.rate.n > 0 && <> Engagement rate: {(100 * (p.rate.median || 0)).toFixed(1)}% typical{p.rate.n >= 4 && p.rate.q1 != null ? `, middle half ${(100 * p.rate.q1).toFixed(1)}% to ${(100 * (p.rate.q3 || 0)).toFixed(1)}%` : ""}.</>}</Said></li>))}</ul>
        </div>
      </section>

      <section className={card}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-[16px] font-semibold">Trend over time</h2>
          <div className="flex flex-wrap gap-1" role="group" aria-label="Platform">{st.platforms.map((p) => (
            <button key={p.platform} onClick={() => setTrendOf(p.platform)} aria-pressed={cur?.platform === p.platform}
              className={`flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs ${cur?.platform === p.platform ? "border-ink bg-ink text-white" : "border-line text-ink-soft hover:text-ink"}`}>
              <PlatformLogo platform={p.platform} size={13} />{platformName(p.platform)}</button>))}</div>
        </div>
        {cur && <div className="mt-2 grid gap-5 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <TrendChart platform={cur.platform} metric={cur.metric} points={cur.points} trend={cur.trend} />
          <div className="space-y-2"><Said>{cur.trend.words}</Said>
            <p className="text-xs text-ink-muted">Mann-Kendall test for a steady rise or fall, with Sen&apos;s slope (the line; dashed when it could be chance). Each dot is one post.</p></div>
        </div>}
      </section>

      <section className={card}>
        <h2 className="text-[16px] font-semibold">Comparisons</h2>
        <div className="mt-2 grid gap-5 lg:grid-cols-2">
          <div className="space-y-2">
            <h3 className="text-sm font-semibold">Engagement rate between platforms</h3>
            {!!st.comparisons.platforms.groups?.length && <GroupTable groups={st.comparisons.platforms.groups} pct minGroup={st.options.min_group} />}
            <Said>{st.comparisons.platforms.words}</Said>
            {testLine(st.comparisons.platforms) && <p className="text-xs text-ink-muted">{testLine(st.comparisons.platforms)}</p>}
          </div>
          <div className="space-y-3">
            <h3 className="text-sm font-semibold">Kinds of post on each platform</h3>
            {!st.comparisons.kinds.length && <Said>Every platform has one kind of post so far, so there is nothing to compare.</Said>}
            {st.comparisons.kinds.map((k) => (
              <div key={k.platform} className="flex items-start gap-2"><PlatformLogo platform={k.platform} size={16} className="mt-0.5" />
                <div><Said>{k.words}</Said>{testLine(k) && <p className="text-xs text-ink-muted">{testLine(k)}</p>}</div></div>))}
          </div>
        </div>
      </section>

      <section className={card}>
        <h2 className="text-[16px] font-semibold">What a new post will likely get</h2>
        <p className="text-[13px] text-ink-muted">A range from your own past posts of the same platform and kind, not a promise and never a single number.</p>
        <ul className="mt-3 divide-y divide-line">{st.forecasts.map((f) => (
          <li key={`${f.platform}-${f.kind}`} className="grid gap-2 py-2.5 md:grid-cols-[13rem_1fr]">
            <span className="flex items-center gap-2 text-sm"><PlatformLogo platform={f.platform} size={16} />{platformName(f.platform)}, {f.kind}</span>
            <Said>{f.words}</Said>
          </li>))}</ul>
      </section>

      <section className={card}>
        <h2 className="text-[16px] font-semibold">When and how long</h2>
        <p className="text-[13px] text-ink-muted">Each post is measured against the typical post of its own platform, so platforms can be pooled. Times are in {st.when.timezone}. A best slot is named only when the test supports it.</p>
        <div className="mt-3 grid gap-6 lg:grid-cols-3">
          {([["Weekday", st.when.weekday], ["Time of day", st.when.hour], ["Length", st.when.length]] as [string, Found][]).map(([h, f]) => (
            <div key={h} className="space-y-2">
              <h3 className="text-sm font-semibold">{h}{f.supported && <span className="ml-2 rounded-full bg-sea-tint px-2 py-0.5 text-[11px] font-medium text-sea-dark">supported</span>}</h3>
              <GroupBars groups={f.groups || []} minGroup={st.options.min_group} best={f.supported ? f.best : null} />
              <Said>{f.words}</Said>
            </div>))}
        </div>
      </section>

      {!!st.topics.length && (
        <section className={card}>
          <h2 className="text-[16px] font-semibold">Projects against the typical post</h2>
          <p className="text-[13px] text-ink-muted">1.00 is a typical post of its own platform. Projects with two or more posts with numbers.</p>
          <ul className="mt-3 divide-y divide-line">{st.topics.slice(0, 15).map((t) => (
            <li key={t.topic} className="grid gap-2 py-2 text-sm md:grid-cols-[1fr_16rem]">
              <Link href={`/studio/project?slug=${encodeURIComponent(t.topic)}`} className="line-clamp-1 hover:text-sea-dark">{t.title}</Link>
              <span className="text-ink-soft">{t.words}</span>
            </li>))}</ul>
        </section>
      )}
    </div>
  );
}

function GroupTable({ groups, pct, minGroup }: { groups: { group: string; n: number; median: number | null }[]; pct?: boolean; minGroup: number }) {
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-xs text-ink-muted"><tr><th className="py-1 font-medium">Platform</th><th className="py-1 text-right font-medium">Median</th><th className="py-1 text-right font-medium">Posts</th></tr></thead>
      <tbody className="divide-y divide-line">{groups.map((g) => (
        <tr key={g.group} className={g.n < minGroup ? "text-ink-muted" : ""}>
          <td className="py-1.5"><PlatformTag platform={g.group} /></td>
          <td className="py-1.5 text-right tabular-nums">{g.median == null ? "" : pct ? `${(g.median * 100).toFixed(1)}%` : g.median.toLocaleString()}</td>
          <td className="py-1.5 text-right tabular-nums">{g.n}{g.n < minGroup ? " (too few)" : ""}</td>
        </tr>))}</tbody>
    </table>
  );
}

export default function Insights() {
  const [tab, setTab] = useState<typeof TABS[number]>("Overview");
  const [days, setDays] = useState(30);
  const summary = useApi<Summary>(`/api/home?days=${days}&weeks=${days > 90 ? 52 : days > 30 ? 26 : 12}`, [days]);
  const posts = useApi<Row[]>("/api/insights/posts");
  const cov = useApi<Coverage[]>("/api/insights/coverage");
  const saved = useApi<Advice | null>("/api/insights/advice");
  const aud = useApi<Audience>(tab === "Audience" ? "/api/insights/audience" : null, [tab]);
  const planSaved = useApi<Plan | null>(tab === "Plan" ? "/api/insights/plan" : null, [tab]);
  const stats = useApi<Stats>(tab === "Statistics" || tab === "Overview" ? "/api/insights/stats" : null, [tab]);
  const writer = useApi<Writer>(tab === "Overview" ? "/api/insights/writer" : null, [tab]);
  const [status, setStatus] = useState<Status | null>(null);
  const [advice, setAdvice] = useState<Advice | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [filter, setFilter] = useState<FilterValue>({});
  const [sort, setSort] = useState<"date" | "impressions" | "rate" | "comments">("date");
  const [detail, setDetail] = useState<string | null>(null);

  useEffect(() => { if (saved.data) setAdvice(saved.data); }, [saved.data]);
  useEffect(() => { if (planSaved.data) setPlan(planSaved.data); }, [planSaved.data]);
  useEffect(() => { api<Status>("/api/metrics/status").then(setStatus).catch(() => {}); }, []);
  useEffect(() => {
    if (!status?.running) return;
    const t = setInterval(async () => {
      const s = await api<Status>("/api/metrics/status");
      setStatus(s);
      if (!s.running) { posts.reload(); summary.reload(); cov.reload(); stats.reload(); }
    }, 3000);
    return () => clearInterval(t);
  }, [status?.running]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = async <T,>(key: string, fn: () => Promise<T>) => {
    setBusy(key); setErr(null);
    try { return await fn(); } catch (e) { setErr((e as Error).message); } finally { setBusy(null); }
  };
  const read = () => run("read", async () => { await api("/api/metrics/refresh", { method: "POST" }); setStatus(await api<Status>("/api/metrics/status")); });
  const ask = () => run("advice", async () => setAdvice(await api<Advice>("/api/insights/advice", { method: "POST" })));
  const label = () => run("labels", async () => {
    const r = await api<{ labelled: number; left: number; errors: string[] }>("/api/insights/audience/labels", { method: "POST" });
    if (r.errors.length) setErr(`Labelled ${r.labelled}; the model stopped: ${r.errors[0]}`);
    aud.reload();
  });
  const themes = () => run("themes", async () => { await api("/api/insights/audience/themes", { method: "POST" }); aud.reload(); });
  const makePlan = () => run("plan", async () => setPlan(await api<Plan>("/api/insights/plan", { method: "POST" })));

  const withNumbers = useMemo(() => (posts.data || []).filter((r) => r.read_at), [posts.data]);
  const rows = useMemo(() => {
    const r = withNumbers.filter((x) => passes(filter, "platform", x.platform));
    const by = { impressions: (x: Row) => x.impressions || x.views || 0, rate: (x: Row) => rate(x) || 0, comments: (x: Row) => x.comments || 0 };
    return sort === "date" ? r : [...r].sort((a, b) => by[sort](b) - by[sort](a));
  }, [withNumbers, filter, sort]);
  const s = summary.data;
  const where = (r: Row) => (r.topic === "general-posts" ? "Standalone post" : r.topic_title || r.topic);

  return (
    <>
      <PageHeader title="Insights" lead="How your posts are doing on all platforms, what your readers talk about, and what to write next.">
        <Button variant="quiet" onClick={read} disabled={!!status?.running}>
          <span className="inline-flex items-center gap-1.5"><Icon name="refresh" size={15} className={status?.running ? "animate-spin" : ""} />{status?.running ? "Reading numbers" : "Read the numbers now"}</span>
        </Button>
      </PageHeader>
      {err && <div className="mb-4"><Notice kind="error">{err}</Notice></div>}

      <div role="tablist" aria-label="Insights" className="mb-5 flex gap-1 border-b border-line cf-noscroll overflow-x-auto sm:overflow-visible">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3.5 py-2 text-[14px] ${tab === t ? "border-sea font-semibold text-ink" : "border-transparent text-ink-soft hover:text-ink"}`}>{t}</button>
        ))}
        {status && (status.running || status.ended) && (
          <span className="ml-auto self-center text-xs text-ink-muted" aria-live="polite">{status.running ? "Reading in your Chrome now" : `Numbers read ${ago(status.ended)}`}</span>
        )}
      </div>

      {tab === "Overview" && (
        <div className="space-y-6">
          <PatreonCard />
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex rounded-full border border-line bg-white p-0.5" role="group" aria-label="Period">
              {[7, 30, 90, 365].map((d) => (
                <button key={d} onClick={() => setDays(d)} aria-pressed={days === d}
                  className={`rounded-full px-3 py-1 text-sm ${days === d ? "bg-ink text-white" : "text-ink-soft hover:text-ink"}`}>{d === 365 ? "12 months" : `${d} days`}</button>
              ))}
            </div>
            <span className="text-xs text-ink-muted">compared with the {days === 365 ? "12 months" : `${days} days`} before</span>
          </div>
          {s && (
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <StatTile label="Posts that went live" now={s.stats.posts.now} before={s.stats.posts.before} span={s.stats.span_days} />
              <StatTile label="Impressions" now={s.stats.impressions.now} before={s.stats.impressions.before} span={s.stats.span_days} />
              <StatTile label="Reactions, comments, reposts" now={s.stats.engaged.now} before={s.stats.engaged.before} span={s.stats.span_days} />
              <StatTile label="Comments" now={s.stats.comments.now} before={s.stats.comments.before} span={s.stats.span_days} />
            </div>
          )}
          <div className="grid gap-6 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
            <div className="min-w-0 space-y-6">
              {s && (
                <section className="rounded-xl border border-line bg-white px-5 py-4">
                  <h2 className="text-[16px] font-semibold">Posts per week</h2>
                  <p className="mb-3 text-[13px] text-ink-muted">Every post that went live, by platform.</p>
                  <PostsPerWeek weeks={s.weeks} />
                </section>
              )}
              {s && (
                <section className="rounded-xl border border-line bg-white px-5 py-4">
                  <h2 className="text-[16px] font-semibold">Impressions per week</h2>
                  <p className="text-[13px] text-ink-muted">For posts published that week, on the platforms whose numbers are read.</p>
                  <WeeklyLine weeks={s.weeks.map((w) => ({ week: w.week, value: w.impressions }))} label="Impressions" />
                </section>
              )}
              {!!writer.data?.months.length && (
                <section className="rounded-xl border border-line bg-white px-5 py-4">
                  <h2 className="text-[16px] font-semibold">The typical post, month by month</h2>
                  <p className="mb-3 text-[13px] text-ink-muted">The median post of each platform, by the month it went live, from its latest reading.</p>
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm tabular-nums">
                      <thead><tr className="text-left text-xs text-ink-soft"><th className="py-1 pr-3 font-medium">Month</th><th className="pr-3 font-medium">Platform</th>
                        <th className="pr-3 text-right font-medium">Posts</th><th className="pr-3 text-right font-medium">Impressions</th><th className="text-right font-medium">Reactions, comments, reposts</th></tr></thead>
                      <tbody className="divide-y divide-line">
                        {[...writer.data.months].reverse().map((m) => (
                          <tr key={m.month + m.platform}><td className="py-1.5 pr-3">{m.month}</td>
                            <td className="pr-3"><span className="flex items-center gap-1.5"><PlatformLogo platform={m.platform} size={14} />{platformName(m.platform)}</span></td>
                            <td className="pr-3 text-right">{m.posts}</td><td className="pr-3 text-right">{m.impressions ?? "not read"}</td><td className="text-right">{m.engaged ?? "not read"}</td></tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}
            </div>
            <section className="h-fit rounded-xl border border-line bg-white px-5 py-4">
              <div className="flex items-start justify-between gap-3">
                <h2 className="text-[16px] font-semibold">What the numbers suggest</h2>
                <Button variant="quiet" onClick={ask} disabled={busy === "advice" || withNumbers.length < 3}>{busy === "advice" ? "Thinking" : advice ? "Ask again" : "Ask"}</Button>
              </div>
              {!advice && <p className="mt-2 text-sm text-ink-muted">The local model reads the figures on this page only, and names the posts it relies on.</p>}
              {advice && (
                <div className="mt-2 space-y-3 text-sm">
                  <p className="text-xs text-ink-muted">{ago(advice.at)}, from {advice.posts} posts{advice._model ? `, ${advice._model}` : ""}</p>
                  <p className="leading-relaxed">{advice.summary}</p>
                  {([["Working", advice.working], ["Not working", advice.not_working], ["Next", advice.next]] as [string, Point[]][]).map(([h, list]) =>
                    list?.length ? (
                      <div key={h}>
                        <h3 className="text-xs font-semibold text-ink-soft">{h}</h3>
                        <ul className="mt-1 space-y-1.5">{list.map((x, i) => <li key={i}>{x.point || x.action}{(x.evidence || x.why) && <span className="block text-xs text-ink-muted">{x.evidence || x.why}</span>}</li>)}</ul>
                      </div>
                    ) : null)}
                </div>
              )}
            </section>
          </div>

          {stats.data && (
            <section className="rounded-xl border border-line bg-white px-5 py-4">
              <div className="flex items-start justify-between gap-3">
                <h2 className="text-[16px] font-semibold">What the numbers show, tested</h2>
                <button onClick={() => setTab("Statistics")} className="text-[13px] font-medium text-sea-dark hover:underline">All statistics</button>
              </div>
              <p className="text-[13px] text-ink-muted">Only findings that clear a test are listed; the Statistics tab shows the rest and how many posts each rests on.</p>
              {stats.data.headline.length ? (
                <ul className="mt-2 space-y-1.5 text-sm">{stats.data.headline.map((h, i) => (
                  <li key={i} className="flex items-start gap-2">{h.platform ? <PlatformLogo platform={h.platform} size={16} className="mt-0.5" /> : <Icon name="insights" size={16} className="mt-0.5 text-ink-muted" />}<span>{h.words}</span></li>))}</ul>
              ) : <p className="mt-2 text-sm text-ink-soft">Nothing stands out yet from {stats.data.posts} posts with numbers. Trends need {stats.data.options.min_trend} posts on a platform, comparisons {stats.data.options.min_group} in each group.</p>}
            </section>
          )}

          <section className="rounded-xl border border-line bg-white">
            <div className="border-b border-line px-5 py-3">
              <h2 className="text-[16px] font-semibold">What Studio reads on each platform</h2>
              <p className="text-[13px] text-ink-muted">Numbers mean different things on each platform, so they are never summed where one is missing.</p>
            </div>
            <ul className="divide-y divide-line">
              {(cov.data || []).map((c) => (
                <li key={c.platform} className="grid items-center gap-3 px-5 py-3 md:grid-cols-[13rem_8rem_1fr]">
                  <PlatformTag platform={c.platform} />
                  <span className="text-sm tabular-nums"><b className="font-semibold">{c.read}</b> <span className="text-ink-muted">of {c.live} posts read</span></span>
                  <span className="text-[13px] text-ink-soft">{c.reader}{c.last ? `. Last read ${ago(c.last)}` : ""}{c.fields.length ? `. Has: ${c.fields.map((f) => FIELD[f] || f).join(", ")}` : ""}
                    {c.method && <span className="block text-xs text-ink-muted">Set to read {c.method === "manual" ? "nothing (by hand)" : `by ${VIA[c.method]}`}{c.method === "api" && c.browser_reader ? ", the browser as backup" : ""}
                      {Object.keys(c.via || {}).length ? `. Latest numbers came by ${Object.entries(c.via).map(([k, v]) => `${VIA[k] || k} (${v})`).join(", ")}` : ""}</span>}</span>
                </li>
              ))}
            </ul>
          </section>

          {s && s.platforms.some((p) => p.read) && (
            <section className="rounded-xl border border-line bg-white px-5 py-4">
              <h2 className="mb-3 text-[16px] font-semibold">Impressions by platform, all time</h2>
              <PlatformBars unit="impressions" rows={s.platforms.filter((p) => p.posts).map((p) => p.read ? { platform: p.platform, value: p.impressions } : { platform: p.platform, value: 0, note: "No impressions read" })} />
            </section>
          )}

          {s && s.by_project.length > 0 && (
            <section className="overflow-hidden rounded-xl border border-line bg-white">
              <div className="border-b border-line px-5 py-3">
                <h2 className="text-[16px] font-semibold">Project insights</h2>
                <p className="text-[13px] text-ink-muted">All platform parts of a project added up, so you see how a whole topic did.</p>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-ink-muted"><tr className="border-b border-line">
                    <th className="px-5 py-2 font-medium">Project</th><th className="px-2 py-2 font-medium">Platforms</th>
                    <th className="px-2 py-2 text-right font-medium">Impressions</th><th className="px-2 py-2 text-right font-medium">Engaged</th>
                    <th className="px-2 py-2 text-right font-medium">Comments</th><th className="px-2 py-2 font-medium">Last post</th><th className="px-5 py-2 font-medium"><span className="sr-only">Details</span></th></tr></thead>
                  <tbody className="divide-y divide-line">
                    {s.by_project.map((p) => (
                      <tr key={p.topic} className="hover:bg-paper/60">
                        <td className="max-w-[24rem] px-5 py-2"><Link href={`/studio/project?slug=${encodeURIComponent(p.topic)}`} className="line-clamp-1 hover:text-sea-dark">{p.title}</Link></td>
                        <td className="px-2 py-2"><span className="flex gap-1">{p.platforms.map((x) => <PlatformLogo key={x} platform={x} size={16} />)}</span></td>
                        <td className="px-2 py-2 text-right tabular-nums">{p.impressions.toLocaleString()}</td>
                        <td className="px-2 py-2 text-right tabular-nums">{p.engaged}</td>
                        <td className="px-2 py-2 text-right tabular-nums">{p.comments}</td>
                        <td className="whitespace-nowrap px-2 py-2 text-ink-soft">{p.last ? fmtDate(p.last) : ""}</td>
                        <td className="px-5 py-2 text-right"><button onClick={() => setDetail(p.topic)} className="rounded-md border border-line px-2.5 py-1 text-[13px] font-medium hover:border-sea hover:text-sea-dark">Details</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </div>
      )}

      {detail && <ProjectDetails slug={detail} onClose={() => setDetail(null)} />}
      {tab === "Statistics" && (stats.error ? <Notice kind="error">{stats.error}</Notice> : stats.data ? <Statistics st={stats.data} /> : <p className="text-sm text-ink-muted">Working out the statistics.</p>)}
      {tab === "Posts" && (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <FilterMenu value={filter} onChange={setFilter} results={rows.length} noun="posts" groups={[{ id: "platform", label: "Platform",
              options: Array.from(new Set(withNumbers.map((r) => r.platform))).map((p) => ({ value: p, label: platformName(p), icon: <PlatformLogo platform={p} size={16} />, count: withNumbers.filter((r) => r.platform === p).length })) }]} />
            <span className="text-sm text-ink-muted">{rows.length} posts with numbers</span>
            <select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)} className="ml-auto rounded-md border border-line bg-white px-2 py-1.5 text-sm">
              <option value="date">Newest first</option><option value="impressions">Most impressions</option><option value="rate">Highest engagement rate</option><option value="comments">Most comments</option>
            </select>
          </div>
          <div className="overflow-x-auto rounded-xl border border-line bg-white">
            <table className="w-full text-sm">
              <thead className="border-b border-line text-left text-xs text-ink-muted">
                <tr><th className="px-4 py-2 font-medium">Post</th><th className="px-2 py-2 font-medium">Date</th>
                  <th className="px-2 py-2 text-right font-medium">Impressions</th><th className="px-2 py-2 text-right font-medium">Views</th><th className="px-2 py-2 text-right font-medium">Reactions</th>
                  <th className="px-2 py-2 text-right font-medium">Comments</th><th className="px-2 py-2 text-right font-medium">Reposts</th>
                  <th className="px-4 py-2 text-right font-medium" title="Reactions, comments and reposts as a share of impressions">Engagement rate</th></tr>
              </thead>
              <tbody className="divide-y divide-line">
                {rows.map((r) => {
                  const up = r.impressions != null && r.impressions_before != null ? r.impressions - r.impressions_before : null;
                  return (
                    <tr key={r.id} className="hover:bg-paper/60">
                      <td className="max-w-[30rem] px-4 py-2">
                        <span className="flex items-start gap-2">
                          <PlatformLogo platform={r.platform} size={18} className="mt-0.5" />
                          <span className="min-w-0">
                            <a href={r.url} target="_blank" rel="noreferrer" className="block truncate hover:text-sea-dark">{r.title}</a>
                            {r.topic && (r.topic === "general-posts" ? <span className="block text-xs text-ink-muted">Standalone post</span>
                              : <Link href={`/studio/project?slug=${encodeURIComponent(r.topic)}`} className="block truncate text-xs text-ink-muted hover:text-sea-dark">{where(r)}</Link>)}
                          </span>
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-2 py-2 text-ink-soft">{r.published_at ? fmtDate(r.published_at) : ""}{r.source && <span className="block text-[11px] text-ink-muted">by {VIA[r.source] || r.source}</span>}</td>
                      <td className="px-2 py-2 text-right tabular-nums">{n(r.impressions)}{up ? <span className="ml-1 text-xs text-signal-live">+{up}</span> : null}</td>
                      <td className="px-2 py-2 text-right tabular-nums">{n(r.views)}</td>
                      <td className="px-2 py-2 text-right tabular-nums">{n(r.reactions)}</td>
                      <td className="px-2 py-2 text-right tabular-nums">{n(r.comments)}</td>
                      <td className="px-2 py-2 text-right tabular-nums">{n(r.reposts)}</td>
                      <td className="px-4 py-2 text-right tabular-nums text-ink-soft">{rate(r) != null ? `${(rate(r)! * 100).toFixed(1)}%` : ""}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!rows.length && <p className="p-6 text-sm text-ink-muted">No numbers yet. Read the numbers now.</p>}
          </div>
        </>
      )}

      {tab === "Audience" && aud.data && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {[["Comments read", aud.data.comments], ["People who commented", aud.data.people], ["Came back on another post", aud.data.returning], ["You replied to", aud.data.answered]].map(([l, v]) => (
              <div key={l as string} className="rounded-xl border border-line bg-white px-4 py-3.5">
                <p className="text-[13px] text-ink-soft">{l}</p><p className="mt-1 text-[28px] font-semibold leading-none tabular-nums">{v}</p>
              </div>
            ))}
          </div>
          <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
            <section className="rounded-xl border border-line bg-white">
              <h2 className="border-b border-line px-5 py-3 text-[16px] font-semibold">Who comments</h2>
              <ul className="divide-y divide-line">
                {aud.data.top.map((p) => (
                  <li key={p.name} className="flex items-center gap-3 px-5 py-2.5 text-sm">
                    <span className="min-w-0 flex-1">{p.url ? <a href={p.url} target="_blank" rel="noreferrer" className="font-medium hover:text-sea-dark">{p.name}</a> : <span className="font-medium">{p.name}</span>}
                      <span className="block text-xs text-ink-muted">{p.comments} comment{p.comments > 1 ? "s" : ""} on {p.posts} post{p.posts > 1 ? "s" : ""}, last {ago(p.last)}</span></span>
                    <span className="flex gap-1">{p.platforms.map((x) => <PlatformLogo key={x} platform={x} size={16} />)}</span>
                  </li>
                ))}
                {!aud.data.top.length && <li className="px-5 py-4 text-sm text-ink-muted">No comments read yet.</li>}
              </ul>
            </section>
            <section className="rounded-xl border border-line bg-white px-5 py-4">
              <div className="flex items-start justify-between gap-3">
                <h2 className="text-[16px] font-semibold">What readers talk about</h2>
                <Button variant="quiet" onClick={themes} disabled={busy === "themes" || aud.data.comments < 3}>{busy === "themes" ? "Reading the comments" : aud.data.themes ? "Read them again" : "Find the themes"}</Button>
              </div>
              <div className="mt-3 rounded-lg border border-line px-4 py-3 text-sm">
                <div className="flex items-start justify-between gap-3">
                  <p>{aud.data.labels.labelled
                    ? <>Of {aud.data.labels.labelled} labelled comments, {aud.data.labels.sentiment.positive} are positive, {aud.data.labels.sentiment.neutral} neutral and {aud.data.labels.sentiment.negative} negative.</>
                    : "Each comment gets a label: positive, neutral or negative, whether it asks a question, and what it is about."}</p>
                  <Button variant="quiet" onClick={label} disabled={busy === "labels" || !aud.data.comments}>{busy === "labels" ? "Labelling" : "Label new comments"}</Button>
                </div>
                {!!aud.data.labels.themes.length && <p className="mt-2 text-xs text-ink-muted">About: {aud.data.labels.themes.map((t) => `${t.theme} (${t.comments})`).join(", ")}</p>}
                {!!aud.data.labels.open_questions.length && <div className="mt-3"><h3 className="text-xs font-semibold text-ink-soft">Questions not answered yet</h3>
                  <ul className="mt-1 space-y-1.5">{aud.data.labels.open_questions.map((q) => (
                    <li key={q.id}>{q.text} <span className="block text-xs text-ink-muted">{q.author}, {platformName(q.platform)}{q.url ? <>, <a href={q.url} target="_blank" rel="noreferrer" className="text-sea-dark hover:underline">open</a></> : null}</span></li>))}</ul></div>}
              </div>
              {!aud.data.themes && <p className="mt-2 text-sm text-ink-muted">The local model reads the comments and groups them into themes, questions readers asked and where they pushed back.</p>}
              {aud.data.themes && (
                <div className="mt-2 space-y-4 text-sm">
                  <p className="text-xs text-ink-muted">{ago(aud.data.themes.at)}</p>
                  <p className="leading-relaxed">{aud.data.themes.summary}</p>
                  {!!aud.data.themes.themes?.length && <ul className="space-y-1.5">{aud.data.themes.themes.map((t, i) => (
                    <li key={i}><span className="font-medium">{t.theme}</span> <span className="text-xs text-ink-muted">{t.comments} comments{t.example ? `, "${t.example}"` : ""}</span></li>))}</ul>}
                  {!!aud.data.themes.questions?.length && <div><h3 className="text-xs font-semibold text-ink-soft">Questions readers asked</h3><ul className="mt-1 list-disc space-y-0.5 pl-5">{aud.data.themes.questions.map((q, i) => <li key={i}>{q}</li>)}</ul></div>}
                  {!!aud.data.themes.objections?.length && <div><h3 className="text-xs font-semibold text-ink-soft">Where they pushed back</h3><ul className="mt-1 list-disc space-y-0.5 pl-5">{aud.data.themes.objections.map((q, i) => <li key={i}>{q}</li>)}</ul></div>}
                  {!!aud.data.themes.follow_ups?.length && <div><h3 className="text-xs font-semibold text-ink-soft">Posts the comments ask for</h3><ul className="mt-1 space-y-1.5">{aud.data.themes.follow_ups.map((f, i) => (
                    <li key={i}>{f.idea} <span className="block text-xs text-ink-muted">{f.why}</span>
                      <Link href={`/studio/brainstorm?idea=${encodeURIComponent(f.idea)}`} className="text-xs font-medium text-sea-dark hover:underline">Research this</Link></li>))}</ul></div>}
                </div>
              )}
            </section>
          </div>
        </div>
      )}

      {tab === "Plan" && (
        <div className="space-y-5">
          <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-white px-5 py-4">
            <div className="max-w-2xl">
              <h2 className="text-[16px] font-semibold">Plan what to write next</h2>
              <p className="text-[13px] text-ink-muted">Uses your best posts, the comment themes from Audience, and a fresh search of current discussions and papers on those subjects. Every reason points to its evidence.</p>
            </div>
            <Button onClick={makePlan} disabled={busy === "plan"}>{busy === "plan" ? "Searching and planning, about a minute" : plan ? "Plan again" : "Plan next topics"}</Button>
          </section>
          {plan && (
            <>
              <p className="text-xs text-ink-muted">{ago(plan.at)}. {plan.summary}</p>
              <ul className="grid gap-4 lg:grid-cols-2">
                {plan.topics.map((t, i) => (
                  <li key={i} className="flex flex-col rounded-xl border border-line bg-white p-5">
                    <h3 className="text-[15.5px] font-semibold leading-snug">{t.title}</h3>
                    <p className="mt-1 text-sm text-ink-soft">{t.angle}</p>
                    <p className="mt-2 text-[13px] text-ink-muted">{t.why}<Evidence ids={t.evidence} sources={plan.sources} /></p>
                    <div className="mt-auto flex items-center justify-between gap-2 pt-3">
                      <span className="flex gap-1">{(t.platforms || []).map((p) => <PlatformLogo key={p} platform={p === "twitter" ? "x" : p} size={16} />)}</span>
                      <Link href={`/studio/brainstorm?idea=${encodeURIComponent(t.title)}&notes=${encodeURIComponent(`${t.angle}\n\n${t.why}`)}`} className="rounded-md bg-sea px-3 py-1.5 text-sm font-medium text-white hover:bg-sea-dark">Research this</Link>
                    </div>
                  </li>
                ))}
              </ul>
              {!!plan.trends?.length && (
                <section className="rounded-xl border border-line bg-white px-5 py-4">
                  <h3 className="text-sm font-semibold">What is being discussed</h3>
                  <ul className="mt-2 space-y-1 text-sm">{plan.trends.map((t, i) => <li key={i}>{t.trend}<Evidence ids={t.evidence} sources={plan.sources} /></li>)}</ul>
                </section>
              )}
            </>
          )}
        </div>
      )}
    </>
  );
}


type PatreonSummary = { connected: boolean; ok?: boolean; error?: string; next_step?: string;
  campaign?: { name?: string; url?: string; patron_count?: number }; posts?: { title: string; published_at?: string; members_only: boolean }[]; members_only?: number };

/** Patreon members and the latest posts, read only. Shown only when the Patreon token is set. */
function PatreonCard() {
  const p = useApi<PatreonSummary>("/api/patreon/summary");
  if (!p.data?.connected) return null;
  if (!p.data.ok) return <Notice kind="error">Patreon could not be read: {p.data.error}</Notice>;
  const c = p.data.campaign || {}; const posts = p.data.posts || [];
  return (
    <section className="rounded-xl border border-line bg-white p-5">
      <div className="flex items-center gap-2"><PlatformLogo platform="patreon" /><h2 className="text-[15px] font-semibold">Patreon</h2>
        <span className="ml-auto text-sm text-ink-muted">{c.patron_count ?? 0} members, {p.data.members_only ?? 0} of the latest {posts.length} posts for members only</span></div>
      <ul className="mt-3 divide-y divide-line text-sm">
        {posts.slice(0, 5).map((x, i) => <li key={i} className="flex gap-3 py-1.5"><span className="flex-1">{x.title}</span><span className="text-ink-muted">{x.members_only ? "members" : "public"}</span>{x.published_at && <span className="text-ink-muted">{fmtDate(x.published_at)}</span>}</li>)}
      </ul>
    </section>
  );
}
