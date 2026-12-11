"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { api, Entry, FileProject, filesLink, LivePost } from "@/studio/api";
import FilterMenu, { FilterValue, passes } from "@/studio/FilterMenu";
import PlatformLogo from "@/studio/PlatformLogo";
import { Button, PageHeader, platformName, StatusPill, useApi } from "@/studio/ui";

// what a calendar item is, in the words the chips and the filter use
const stateOf = (x: Item) => x.kind === "live" ? "live" : x.e.status === "planned" ? "approval" : x.e.status === "failed" ? "failed" : "approved";
const STATE_LABEL: Record<string, string> = { live: "Live", approval: "Needs your approval", approved: "Approved, going out", failed: "Failed" };

type View = "month" | "fortnight";
type Item =
  | { kind: "queued"; at: Date; platform: string; e: Entry }
  | { kind: "live"; at: Date; platform: string; p: LivePost };

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const monday = (d: Date) => { const x = new Date(d); x.setHours(0, 0, 0, 0); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x; };
const time = (d: Date) => d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
// Imported posts carry only a date, stored as midnight UTC: they are placed on that date and shown without a time.
const dateOnly = (iso: string) => /T00:00:00(\.0+)?(\+00:00|Z)$/.test(iso);
const dayOf = (iso: string) => (dateOnly(iso) ? new Date(`${iso.slice(0, 10)}T12:00:00`) : new Date(iso));
const keyOf = (x: Item) => x.kind + (x.kind === "live" ? x.p.id : x.e.id);

