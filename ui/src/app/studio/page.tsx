"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/studio/api";
import { PlatformBars, PostsPerWeek, StatTile, WeekRow, WeeklyLine } from "@/studio/charts";
import { Icon } from "@/studio/icons";
import ChiefChat from "@/studio/ChiefChat";
import PlatformLogo from "@/studio/PlatformLogo";
import { ago, NoteRow, useNotes } from "@/studio/TopBar";
import { Notice, platformName, useApi } from "@/studio/ui";

type Pair = { now: number; before: number };
type Top = { platform: string; title: string; url: string; impressions: number; reactions: number; comments: number; published_at: string };
const PERIODS: [number, string][] = [[7, "7 days"], [30, "30 days"], [90, "3 months"], [180, "6 months"], [365, "12 months"]];
type HomeData = {
  stats: { span_days: number; posts: Pair; impressions: Pair; engaged: Pair; comments: Pair };
  weeks: WeekRow[];
  platforms: { platform: string; posts: number; impressions: number; engaged: number; read: number }[];
  todo: { slug: string; title: string; stage: string; last: string | null; done: string[]; drafted: string[]; missing: string[] }[];
  stages: Record<string, number>; want: string[]; projects: number;
};

const change = (p: Pair) => (p.before ? Math.round(((p.now - p.before) / p.before) * 100) : null);

/** The plain-language read of the numbers, built only from what was measured. */
function summary(h: HomeData) {
  const s = h.stats, out: string[] = [], d = s.span_days;
  const reach = change(s.impressions), eng = change(s.engaged);
  if (reach !== null) out.push(`${s.impressions.now.toLocaleString()} people saw your posts in the last ${d} days, ${Math.abs(reach)}% ${reach >= 0 ? "more" : "fewer"} than in the ${d} days before.`);
  if (eng !== null && reach !== null && (eng >= 0) !== (reach >= 0))
    out.push(reach < 0 ? `Yet reactions, comments and reposts rose ${eng}%, so a smaller audience answered more often.`
      : `Reactions, comments and reposts fell ${Math.abs(eng)}%, so the wider audience answered less.`);
  else if (eng !== null) out.push(`Reactions, comments and reposts moved the same way, ${eng >= 0 ? "up" : "down"} ${Math.abs(eng)}%.`);
  const best = h.platforms.find((p) => p.impressions);
  if (best) out.push(`${platformName(best.platform)} brings most of the reach measured so far.`);
  return out.join(" ");
}

const STAGE: Record<string, string> = { "partly live": "Partly Live", live: "Live", drafting: "Writing", research: "Research", idea: "Idea" };

