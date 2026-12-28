"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "./api";

export const PLATFORMS: Record<string, string> = {
  substack: "Substack", medium: "Medium", linkedin_newsletter: "LinkedIn newsletter", linkedin: "LinkedIn", linkedin_page: "LinkedIn page",
  x: "X", instagram: "Instagram", facebook: "Facebook", youtube: "YouTube", tiktok: "TikTok", bluesky: "Bluesky",
  mastodon: "Mastodon", rumble: "Rumble", vimeo: "Vimeo", peertube: "PeerTube", internet_archive: "Internet Archive",
  dailymotion: "Dailymotion", odysee: "Odysee", patreon: "Patreon",
};
export const platformName = (p: string) => PLATFORMS[p] || p;

const STATUS: Record<string, { label: string; cls: string }> = {
  published: { label: "Live", cls: "bg-signal-live/10 text-signal-live" },
  posted: { label: "Live", cls: "bg-signal-live/10 text-signal-live" },
  shared: { label: "Shared", cls: "bg-signal-live/10 text-signal-live" },
  planned: { label: "Needs approval", cls: "bg-signal-wait/15 text-signal-wait-ink" },
  queued: { label: "Approved", cls: "bg-sea-tint text-sea-dark" },
  working: { label: "Working", cls: "bg-sea text-white" },
  scheduled: { label: "Scheduled", cls: "bg-sea-tint text-sea-dark" },
  approved: { label: "Approved", cls: "bg-sea-tint text-sea-dark" },
  failed: { label: "Failed", cls: "bg-signal-fail/10 text-signal-fail" },
  cancelled: { label: "Cancelled", cls: "bg-line/60 text-ink-muted" },
  draft: { label: "Draft", cls: "bg-line/60 text-ink-soft" },
  idea: { label: "Idea", cls: "bg-line/60 text-ink-soft" },
  research: { label: "Research", cls: "bg-signal-research-tint text-signal-research-ink" },
  outline: { label: "Outline", cls: "bg-line/60 text-ink-soft" },
  waiting: { label: "Waiting", cls: "bg-line/60 text-ink-soft" },
  running: { label: "Working", cls: "bg-sea text-white" },
  ok: { label: "Done", cls: "bg-signal-live/10 text-signal-live" },
  needs_you: { label: "Ready for you", cls: "bg-signal-wait/15 text-signal-wait-ink" },
  paused: { label: "Waits for you", cls: "bg-signal-wait/15 text-signal-wait-ink" },
  stopped: { label: "Stopped", cls: "bg-line/60 text-ink-muted" },
  planning: { label: "Planning", cls: "bg-sea-tint text-sea-dark" },
  asking: { label: "Asks you", cls: "bg-signal-wait/15 text-signal-wait-ink" },
  done: { label: "Done", cls: "bg-signal-live/10 text-signal-live" },
  skipped: { label: "Skipped", cls: "bg-line/60 text-ink-muted" },
  clean: { label: "Nothing found", cls: "bg-signal-live/10 text-signal-live" },
  look: { label: "Have a look", cls: "bg-signal-wait/15 text-signal-wait-ink" },
  stop: { label: "Serious faults", cls: "bg-signal-fail/10 text-signal-fail" },
};

export function StatusPill({ status }: { status: string }) {
  const s = STATUS[status] || { label: status, cls: "bg-line/60 text-ink-soft" };
  return <span className={`inline-flex items-center rounded px-1.5 py-0.5 text-xs font-medium ${s.cls}`}>{s.label}</span>;
}

export function PageHeader({ title, lead, children }: { title: string; lead?: string; children?: React.ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-ink">{title}</h1>
        {lead && <p className="mt-1 max-w-[68ch] text-[15px] text-ink-muted">{lead}</p>}
      </div>
      {children && <div className="flex gap-2">{children}</div>}
    </header>
  );
}

