"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AuditRow, filesLink, Run } from "@/studio/api";
import LiveActivity from "@/studio/LiveActivity";
import FilterMenu, { FilterGroup, FilterValue, passes } from "@/studio/FilterMenu";
import { runLabel, secs } from "@/studio/RunTrack";
import { actionName, actorName, fmtDate, Notice, PageHeader, platformName, useApi } from "@/studio/ui";

/** Tick-box groups with counts, from the values present in the rows. */
function groupOf<T>(id: string, label: string, rows: T[], key: (r: T) => string, name: (v: string) => string = (v) => v): FilterGroup {
  const n: Record<string, number> = {};
  rows.forEach((r) => { const k = key(r); n[k] = (n[k] || 0) + 1; });
  return { id, label, options: Object.keys(n).sort((a, b) => n[b] - n[a]).map((v) => ({ value: v, label: name(v), count: n[v] })) };
}
const runKind = (r: Run) => (r.trigger === "rehearsal" ? "rehearsal" : "publish");

/** The detail of a log row as short "key: value" pairs instead of raw JSON. */
function detailText(a: AuditRow): string {
  if (a.note) return a.note;
  if (!a.after || typeof a.after !== "object") return "";
  return Object.entries(a.after as Record<string, unknown>)
    .map(([k, v]) => `${k.replace(/_/g, " ")}: ${Array.isArray(v) ? v.join(", ") : typeof v === "object" && v ? JSON.stringify(v) : String(v)}`)
    .join("; ");
}

export default function Activity() {
  const audit = useApi<AuditRow[]>("/api/audit?limit=200");
  const runs = useApi<Run[]>("/api/runs?limit=30");
  const working = (runs.data || []).some((r) => r.status === "running");
  const [rf, setRf] = useState<FilterValue>({});
  const [lf, setLf] = useState<FilterValue>({});
  const allRuns = runs.data || [];
  const runGroups = [
    groupOf("platform", "Platform", allRuns, (r) => r.platform || "", platformName),
    groupOf("kind", "Kind", allRuns, runKind, (v) => (v === "rehearsal" ? "Rehearsal" : "Publishing")),
    groupOf("result", "Result", allRuns, (r) => r.status, (v) => (runLabel as Record<string, string>)[v] || v),
  ];
  const shownRuns = allRuns.filter((r) => passes(rf, "platform", r.platform || "") && passes(rf, "kind", runKind(r)) && passes(rf, "result", r.status));
  const allLog = audit.data || [];
  const logGroups = [
    groupOf("who", "Who", allLog, (a) => actorName(a.actor)),
    groupOf("what", "What", allLog, (a) => a.action, actionName),
  ];
  const shownLog = allLog.filter((a) => passes(lf, "who", actorName(a.actor)) && passes(lf, "what", a.action));
  useEffect(() => {
    if (!working) return;
    const t = setInterval(() => { runs.reload(); audit.reload(); }, 2000);
    return () => clearInterval(t);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [working]);

  return (
    <>
      <PageHeader title="Logs" lead="What runs right now, when Farocast acts next on its own, every publish run step by step, and everything the agents and you did." />
      {(audit.error || runs.error) && <Notice kind="error">{audit.error || runs.error}</Notice>}

      <LiveActivity />

      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-[15px] font-semibold">Publish runs</h2>
        <FilterMenu groups={runGroups} value={rf} onChange={setRf} results={shownRuns.length} noun="runs" align="right" />
      </div>
      {runs.data?.length === 0 && <p className="mb-8 text-sm text-ink-muted">No runs yet. A run starts when you approve a post or press Rehearse.</p>}
      {!!runs.data?.length && (
        <div className="mb-10 overflow-x-auto rounded-lg border border-line bg-white">
          <table className="w-full text-sm">
            <thead className="border-b border-line text-left text-xs text-ink-muted">
              <tr><th className="px-4 py-2 font-medium">Started</th><th className="px-3 py-2 font-medium">Platform</th><th className="px-3 py-2 font-medium">Kind</th>
                <th className="px-3 py-2 font-medium">Result</th><th className="px-3 py-2 font-medium">Where</th><th className="px-3 py-2 text-right font-medium">Time</th><th className="px-3 py-2" /></tr>
            </thead>
            <tbody className="divide-y divide-line/70">
              {shownRuns.length === 0 && <tr><td colSpan={7} className="px-4 py-3 text-ink-muted">No runs match the filter among the last 30.</td></tr>}
              {shownRuns.map((r) => {
                const stop = r.steps.find((s) => s.status === "failed");
                const ms = r.ended_at ? new Date(r.ended_at).getTime() - new Date(r.started_at).getTime() : undefined;
                return (
                  <tr key={r.id} className="align-top">
                    <td className="whitespace-nowrap px-4 py-2 tabular-nums text-ink-muted">{fmtDate(r.started_at, true)}</td>
                    <td className="px-3 py-2">{platformName(r.platform || "")}</td>
                    <td className="px-3 py-2 text-ink-soft">{r.trigger === "rehearsal" ? "Rehearsal" : `Publish (${r.trigger})`}</td>
                    <td className={`px-3 py-2 font-medium ${r.status === "ok" ? "text-signal-live" : r.status === "running" ? "text-sea" : "text-signal-fail"}`}>{runLabel[r.status]}</td>
                    <td className="max-w-sm px-3 py-2 text-ink-soft">{r.status === "running" ? r.current_step : stop ? <><span className="font-medium">{stop.name}:</span> <span className="line-clamp-2">{stop.detail}</span></> : r.error || ""}</td>
                    <td className="px-3 py-2 text-right tabular-nums text-ink-muted">{secs(ms)}</td>
                    <td className="px-3 py-2"><Link href={`/studio/run?id=${encodeURIComponent(r.id)}`} className="text-sea hover:underline">Details</Link></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-[15px] font-semibold">Activity log</h2>
        <FilterMenu groups={logGroups} value={lf} onChange={setLf} results={shownLog.length} noun="entries" align="right" />
      </div>
      <div className="overflow-x-auto rounded-lg border border-line bg-white">
        <table className="w-full text-sm">
          <thead className="border-b border-line text-left text-xs text-ink-muted">
            <tr><th className="px-4 py-2 font-medium">When</th><th className="px-3 py-2 font-medium">Who</th><th className="px-3 py-2 font-medium">What</th><th className="px-3 py-2 font-medium">Detail</th></tr>
          </thead>
          <tbody className="divide-y divide-line/70">
            {shownLog.map((a, i) => (
              <tr key={i} className="align-top">
                <td className="whitespace-nowrap px-4 py-2 tabular-nums text-ink-muted">{fmtDate(a.at, true)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-ink-soft">{actorName(a.actor)}</td>
                <td className="px-3 py-2">{actionName(a.action)}
                  {a.entity === "file" && a.entity_id && a.action !== "file_trashed"
                    ? <Link href={filesLink(a.entity_id)} className="block text-xs text-sea hover:underline">{a.entity_id}</Link>
                    : a.entity_id && a.entity === "topic" ? <Link href={`/studio/project?slug=${encodeURIComponent(a.entity_id)}`} className="block text-xs text-sea hover:underline">{a.entity_id}</Link> : null}
                </td>
                <td className="max-w-md px-3 py-2 text-xs text-ink-muted"><span className="line-clamp-2 break-words" title={detailText(a)}>{detailText(a)}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