export default function Home() {
  const home = useApi<HomeData>("/api/home");
  const tested = useApi<{ posts: number; headline: { platform: string | null; words: string }[] }>("/api/insights/stats");
  const notes = useNotes();
  const [bestDays, setBestDays] = useState(30);
  const best = useApi<{ days: number; posts: Top[] }>(`/api/home/best?days=${bestDays}`);
  const [me, setMe] = useState("Owner");
  useEffect(() => { api<{ workspace: { owner?: { name?: string } } }>("/api/settings").then((s) => setMe(s.workspace.owner?.name || "Owner")).catch(() => {}); }, []);
  const items = notes.data?.items || [];
  const needs = items.filter((n) => n.kind === "approval" || n.kind === "failed");
  const soon = items.filter((n) => n.kind === "upcoming");
  const comments = items.filter((n) => n.kind === "comment").slice(0, 4);
  const h = home.data;
  const hour = new Date().getHours();
  const greeting = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  const measured = h?.platforms.filter((p) => p.read) || [];
  const unmeasured = h?.platforms.filter((p) => !p.read && p.posts) || [];
  const card = "rounded-xl border border-line bg-white";

  return (
    <>
      <header className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[26px] font-semibold tracking-tight">{greeting}</h1>
          <p className="mt-1 text-sm text-ink-muted">
            {new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}.{" "}
            {needs.length ? `${needs.length} thing${needs.length > 1 ? "s" : ""} wait${needs.length > 1 ? "" : "s"} on you.` : "Nothing waits on you."}
          </p>
        </div>
        <Link href="/studio/brainstorm" className="inline-flex items-center gap-1.5 rounded-full border border-line bg-white px-3.5 py-1.5 text-sm font-medium hover:border-ink-muted">
          <Icon name="brainstorm" size={16} />New Idea
        </Link>
      </header>
      {home.error && <div className="mb-4"><Notice kind="error">{home.error}</Notice></div>}

      {h && (
        <section aria-label={`Last ${h.stats.span_days} days`} className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatTile label="Posts" now={h.stats.posts.now} before={h.stats.posts.before} span={h.stats.span_days} />
          <StatTile label="Impressions" now={h.stats.impressions.now} before={h.stats.impressions.before} span={h.stats.span_days} />
          <StatTile label="Engagement" hint="Reactions, comments and reposts" now={h.stats.engaged.now} before={h.stats.engaged.before} span={h.stats.span_days} />
          <StatTile label="Comments" now={h.stats.comments.now} before={h.stats.comments.before} span={h.stats.span_days} />
        </section>
      )}
      {h && (
        <p className="mt-3 max-w-3xl text-[14.5px] leading-relaxed text-ink-soft">
          {summary(h)} <Link href="/studio/insights" className="font-medium text-sea-dark hover:underline">Open Insights</Link>
        </p>
      )}

      <div className="mt-8 grid gap-6 xl:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-6">
          <section aria-labelledby="needs" className={card}>
            <div className="flex items-center justify-between border-b border-line px-5 py-3">
              <h2 id="needs" className="text-[16px] font-semibold">To Do</h2>
              <Link href="/studio/approvals" className="text-[13px] text-sea-dark hover:underline">Approvals</Link>
            </div>
            <div className="divide-y divide-line px-5">
              {!notes.data && <p className="py-4 text-sm text-ink-muted">Loading</p>}
              {notes.data && !needs.length && (
                <p className="py-5 text-sm text-ink-muted">No post waits for approval and nothing failed. <Link href="/studio/compose" className="text-sea-dark hover:underline">Write a post</Link> or <Link href="/studio/projects" className="text-sea-dark hover:underline">finish a project</Link>.</p>
              )}
              {needs.map((n) => <NoteRow key={n.id} n={n} me={me} onDone={() => { notes.reload(); home.reload(); }} />)}
            </div>
            {soon.length > 0 && (
              <div className="border-t border-line bg-paper/50 px-5 py-3">
                <p className="mb-1.5 text-[13px] font-medium text-ink-soft">Next 24 Hours</p>
                <ul className="space-y-1.5">
                  {soon.map((n) => (
                    <li key={n.id} className="flex items-center gap-2 text-sm">
                      {n.platform && <PlatformLogo platform={n.platform} size={16} />}
                      <span className="shrink-0 tabular-nums text-ink-muted">{ago(n.when)}</span>
                      <span className="truncate">{n.detail}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>

          {h && (
            <section aria-labelledby="cadence" className={`${card} px-5 py-4`}>
              <h2 id="cadence" className="text-[16px] font-semibold">Weekly Posts</h2>
              <p className="mb-3 text-[13px] text-ink-muted">Every post that went live in the last {h.weeks.length} weeks, by platform.</p>
              <PostsPerWeek weeks={h.weeks} />
            </section>
          )}
          {h && (
            <section aria-labelledby="reach" className={`${card} px-5 py-4`}>
              <h2 id="reach" className="text-[16px] font-semibold">Weekly Impressions</h2>
              <p className="text-[13px] text-ink-muted">
                For the posts published that week, as last read from the platforms.
                {unmeasured.length ? ` ${unmeasured.map((p) => platformName(p.platform)).join(", ")}: no numbers read yet.` : ""}
              </p>
              <WeeklyLine weeks={h.weeks.map((w) => ({ week: w.week, value: w.impressions }))} label="Impressions" />
            </section>
          )}
          {tested.data && tested.data.posts > 0 && (
            <section aria-labelledby="tested" className={`${card} px-5 py-4`}>
              <div className="flex items-start justify-between gap-3">
                <h2 id="tested" className="text-[16px] font-semibold">Statistics</h2>
                <Link href="/studio/insights?tab=Statistics" className="text-[13px] font-medium text-sea-dark hover:underline">Open</Link>
              </div>
              {tested.data.headline.length ? (
                <ul className="mt-2 space-y-1.5 text-sm">{tested.data.headline.slice(0, 4).map((x, i) => (
                  <li key={i} className="flex items-start gap-2">{x.platform && <PlatformLogo platform={x.platform} size={16} className="mt-0.5" />}<span>{x.words}</span></li>))}</ul>
              ) : <p className="mt-1 text-sm text-ink-soft">No trend or difference clears its test yet, from {tested.data.posts} posts with numbers.</p>}
            </section>
          )}
        </div>

        <div className="min-w-0 space-y-6">
          {h && (
            <section aria-labelledby="todo" className={card}>
              <div className="flex items-center justify-between border-b border-line px-5 py-3">
                <h2 id="todo" className="text-[16px] font-semibold">Pending Projects</h2>
                <Link href="/studio/projects" className="text-[13px] text-sea-dark hover:underline">All Projects ({h.projects})</Link>
              </div>
              <ul className="divide-y divide-line">
                {h.todo.map((t) => {
                  const left = h.want.filter((p) => !t.done.includes(p));
                  return (
                    <li key={t.slug}>
                      <Link href={`/studio/project?slug=${encodeURIComponent(t.slug)}`} className="block px-5 py-3 hover:bg-paper/60">
                        <span className="flex items-start justify-between gap-3">
                          <span className="line-clamp-2 text-sm font-medium text-ink">{t.title || t.slug}</span>
                          <span className="shrink-0 rounded-full bg-line/60 px-2 py-0.5 text-[11px] font-medium text-ink-soft">{STAGE[t.stage] || t.stage}</span>
                        </span>
                        <span className="mt-2 flex flex-wrap items-center gap-1.5">
                          {h.want.map((p) => {
                            const st = t.done.includes(p) ? "live" : t.drafted.includes(p) ? "drafted" : "missing";
                            return (
                              <span key={p} title={`${platformName(p)}: ${st === "live" ? "live" : st === "drafted" ? "written, not live yet" : "not started"}`}
                                className={`relative ${st === "missing" ? "opacity-25 grayscale" : ""}`}>
                                <PlatformLogo platform={p} size={18} />
                                {st === "drafted" && <span className="absolute -bottom-0.5 -right-0.5 h-2 w-2 rounded-full border border-white bg-signal-wait" />}
                              </span>
                            );
                          })}
                          <span className="ml-1 text-xs text-ink-muted">{left.length ? `${left.length} to go` : "On all platforms"}</span>
                        </span>
                      </Link>
                    </li>
                  );
                })}
                {!h.todo.length && <li className="px-5 py-4 text-sm text-ink-muted">All projects are on all the platforms they need.</li>}
              </ul>
              <p className="border-t border-line px-5 py-2.5 text-xs text-ink-muted">Faded logo: not started. Amber dot: written, not live yet.</p>
            </section>
          )}

          <section aria-labelledby="comments" className={card}>
            <div className="flex items-center justify-between border-b border-line px-5 py-3">
              <h2 id="comments" className="text-[16px] font-semibold">New Comments</h2>
              <Link href="/studio/comments" className="text-[13px] text-sea-dark hover:underline">Reply</Link>
            </div>
            <ul className="divide-y divide-line">
              {comments.map((n) => (
                <li key={n.id}>
                  <Link href={n.href || "/studio/comments"} className="flex gap-3 px-5 py-3 hover:bg-paper/60">
                    {n.platform && <PlatformLogo platform={n.platform} size={22} />}
                    <span className="min-w-0">
                      <span className="block text-sm text-ink">{n.title}</span>
                      <span className="block truncate text-xs text-ink-muted">on {n.detail}</span>
                    </span>
                  </Link>
                </li>
              ))}
              {notes.data && !comments.length && <li className="px-5 py-4 text-sm text-ink-muted">No unread comments. Press Update at the top to check the platforms.</li>}
            </ul>
          </section>

          {h && measured.length > 0 && (
            <section aria-labelledby="where" className={`${card} px-5 py-4`}>
              <h2 id="where" className="text-[16px] font-semibold">Sources</h2>
              <p className="mb-3 text-[13px] text-ink-muted">Every post read so far, all time.</p>
              <PlatformBars unit="impressions" rows={[
                ...measured.map((p) => ({ platform: p.platform, value: p.impressions })),
                ...unmeasured.map((p) => ({ platform: p.platform, value: 0, note: `${p.posts} posts, no numbers read yet` })),
              ]} />
            </section>
          )}

          <section aria-labelledby="top" className={card}>
            <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-3">
              <h2 id="top" className="text-[16px] font-semibold">Best Performing</h2>
              <select aria-label="Period" value={bestDays} onChange={(e) => setBestDays(Number(e.target.value))}
                className="rounded-md border border-line bg-white px-2 py-1 text-[13px] text-ink">
                {PERIODS.map(([d, l]) => <option key={d} value={d}>{l}</option>)}
              </select>
            </div>
            <ol className="divide-y divide-line">
              {(best.data?.posts || []).slice(0, 3).map((t) => (
                <li key={t.url} className="flex gap-3 px-5 py-3">
                  <PlatformLogo platform={t.platform} size={20} />
                  <span className="min-w-0 flex-1">
                    <a href={t.url} target="_blank" rel="noreferrer" className="line-clamp-2 text-sm text-ink hover:text-sea-dark">{t.title}</a>
                    <span className="text-xs tabular-nums text-ink-muted">{t.impressions.toLocaleString()} impressions, {t.reactions || 0} reactions, {t.comments || 0} comments</span>
                  </span>
                </li>
              ))}
              {best.data && !best.data.posts.length && <li className="px-5 py-4 text-sm text-ink-muted">No post with impressions in this period.</li>}
            </ol>
          </section>
        </div>
      </div>
      <div aria-hidden className="h-16" />{/* room for the Chief button */}
      <ChiefChat />
    </>
  );
}
