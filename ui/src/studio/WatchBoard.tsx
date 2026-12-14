"use client";

import { useEffect, useState } from "react";
import { Entry } from "./api";
import { platformName } from "./ui";
import { byPlatformOrder } from "./charts";

// The day as a watch bill: one lane per platform, 24 hours across, each post placed at its time.
const LANES_DEFAULT = ["substack", "medium", "linkedin_newsletter", "linkedin", "x"];
const DOT: Record<string, string> = {
  posted: "bg-signal-live border-signal-live", published: "bg-signal-live border-signal-live",
  queued: "bg-sea border-sea", planned: "bg-white border-signal-wait", failed: "bg-signal-fail border-signal-fail",
  cancelled: "bg-white border-line",
};

export default function WatchBoard({ entries, day }: { entries: Entry[]; day: Date }) {
  const start = new Date(day); start.setHours(0, 0, 0, 0);
  const end = new Date(start); end.setDate(end.getDate() + 1);
  const today = entries.filter((e) => { const t = new Date(e.scheduled_for); return t >= start && t < end && e.status !== "cancelled"; });
  // other platforms (a LinkedIn page, Bluesky) get a lane on a day they have a post, next to their neighbours
  const lanes = Array.from(new Set([...LANES_DEFAULT, ...today.map((e) => e.platform)])).sort(byPlatformOrder);
  const pct = (d: Date) => ((d.getTime() - start.getTime()) / 86400000) * 100;
  // The time marker is drawn in the browser only (server and browser clocks differ by a few ms), every minute.
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => { setNow(new Date()); const t = setInterval(() => setNow(new Date()), 60000); return () => clearInterval(t); }, []);
  const showNow = !!now && now >= start && now < end;

  return (
    <figure className="rounded-lg border border-line bg-white">
      <figcaption className="flex items-baseline justify-between border-b border-line px-4 py-3">
        <span className="text-[15px] font-semibold">Watch board</span>
        <span className="text-xs text-ink-muted">
          {today.length ? `${today.length} post${today.length > 1 ? "s" : ""} on the board today` : "Nothing on the board today"}
        </span>
      </figcaption>
      <div className="relative px-4 pb-3 pt-2">
        <div className="ml-40 flex justify-between pb-1 text-[11px] tabular-nums text-ink-muted" aria-hidden>
          {[0, 4, 8, 12, 16, 20, 24].map((h) => <span key={h}>{String(h).padStart(2, "0")}:00</span>)}
        </div>
        <ul>
          {lanes.map((lane) => (
            <li key={lane} className="flex h-9 items-center border-t border-line/70 first:border-t-0">
              <span className="w-40 shrink-0 truncate pr-3 text-sm text-ink-soft">{platformName(lane)}</span>
              <div className="relative h-full flex-1">
                {[1, 2, 3, 4, 5].map((k) => <span key={k} className="absolute top-0 h-full w-px bg-line/60" style={{ left: `${(k * 100) / 6}%` }} aria-hidden />)}
                {today.filter((e) => e.platform === lane).map((e) => {
                  const t = new Date(e.scheduled_for);
                  const label = `${platformName(e.platform)} at ${t.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}: ${(e.text || e.topic || "").slice(0, 80)}`;
                  return (
                    <a key={e.id} href={e.live_url || "/studio/approvals"} title={label} aria-label={label}
                      className={`absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-sea ${DOT[e.status] || "bg-white border-ink-muted"}`}
                      style={{ left: `${pct(t)}%` }} />
                  );
                })}
              </div>
            </li>
          ))}
        </ul>
        {showNow && (
          <div className="pointer-events-none absolute bottom-3 top-7 ml-40 left-4 right-4" aria-hidden>
            <div className="absolute top-0 h-full w-0.5 bg-sea" style={{ left: `${pct(now!)}%` }}>
              <span className="absolute -top-1 -translate-x-1/2 whitespace-nowrap rounded bg-sea px-1 text-[10px] font-medium tabular-nums text-white">
                {now!.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false })}
              </span>
            </div>
          </div>
        )}
      </div>
      <div className="flex flex-wrap gap-4 border-t border-line px-4 py-2 text-xs text-ink-muted">
        <span className="flex items-center gap-1.5"><i className="h-2.5 w-2.5 rounded-full border-2 border-signal-live bg-signal-live" />Live</span>
        <span className="flex items-center gap-1.5"><i className="h-2.5 w-2.5 rounded-full border-2 border-sea bg-sea" />Approved, waiting for its time</span>
        <span className="flex items-center gap-1.5"><i className="h-2.5 w-2.5 rounded-full border-2 border-signal-wait bg-white" />Needs your approval</span>
        <span className="flex items-center gap-1.5"><i className="h-2.5 w-2.5 rounded-full border-2 border-signal-fail bg-signal-fail" />Failed</span>
      </div>
    </figure>
  );
}
