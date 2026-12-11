"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api, Entry, Run, screenshotUrl } from "@/studio/api";
import { runLabel, secs } from "@/studio/RunTrack";
import { Button, fmtDate, Notice, PageHeader, platformName, useApi } from "@/studio/ui";

const time = (iso?: string) => (iso ? new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");

export default function RunPage() {
  const params = { id: useSearchParams().get("id") || "" };
  const run = useApi<Run>(`/api/runs/${params.id}`);
  const entry = useApi<Entry[]>(run.data?.entry ? `/api/schedule?id=${run.data.entry}` : null, [run.data?.entry]);
  const [open, setOpen] = useState<Record<number, boolean>>({});
  const [err, setErr] = useState<string | null>(null);
  const r = run.data;
  const e = entry.data?.[0];

  // While the run works, follow it every second; stop once it ends.
  useEffect(() => {
    if (r?.status !== "running") return;
    const t = setInterval(run.reload, 1000);
    return () => clearInterval(t);
  }, [r?.status, run.reload]);

  async function again(kind: "publish" | "rehearse") {
    if (!r?.entry) return;
    setErr(null);
    try {
      const res = await api<{ run: string }>(`/api/schedule/${r.entry}/${kind}`, { method: "POST" });
      window.location.href = `/studio/run?id=${encodeURIComponent(res.run)}`;
    } catch (x) { setErr((x as Error).message); }
  }

  if (run.error) return <Notice kind="error">{run.error}</Notice>;
  if (!r) return <p className="text-sm text-ink-muted">Loading the run...</p>;
  const total = r.ended_at ? new Date(r.ended_at).getTime() - new Date(r.started_at).getTime() : undefined;
  const failedAt = r.steps.findIndex((s) => s.status === "failed");

  return (
    <>
      <PageHeader title={`${platformName(r.platform || "")} ${r.trigger === "rehearsal" ? "rehearsal" : "publish"}`}
        lead={`Started ${fmtDate(r.started_at, true)} by ${r.trigger === "scheduler" ? "the scheduler" : r.trigger === "approval" ? "your approval" : r.trigger === "rehearsal" ? "a rehearsal" : "you"}.`}>
        <Link href="/studio/approvals" className="self-center text-sm text-sea hover:underline">Back to Approvals</Link>
      </PageHeader>

      <div className="mb-6 flex flex-wrap items-center gap-4 rounded-lg border border-line bg-white px-4 py-3">
        <span className={`text-[17px] font-semibold ${r.status === "ok" ? "text-signal-live" : r.status === "running" ? "text-sea" : "text-signal-fail"}`}>
          {runLabel[r.status]}{r.status === "running" && r.current_step ? `: ${r.current_step}` : ""}
        </span>
        {total !== undefined && <span className="text-sm tabular-nums text-ink-muted">in {secs(total)}</span>}
        {typeof r.result?.url === "string" && <a href={r.result.url} target="_blank" rel="noreferrer" className="text-sm text-sea hover:underline">Open the live post</a>}
        <span className="ml-auto flex gap-2">
          {r.status !== "running" && e && e.status !== "posted" && <>
            <Button variant="quiet" onClick={() => again("rehearse")}>Rehearse again</Button>
            {e.approved_by && <Button onClick={() => again("publish")}>Try again</Button>}
          </>}
        </span>
      </div>
      {r.error && <div className="mb-6"><Notice kind="error">{r.error}</Notice></div>}
      {err && <div className="mb-6"><Notice kind="error">{err}</Notice></div>}

      <ol className="space-y-3">
        {r.steps.map((st, i) => {
          const shot = typeof st.data?.screenshot === "string" ? st.data.screenshot : null;
          const show = open[i] ?? (st.status === "running" || i === failedAt);
          return (
            <li key={i} className={`rounded-lg border bg-white ${st.status === "failed" ? "border-signal-fail/40" : st.status === "running" ? "border-sea/50" : "border-line"}`}>
              <button onClick={() => setOpen((o) => ({ ...o, [i]: !show }))} aria-expanded={show}
                className="flex w-full items-start gap-3 px-4 py-3 text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-sea">
                <span aria-hidden className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${st.status === "ok" ? "bg-signal-live" : st.status === "failed" ? "bg-signal-fail" : st.status === "running" ? "animate-pulse bg-sea" : "bg-line"}`} />
                <span className="flex-1">
                  <span className="font-medium">{st.name}</span>
                  {st.detail && <span className={`block text-sm ${st.status === "failed" ? "text-signal-fail" : "text-ink-soft"}`}>{st.detail}</span>}
                </span>
                <span className="text-xs tabular-nums text-ink-muted">{st.status === "running" ? "working" : secs(st.ms)}</span>
              </button>
              {show && (
                <div className="border-t border-line px-4 py-3">
                  {st.log && st.log.length > 0 ? (
                    <ol className="space-y-1 font-mono text-[12.5px] leading-relaxed text-ink-soft">
                      {st.log.map((l, k) => <li key={k}><span className="mr-3 text-ink-muted">{time(l.at)}</span>{l.text}</li>)}
                    </ol>
                  ) : <p className="text-sm text-ink-muted">{st.status === "running" ? "Waiting for the first line..." : "This step writes no log; its result is above."}</p>}
                  {shot && (
                    <figure className="mt-3">
                      <figcaption className="mb-1 text-sm text-ink-soft">What the tab showed when this step stopped</figcaption>
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={screenshotUrl(r.id, shot)} alt="Screenshot of the browser tab at the moment the step failed" className="max-h-[480px] rounded border border-line" />
                    </figure>
                  )}
                </div>
              )}
            </li>
          );
        })}
        {r.status === "running" && r.steps.length === 0 && <li className="text-sm text-ink-muted">Starting...</li>}
      </ol>

      {e?.text && (
        <section className="mt-8">
          <h2 className="mb-2 text-[15px] font-semibold">The post</h2>
          <p className="whitespace-pre-wrap rounded-lg border border-line bg-white px-4 py-3 text-[15px] leading-relaxed">{e.text}</p>
        </section>
      )}
      {typeof r.result?.raw === "string" && (
        <details className="mt-6 text-sm">
          <summary className="cursor-pointer text-ink-soft">Technical details</summary>
          <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded-lg border border-line bg-white p-3 font-mono text-[12px] text-ink-soft">{r.result.raw}</pre>
        </details>
      )}
    </>
  );
}