// Queued posts and what already went live, by day, Monday first.
export default function Calendar() {
  const [view, setView] = useState<View>("month");
  const [anchor, setAnchor] = useState(() => { const d = new Date(); d.setHours(0, 0, 0, 0); return d; });
  const [filter, setFilter] = useState<FilterValue>({});
  const [me, setMe] = useState("Owner");
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => { api<{ workspace: { owner?: { name?: string } } }>("/api/settings").then((s) => setMe(s.workspace.owner?.name || "Owner")).catch(() => {}); }, []);
  const [picked, setPicked] = useState<string | null>(null);

  useEffect(() => { const v = localStorage.getItem("cf.calendar.view"); if (v === "month" || v === "fortnight") setView(v); }, []);
  const pickView = (v: View) => { setView(v); localStorage.setItem("cf.calendar.view", v); };

  // The grid: whole weeks covering the month, or two weeks from this Monday.
  const days = useMemo(() => {
    const first = view === "month" ? monday(new Date(anchor.getFullYear(), anchor.getMonth(), 1)) : monday(anchor);
    const last = new Date(anchor.getFullYear(), anchor.getMonth() + 1, 0);
    const n = view === "month" ? Math.ceil((Math.round((last.getTime() - first.getTime()) / 864e5) + 1) / 7) * 7 : 14;
    return Array.from({ length: n }, (_, i) => { const d = new Date(first); d.setDate(d.getDate() + i); return d; });
  }, [view, anchor]);
  const end = useMemo(() => { const e = new Date(days[days.length - 1]); e.setDate(e.getDate() + 1); return e; }, [days]);

  const queued = useApi<Entry[]>("/api/schedule");
  const live = useApi<LivePost[]>(`/api/calendar?start=${ymd(days[0])}&end=${ymd(end)}`);
  const projects = useApi<Record<string, FileProject>>("/api/files/projects");

  const items = useMemo(() => {
    const out: Item[] = [];
    (queued.data || []).filter((e) => e.status !== "cancelled" && e.status !== "published")
      .forEach((e) => out.push({ kind: "queued", at: new Date(e.scheduled_for), platform: e.platform, e }));
    (live.data || []).forEach((p) => {
      const title = p.title || (p.topic && projects.data?.[p.topic]?.title) || null;
      out.push({ kind: "live", at: dayOf(p.at), platform: p.platform, p: { ...p, title } });
    });
    return out.filter((x) => passes(filter, "platform", x.platform) && passes(filter, "state", stateOf(x))).sort((a, b) => a.at.getTime() - b.at.getTime());
  }, [queued.data, live.data, projects.data, filter]);
  const decide = async (e: Entry, what: "approve" | "reject") => {
    setBusy(e.id + what);
    try { await api(`/api/schedule/${e.id}/${what}`, { method: "POST", body: JSON.stringify({ by: `${me} (Studio)` }) }); queued.reload(); }
    finally { setBusy(null); }
  };

  const byDay = useMemo(() => {
    const m: Record<string, Item[]> = {};
    items.forEach((x) => { (m[ymd(x.at)] ||= []).push(x); });
    return m;
  }, [items]);

  const platforms = useMemo(() => {
    const s = new Set<string>();
    (queued.data || []).forEach((e) => s.add(e.platform));
    (live.data || []).forEach((p) => s.add(p.platform));
    return Array.from(s).sort((a, b) => platformName(a).localeCompare(platformName(b)));
  }, [queued.data, live.data]);

  const today = ymd(new Date());
  const step = (n: number) => {
    const d = new Date(anchor);
    if (view === "month") { d.setDate(1); d.setMonth(d.getMonth() + n); } else d.setDate(d.getDate() + 14 * n);
    setAnchor(d); setPicked(null);
  };
  const now = new Date();
  const isNow = view === "month"
    ? anchor.getMonth() === now.getMonth() && anchor.getFullYear() === now.getFullYear()
    : ymd(monday(anchor)) === ymd(monday(now));
  const heading = view === "month"
    ? anchor.toLocaleDateString(undefined, { month: "long", year: "numeric" })
    : `${days[0].toLocaleDateString(undefined, { day: "numeric", month: "short" })} to ${days[13].toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`;
  const shown = items.filter((x) => x.at >= days[0] && x.at < end && (view !== "month" || x.at.getMonth() === anchor.getMonth()));
  const nLive = shown.filter((x) => x.kind === "live").length;
  const dayItems = picked ? byDay[picked] || [] : [];

  return (
    <>
      <PageHeader title="Calendar" lead="What went out, what is approved to go out and what still needs your approval, across all platforms." />

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-1">
          <Button variant="quiet" onClick={() => step(-1)} aria-label={view === "month" ? "Previous month" : "Previous two weeks"}>Earlier</Button>
          <Button variant="quiet" onClick={() => { const d = new Date(); d.setHours(0, 0, 0, 0); setAnchor(d); setPicked(null); }} disabled={isNow}>Today</Button>
          <Button variant="quiet" onClick={() => step(1)} aria-label={view === "month" ? "Next month" : "Next two weeks"}>Later</Button>
        </div>
        <h2 className="ml-1 text-lg font-semibold text-ink" aria-live="polite">{heading}</h2>
        <span className="text-sm text-ink-muted">
          {live.loading && !live.data ? "loading" : `${nLive} live, ${shown.length - nLive} planned`}
        </span>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <FilterMenu value={filter} onChange={setFilter} groups={[
            { id: "state", label: "Status", options: Object.keys(STATE_LABEL).map((k) => ({ value: k, label: STATE_LABEL[k] })) },
            { id: "platform", label: "Platform", options: platforms.map((p) => ({ value: p, label: platformName(p), icon: <PlatformLogo platform={p} size={16} /> })) },
          ]} />
          <div className="flex rounded border border-line bg-white p-0.5" role="group" aria-label="View">
            {(["month", "fortnight"] as View[]).map((v) => (
              <button key={v} onClick={() => pickView(v)} aria-pressed={view === v}
                className={`rounded px-2.5 py-1 text-sm ${view === v ? "bg-sea text-white" : "text-ink-soft hover:bg-paper"}`}>
                {v === "month" ? "Month" : "Two weeks"}
              </button>
            ))}
          </div>
        </div>
      </div>

      <p className="mb-2 hidden flex-wrap gap-4 text-xs text-ink-muted md:flex">
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-signal-live/25" aria-hidden />live (click to open it)</span>
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm border border-sea bg-white" aria-hidden />approved, going out</span>
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm border border-dashed border-signal-wait bg-signal-wait/10" aria-hidden />needs your approval</span>
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm border border-signal-fail bg-signal-fail/10" aria-hidden />failed</span>
        <span>Pick a day to see everything on it.</span>
      </p>

      {/* phones: a list of the days that have posts, instead of a grid too wide to read */}
      <div className="md:hidden">
        {days.filter((d) => (view !== "month" || d.getMonth() === anchor.getMonth()) && (byDay[ymd(d)] || []).length).map((d) => (
          <section key={ymd(d)} className="mb-3 rounded-lg border border-line bg-white">
            <h3 className={`border-b border-line px-3 py-1.5 text-sm font-semibold ${ymd(d) === today ? "text-sea-dark" : "text-ink"}`}>
              {d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}
            </h3>
            <ul className="space-y-1 p-2">{(byDay[ymd(d)] || []).map((x) => <Chip key={keyOf(x)} x={x} />)}</ul>
          </section>
        ))}
        {!shown.length && !live.loading && <p className="text-sm text-ink-muted">Nothing went out or is queued in this {view === "month" ? "month" : "fortnight"}.</p>}
      </div>

      <div className="hidden flex-col gap-4 md:flex xl:flex-row xl:items-start">
        <div className="min-w-0 flex-1 overflow-x-auto">
          <div className="grid min-w-[700px] grid-cols-7 gap-px overflow-hidden rounded-lg border border-line bg-line">
            {DAYS.map((d) => <div key={d} className="bg-paper px-2 py-1.5 text-xs font-medium text-ink-muted">{d}</div>)}
            {days.map((d) => {
              const k = ymd(d);
              const list = byDay[k] || [];
              const out = view === "month" && d.getMonth() !== anchor.getMonth();
              const max = view === "month" ? 3 : 6;
              return (
                <div key={k} className={`relative p-1.5 ${view === "month" ? "min-h-28" : "min-h-36"} ${out ? "bg-paper" : "bg-white"} ${picked === k ? "ring-2 ring-inset ring-sea" : ""}`}>
                  <button onClick={() => setPicked(picked === k ? null : k)} aria-pressed={picked === k}
                    aria-label={`${d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}, ${list.length} posts`}
                    className="absolute inset-0 hover:bg-sea/5" />
                  <p className={`pointer-events-none relative text-xs tabular-nums ${k === today ? "font-semibold" : ""} ${out ? "text-ink-muted/70" : "text-ink-muted"}`}>
                    {k === today ? <span className="rounded bg-sea px-1 text-white">{d.getDate()}</span> : d.getDate()}
                    {d.getDate() === 1 && <span className="ml-1">{d.toLocaleDateString(undefined, { month: "short" })}</span>}
                  </p>
                  <ul className="relative mt-1 space-y-0.5">
                    {list.slice(0, max).map((x) => <Chip key={keyOf(x)} x={x} />)}
                    {list.length > max && (
                      <li><button onClick={() => setPicked(k)} className="px-1 text-[11px] font-medium text-sea-dark hover:underline">{list.length - max} more</button></li>
                    )}
                  </ul>
                </div>
              );
            })}
          </div>
        </div>

        {picked && (
          <aside className="w-full shrink-0 rounded-lg border border-line bg-white xl:w-80" aria-label="Posts on the chosen day">
            <div className="flex items-center justify-between border-b border-line px-3 py-2">
              <h3 className="text-sm font-semibold text-ink">
                {new Date(`${picked}T12:00:00`).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}
              </h3>
              <button onClick={() => setPicked(null)} className="text-xs text-ink-muted hover:text-ink">Close</button>
            </div>
            {dayItems.length === 0 ? (
              <p className="px-3 py-4 text-sm text-ink-muted">
                Nothing went out or is queued on this day. <Link href="/studio/compose" className="text-sea-dark underline">Write a post</Link>
              </p>
            ) : (
              <ul className="max-h-[70vh] divide-y divide-line overflow-y-auto">
                {dayItems.map((x) => (
                  <li key={keyOf(x)} className="px-3 py-2.5 text-sm">
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1.5 font-medium text-ink"><PlatformLogo platform={x.platform} size={16} />{platformName(x.platform)}</span>
                      <StatusPill status={x.kind === "live" ? "published" : x.e.status} />
                    </div>
                    {x.kind === "live" ? (
                      <>
                        <p className="mt-0.5 line-clamp-2 text-ink-soft">{x.p.title || x.p.topic || "Untitled"}</p>
                        <p className="mt-1 flex flex-wrap gap-3 text-xs">
                          {!dateOnly(x.p.at) && <span className="text-ink-muted">{time(x.at)}</span>}
                          <a href={x.p.url} target="_blank" rel="noreferrer" className="text-sea-dark hover:underline">Open on {platformName(x.platform)}</a>
                          {x.p.path && <Link href={filesLink(x.p.path)} className="text-sea-dark hover:underline">Edit the file</Link>}
                          {x.p.topic && <Link href={`/studio/project?slug=${encodeURIComponent(x.p.topic)}`} className="text-sea-dark hover:underline">Project</Link>}
                        </p>
                      </>
                    ) : (
                      <>
                        <p className="mt-0.5 line-clamp-3 text-ink-soft">{x.e.text || "No text yet"}</p>
                        <p className="mt-1 flex flex-wrap gap-3 text-xs">
                          <span className="text-ink-muted">{time(x.at)}</span>
                          {x.e.topic && <Link href={`/studio/project?slug=${encodeURIComponent(x.e.topic)}`} className="text-sea-dark hover:underline">Project</Link>}
                          <Link href="/studio/approvals" className="text-sea-dark hover:underline">Review in full</Link>
                        </p>
                        {x.e.error && <p className="mt-1 text-xs text-signal-fail">{x.e.error}</p>}
                        {x.e.status === "planned" && (
                          <p className="mt-2 flex gap-2">
                            <button onClick={() => decide(x.e, "approve")} disabled={!!busy} className="rounded-md bg-sea px-3 py-1 text-[13px] font-medium text-white hover:bg-sea-dark disabled:opacity-60">{busy === x.e.id + "approve" ? "Approving" : "Approve"}</button>
                            <button onClick={() => decide(x.e, "reject")} disabled={!!busy} className="rounded-md border border-line px-3 py-1 text-[13px] font-medium hover:border-ink-muted disabled:opacity-60">{busy === x.e.id + "reject" ? "Rejecting" : "Reject"}</button>
                          </p>
                        )}
                      </>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </aside>
        )}
      </div>
      {(queued.error || live.error) && <p className="mt-3 text-sm text-signal-fail">Could not load the calendar: {queued.error || live.error}</p>}
    </>
  );
}

function Chip({ x }: { x: Item }) {
  const label = x.kind === "live" ? x.p.title || x.p.topic || "" : x.e.text || "";
  const st = stateOf(x);
  const cls = `flex w-full items-center gap-1 truncate rounded px-1 py-0.5 text-left text-[11.5px] leading-tight ${
    st === "live" ? "bg-signal-live/10 hover:bg-signal-live/20" : st === "approval" ? "border border-dashed border-signal-wait bg-signal-wait/10 hover:bg-signal-wait/20"
    : st === "failed" ? "border border-signal-fail/60 bg-signal-fail/5 hover:bg-signal-fail/10" : "border border-sea/40 bg-white hover:bg-sea-tint"}`;
  const inner = (
    <>
      <PlatformLogo platform={x.platform} size={13} />
      {x.kind !== "live" && <span className="shrink-0 font-medium tabular-nums">{time(x.at)}</span>}
      <span className="truncate text-ink-soft">{label}</span>
    </>
  );
  const title = `${platformName(x.platform)}, ${STATE_LABEL[st]}${x.kind !== "live" ? `, ${time(x.at)}` : ""}: ${label}`;
  return (
    <li>
      {x.kind === "live"
        ? <a href={x.p.url} target="_blank" rel="noreferrer" title={title} className={cls}>{inner}</a>
        : <Link href="/studio/approvals" title={title} className={cls}>{inner}</Link>}
    </li>
  );
}
