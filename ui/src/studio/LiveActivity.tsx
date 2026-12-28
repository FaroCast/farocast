"use client";

import { useEffect, useState } from "react";
import { api } from "./api";
import { everyWhileVisible } from "./poll";
import { ActivityNow } from "./TopBar";
import { fmtDate } from "./ui";

type Event = { at: string; level: "debug" | "info" | "warn" | "error"; source: string; kind: string; title: string; detail?: string };

const SOURCE: Record<string, string> = { scheduler: "On its own", publish: "Publish run", browser: "Browser", studio: "You, in Studio" };
const NEXT: Record<string, string> = { library_audit: "Next project audit", metrics_and_comments: "Next check of numbers and comments" };
const tone = (l: Event["level"]) => (l === "error" ? "text-signal-fail font-medium" : l === "warn" ? "text-signal-wait" : l === "debug" ? "text-ink-muted" : "text-ink");

/** What Farocast is doing right now, when it acts next on its own, and the activity log with every browser task.
 *  Reads /api/activity/now every 3 s and the log every 5 s. The same log is in $FAROCAST_HOME/logs/activity.jsonl
 *  (core/cf-activity -f in a terminal). */
export default function LiveActivity() {
  const [now, setNow] = useState<ActivityNow | null>(null);
  const [events, setEvents] = useState<Event[]>([]);
  const [verbose, setVerbose] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    const a = () => api<ActivityNow>("/api/activity/now").then((d) => { setNow(d); setErr(null); }).catch((e) => setErr((e as Error).message));
    const b = () => api<Event[]>(`/api/activity?limit=150&level=${verbose ? "debug" : "info"}`).then(setEvents).catch(() => {});
    a(); b();
    const s1 = everyWhileVisible(a, 3000), s2 = everyWhileVisible(b, 5000);
    return () => { s1(); s2(); };
  }, [verbose]);

  const w = now?.worker;
  const busy = !!(now && (now.job || w?.task || now.publish_runs.length));
  return (
    <section className="mb-10">
      <h2 className="mb-2 text-[15px] font-semibold">Right now</h2>
      {err && <p className="mb-3 text-sm text-signal-fail">The Studio API did not answer: {err}</p>}
      {now && (
        <div className={`mb-6 rounded-lg border p-4 text-sm ${busy ? "border-sea bg-sea-tint" : "border-line bg-white"}`}>
          {now.publish_runs.map((r) => (
            <p key={r.id} className={r.trigger === "rehearsal" ? "text-sea-dark" : "font-semibold text-signal-fail"}>
              {r.trigger === "rehearsal" ? "Rehearsal" : "LIVE publish"} on {r.platform}, step: {r.step || "starting"}
            </p>
          ))}
          <p>Studio: {now.job ? <span className="font-medium">{now.job} (since {fmtDate(now.job_started, true)})</span> : "idle"}</p>
          <p>Browser: {!w?.reachable ? <span className="text-signal-fail">worker not reachable</span>
            : w.task ? <span className="font-medium">{w.task} (since {fmtDate(w.started || null, true)})</span> : "idle"}</p>
          {!!w?.lines?.length && w.task && (
            <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-white/70 p-2 text-xs text-ink-soft">{w.lines.slice(-8).join("\n")}</pre>
          )}
          <div className="mt-3 border-t border-line/70 pt-2 text-xs text-ink-muted">
            {Object.entries(now.next).filter(([k]) => NEXT[k]).map(([k, v]) => (
              <p key={k}>{NEXT[k]}: {v ? fmtDate(String(v), true) : "turned off"}</p>
            ))}
            <p>Approved posts go out on their own when their time comes: {now.next.auto_publish === false ? "no" : "yes"}</p>
            <p>Log file: <code>{now.log_file}</code></p>
          </div>
        </div>
      )}

      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-[15px] font-semibold">What ran</h2>
        <label className="flex items-center gap-2 text-sm text-ink-soft">
          <input type="checkbox" checked={verbose} onChange={(e) => setVerbose(e.target.checked)} /> Show every line from the browser
        </label>
      </div>
      <div className="max-h-[28rem] overflow-auto rounded-lg border border-line bg-white">
        <table className="w-full text-sm">
          <tbody className="divide-y divide-line/70">
            {events.length === 0 && <tr><td className="px-4 py-3 text-ink-muted">Nothing logged yet.</td></tr>}
            {events.map((e, i) => (
              <tr key={i} className="align-top">
                <td className="whitespace-nowrap px-4 py-1.5 tabular-nums text-ink-muted">{fmtDate(e.at, true)}</td>
                <td className="whitespace-nowrap px-3 py-1.5 text-ink-soft">{SOURCE[e.source] || e.source}</td>
                <td className={`px-3 py-1.5 ${tone(e.level)}`}>{e.title}
                  {e.detail && <span className="block break-words text-xs text-ink-muted">{e.detail}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
