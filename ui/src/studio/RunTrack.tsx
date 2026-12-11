"use client";

import Link from "next/link";
import type { Run, Step } from "./api";

// One publish run as a row of steps: what has passed, what is working now, where it stopped.
const mark: Record<Step["status"], { dot: string; text: string; label: string }> = {
  ok: { dot: "bg-signal-live", text: "text-ink", label: "done" },
  running: { dot: "bg-sea animate-pulse", text: "text-ink font-medium", label: "working" },
  failed: { dot: "bg-signal-fail", text: "text-signal-fail font-medium", label: "stopped here" },
  skipped: { dot: "bg-line", text: "text-ink-muted", label: "skipped" },
};

export const secs = (ms?: number) => (ms === undefined ? "" : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);

export const runLabel: Record<Run["status"], string> = {
  running: "Working", ok: "Done", failed: "Stopped", stopped: "Interrupted",
};

export function RunTrack({ run, compact = false }: { run: Run; compact?: boolean }) {
  return (
    <div className="flex flex-wrap items-center gap-x-1 gap-y-2 text-sm">
      {run.trigger === "rehearsal" && <span className="mr-2 rounded bg-line/60 px-1.5 py-0.5 text-xs text-ink-soft">Rehearsal, nothing posted</span>}
      {run.steps.map((st, i) => (
        <span key={i} className="flex items-center gap-1.5" title={st.detail || mark[st.status].label}>
          {i > 0 && <span aria-hidden className="mx-1 h-px w-4 bg-line" />}
          <span aria-hidden className={`h-2 w-2 rounded-full ${mark[st.status].dot}`} />
          <span className={mark[st.status].text}>{st.name}</span>
          {!compact && st.ms !== undefined && <span className="text-xs tabular-nums text-ink-muted">{secs(st.ms)}</span>}
          <span className="sr-only">{mark[st.status].label}</span>
        </span>
      ))}
      <Link href={`/studio/run?id=${encodeURIComponent(run.id)}`} className="ml-3 text-sm text-sea underline-offset-2 hover:underline">
        {run.status === "running" ? "Watch" : "Details"}
      </Link>
    </div>
  );
}