export function Button({ variant = "primary", className = "", ...p }:
  React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "quiet" | "danger" }) {
  const v = {
    primary: "bg-sea text-white hover:bg-sea-dark disabled:bg-ink-muted/40",
    quiet: "border border-line bg-white text-ink hover:border-ink-muted disabled:text-ink-muted",
    danger: "border border-signal-fail/40 bg-white text-signal-fail hover:bg-signal-fail/5",
  }[variant];
  return <button {...p} className={`rounded-md px-3 py-1.5 text-sm font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sea disabled:cursor-not-allowed ${v} ${className}`} />;
}

export function Notice({ kind = "info", children }: { kind?: "info" | "error" | "ok"; children: React.ReactNode }) {
  const cls = { info: "border-line bg-white text-ink-soft", error: "border-signal-fail/30 bg-signal-fail/5 text-signal-fail",
    ok: "border-signal-live/30 bg-signal-live/5 text-signal-live" }[kind];
  return <div role={kind === "error" ? "alert" : "status"} className={`rounded-md border px-3 py-2 text-sm ${cls}`}>{children}</div>;
}

export function useApi<T>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const reload = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    try { setData(await api<T>(path)); setError(null); } catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(() => { reload(); }, [reload]);
  return { data, error, loading, reload };
}

export const fmtDate = (iso: string | null, withTime = false) => {
  if (!iso) return "No date";
  const d = new Date(iso);
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric",
    ...(withTime ? { hour: "2-digit", minute: "2-digit" } : {}) });
};

// ---------- the activity log in plain words ----------
const ACTION: Record<string, string> = {
  stage_changed: "Project stage changed", link_filled: "Live link written into a post file", run_started: "Publish run started",
  library_audit: "Projects checked", publication_removed: "Wrong record removed", rejected: "Post cancelled", queued: "Post sent for approval",
  platform_sync: "Platforms compared with the folder", comments_read: "Comments read", metrics_read: "Numbers read",
  comment_status: "Comment marked", comment_reply_rehearsed: "Reply rehearsed", comment_draft: "Reply drafted",
  comment_replied: "Reply posted", comment_reply_failed: "Reply failed", dry_run: "Post rehearsed", reviewed: "Post checked by the model",
  import_calendar: "Calendar imported", import_catalogue: "Catalogue imported", file_trashed: "File moved to the trash",
  file_saved: "File saved", file_created: "File created", folder_created: "Folder created", file_moved: "File renamed or moved",
  posted: "Post went live", stopped: "Run stopped", approved: "Post approved", project_created: "Project created",
  media_uploaded: "Images added",
};
export function actorName(actor: string) {
  if (actor === "scheduler") return "On schedule";
  if (actor === "importer") return "Importer";
  if (/^studio test/.test(actor)) return "Studio test";
  if (/\(Studio\)$/.test(actor)) return "You";
  if (actor.startsWith("agent:")) {
    const m = /^agent:(\w+)(?: \((.+)\))?/.exec(actor);
    const what = m?.[1] === "publish" ? "Publish agent" : m?.[1] === "review" ? "Review model" : `${m?.[1]} agent`;
    return m?.[2] && m[2] !== "rehearsal" ? `${what}, ${m[2].replace(/^vllm:|^ollama:/, "")}` : m?.[2] === "rehearsal" ? `${what}, rehearsal` : what;
  }
  const sub = actor.split(":")[1];
  return sub ? { files: "You, in the project explorer", sync: "Platform sync", audit: "Projects check", scan: "Projects scan" }[sub] || `Studio, ${sub}` : "You, in Studio";
}
export const actionName = (action: string) => ACTION[action] || action.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

/** Where text sent to a model goes: this computer (or your own network), or a hosted provider. */
export function WhereBadge({ where }: { where: "local" | "remote" | string | null | undefined }) {
  if (!where) return null;
  const local = where === "local";
  return (
    <span title={local ? "The text stays on this computer or your own network." : "The text is sent to the provider's servers."}
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${local ? "bg-signal-live/10 text-signal-live" : "bg-signal-wait/15 text-signal-wait-ink"}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${local ? "bg-signal-live" : "bg-signal-wait"}`} aria-hidden />
      {local ? "Stays local" : "Sent to provider"}
    </span>
  );
}
