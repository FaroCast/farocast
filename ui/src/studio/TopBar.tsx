"use client";

// The bell (what waits on you and what changed) and the Update button (reads what is live, comments and numbers
// through your Chrome) that sit at the top right of every page.
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { everyWhileVisible } from "./poll";
import { Icon, IconName } from "./icons";
import PlatformLogo from "./PlatformLogo";

export type Note = {
  id: string; kind: "approval" | "failed" | "upcoming" | "comment" | "sync" | "info" | "reminder"; at: string | null;
  platform?: string; title: string; detail?: string; text?: string; when?: string; entry_id?: string; href?: string;
  read: boolean; platforms?: string[];
};
type Notes = { items: Note[]; unread: number; waiting: number };
type Step = { id: string; label: string; state: "waiting" | "running" | "done" | "failed" | "skipped"; error?: string };
type Run = { running: boolean; started: string | null; ended: string | null; steps: Step[] };

export const ago = (iso: string | null | undefined) => {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 0) {
    const m = -s / 60;
    return m < 60 ? `in ${Math.round(m)} min` : m < 1440 ? `in ${Math.round(m / 60)} h` : new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  }
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  if (s < 86400 * 7) return `${Math.round(s / 86400)} d ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: s > 86400 * 300 ? "numeric" : undefined });
};

const KIND: Record<Note["kind"], { icon: IconName; tone: string }> = {
  approval: { icon: "check", tone: "bg-signal-wait/15 text-signal-wait-ink" },
  failed: { icon: "alert", tone: "bg-signal-fail/10 text-signal-fail" },
  upcoming: { icon: "clock", tone: "bg-sea-tint text-sea-dark" },
  comment: { icon: "comments", tone: "bg-sea-tint text-sea-dark" },
  sync: { icon: "link", tone: "bg-sea-tint text-sea-dark" },
  info: { icon: "dot", tone: "bg-line/60 text-ink-soft" },
  reminder: { icon: "projects", tone: "bg-line/60 text-ink-soft" },
};

/** Notifications, polled every 30 seconds while the tab is visible; shared by the bell and the Home page. */
export function useNotes() {
  const [data, setData] = useState<Notes | null>(null);
  const load = useCallback(() => api<Notes>("/api/notifications").then(setData).catch(() => {}), []);
  useEffect(() => { load(); return everyWhileVisible(load, 30000); }, [load]);
  const markRead = async (ids?: string[], dismiss = false) => {
    await api("/api/notifications/read", { method: "POST", body: JSON.stringify({ ids: ids || [], dismiss }) });
    load();
  };
  return { data, reload: load, markRead };
}

function useOutside(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const off = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) close(); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    document.addEventListener("mousedown", off);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", off); document.removeEventListener("keydown", esc); };
  }, [open, close]);
  return ref;
}

/** One notification row; approvals carry Approve and Reject right there. */
export function NoteRow({ n, me, onDone, compact = false }: { n: Note; me: string; onDone: () => void; compact?: boolean }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const k = KIND[n.kind] || KIND.info;
  const act = async (what: "approve" | "reject") => {
    if (!n.entry_id) return;
    setBusy(what); setErr(null);
    try {
      await api(`/api/schedule/${n.entry_id}/${what}`, { method: "POST", body: JSON.stringify({ by: `${me} (Studio)` }) });
      onDone();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(null); }
  };
  return (
    <div className={`flex gap-3 ${compact ? "py-2.5" : "py-3"}`}>
      <span className="relative mt-0.5">
        {n.platform ? <PlatformLogo platform={n.platform} size={28} /> :
          <span className={`grid h-7 w-7 place-items-center rounded-full ${k.tone}`}><Icon name={k.icon} size={15} /></span>}
        {!n.read && <span className="absolute -left-2 top-2.5 h-1.5 w-1.5 rounded-full bg-sea" aria-label="Unread" />}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline justify-between gap-2">
          <p className={`text-[13.5px] leading-snug ${n.read ? "text-ink-soft" : "font-semibold text-ink"}`}>{n.title}</p>
          <span className="shrink-0 text-xs text-ink-muted">{ago(n.when || n.at)}</span>
        </div>
        {n.detail && <p className="mt-0.5 line-clamp-2 text-[13px] text-ink-muted">{n.detail}</p>}
        {n.kind === "approval" && (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <button onClick={() => act("approve")} disabled={!!busy}
              className="rounded-md bg-sea px-3 py-1 text-[13px] font-medium text-white hover:bg-sea-dark disabled:opacity-60">{busy === "approve" ? "Approving" : "Approve"}</button>
            <button onClick={() => act("reject")} disabled={!!busy}
              className="rounded-md border border-line px-3 py-1 text-[13px] font-medium text-ink hover:border-ink-muted disabled:opacity-60">{busy === "reject" ? "Rejecting" : "Reject"}</button>
            {n.href && <Link href={n.href} className="text-[13px] text-sea-dark hover:underline">Open</Link>}
          </div>
        )}
        {n.kind !== "approval" && n.href && <Link href={n.href} className="mt-1 inline-block text-[13px] text-sea-dark hover:underline">Open</Link>}
        {err && <p className="mt-1 text-xs text-signal-fail">{err}</p>}
      </div>
    </div>
  );
}

export function NotificationBell({ me }: { me: string }) {
  const { data, reload, markRead } = useNotes();
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<"all" | "you">("all");
  const close = useCallback(() => setOpen(false), []);
  const ref = useOutside(open, close);
  const items = (data?.items || []).filter((x) => tab === "all" || ["approval", "failed"].includes(x.kind));
  const unread = data?.unread || 0;
  return (
    <div ref={ref} className="relative">
      <button onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="dialog"
        aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
        className="relative grid h-9 w-9 place-items-center rounded-full text-ink-soft hover:bg-ink/[0.06] hover:text-ink">
        <Icon name="bell" size={20} />
        {unread > 0 && (
          <span className="absolute right-0.5 top-0.5 grid h-[18px] min-w-[18px] place-items-center rounded-full bg-signal-fail px-1 text-[11px] font-semibold text-white">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </button>
      {open && (
        <div role="dialog" aria-label="Notifications"
          className="absolute right-0 top-full z-40 mt-2 w-[min(94vw,26rem)] overflow-hidden rounded-xl border border-line bg-white shadow-[0_16px_40px_-16px_rgba(19,36,58,0.45)]">
          <div className="flex items-center justify-between px-4 pb-2 pt-3">
            <h2 className="text-[15px] font-semibold">Notifications</h2>
            <button onClick={() => markRead()} disabled={!unread} className="text-[13px] text-sea-dark hover:underline disabled:text-ink-muted disabled:no-underline">Mark all as read</button>
          </div>
          <div className="flex gap-1 px-3 pb-2" role="tablist">
            {([["all", "All"], ["you", `Needs you${data?.waiting ? ` (${data.waiting})` : ""}`]] as const).map(([v, l]) => (
              <button key={v} role="tab" aria-selected={tab === v} onClick={() => setTab(v)}
                className={`rounded-full px-3 py-1 text-[13px] font-medium ${tab === v ? "bg-sea-tint text-sea-dark" : "text-ink-soft hover:bg-paper"}`}>{l}</button>
            ))}
          </div>
          <div className="max-h-[min(70vh,34rem)] divide-y divide-line overflow-y-auto border-t border-line px-4">
            {!data && <p className="py-6 text-sm text-ink-muted">Loading</p>}
            {data && !items.length && <p className="py-8 text-center text-sm text-ink-muted">{tab === "you" ? "Nothing waits on you." : "You are all caught up."}</p>}
            {items.map((n) => (
              <div key={n.id} onClick={() => !n.read && n.kind !== "approval" && markRead([n.id])}>
                <NoteRow n={n} me={me} onDone={reload} compact />
              </div>
            ))}
          </div>
          <div className="flex items-center justify-between border-t border-line bg-paper/60 px-4 py-2.5 text-[13px]">
            <Link href="/studio/approvals" onClick={close} className="text-sea-dark hover:underline">All posts waiting for approval</Link>
            <Link href="/studio/logs" onClick={close} className="text-ink-soft hover:underline">Logs</Link>
          </div>
        </div>
      )}
    </div>
  );
}

export function UpdateButton() {
  const [run, setRun] = useState<Run | null>(null);
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  const ref = useOutside(open, close);
  const load = useCallback(() => api<Run>("/api/update/status").then(setRun).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!run?.running) return;
    const t = setInterval(load, 2500);
    return () => clearInterval(t);
  }, [run?.running, load]);
  const start = async () => {
    const r = await api<{ state: Run }>("/api/update/run", { method: "POST" });
    setRun(r.state); setOpen(true);
  };
  const failed = run?.steps.some((s) => s.state === "failed");
  return (
    <div ref={ref} className="relative">
      <button onClick={() => (run?.running ? setOpen(!open) : start())} aria-expanded={open}
        title="Read what is live, new comments and the numbers on your posts, through your Chrome"
        className="inline-flex h-9 items-center gap-2 rounded-full border border-line bg-white px-3.5 text-sm font-medium text-ink hover:border-ink-muted">
        <Icon name="refresh" size={16} className={run?.running ? "animate-spin [animation-duration:1.6s]" : ""} />
        <span className="hidden sm:inline">{run?.running ? "Updating" : "Update"}</span>
      </button>
      {!run?.running && run?.ended && (
        <button onClick={() => setOpen(!open)} className="sr-only focus:not-sr-only">Last update details</button>
      )}
      {open && run && (
        <div role="dialog" aria-label="Update" className="absolute right-0 top-full z-40 mt-2 w-[min(92vw,22rem)] rounded-xl border border-line bg-white p-4 shadow-[0_16px_40px_-16px_rgba(19,36,58,0.45)]">
          <h2 className="text-[15px] font-semibold">{run.running ? "Updating from the platforms" : failed ? "Update finished with a problem" : "Update finished"}</h2>
          <p className="mt-0.5 text-[13px] text-ink-muted">Runs in your Chrome, in its own tab group. {run.ended && !run.running ? `Finished ${ago(run.ended)}.` : "You can keep working."}</p>
          <ol className="mt-3 space-y-2">
            {run.steps.map((s) => (
              <li key={s.id} className="flex items-start gap-2.5 text-sm">
                <span className={`mt-0.5 grid h-5 w-5 place-items-center rounded-full ${
                  s.state === "done" ? "bg-signal-live text-white" : s.state === "failed" ? "bg-signal-fail text-white" :
                  s.state === "running" ? "border-2 border-sea border-t-transparent animate-spin" : "border border-line"}`}>
                  {s.state === "done" && <Icon name="check" size={12} />}
                  {s.state === "failed" && <Icon name="close" size={12} />}
                </span>
                <span className="min-w-0">
                  <span className={s.state === "waiting" ? "text-ink-muted" : "text-ink"}>{s.label}</span>
                  {s.error && <span className="block text-xs text-signal-fail">{s.error}</span>}
                </span>
              </li>
            ))}
          </ol>
          {!run.running && (
            <div className="mt-4 flex justify-between gap-2 text-[13px]">
              <Link href="/studio/insights" onClick={close} className="text-sea-dark hover:underline">See insights</Link>
              <button onClick={start} className="font-medium text-sea-dark hover:underline">Update again</button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export type ActivityNow = {
  job: string | null; job_started: string | null;
  worker: { reachable: boolean; task?: string | null; started?: string | null; lines?: string[]; error?: string };
  publish_runs: { id: string; platform: string; trigger: string; step: string | null; started: string | null }[];
  next: Record<string, string | boolean | null>; log_file: string;
};

/** A pill in the top bar while anything runs on its own or in the browser: a scheduled check, a browser task, a
 *  publish run. A live publish run shows in red. Links to Logs, which shows the details. */
export function LiveBadge() {
  const [now, setNow] = useState<ActivityNow | null>(null);
  useEffect(() => {
    const load = () => api<ActivityNow>("/api/activity/now").then(setNow).catch(() => setNow(null));
    load();
    return everyWhileVisible(load, 5000);
  }, []);
  if (!now) return null;
  const live = now.publish_runs.find((r) => r.trigger !== "rehearsal");
  const label = live ? `LIVE: posting to ${live.platform}` : now.publish_runs.length ? `Rehearsal on ${now.publish_runs[0].platform}`
    : now.worker.task ? `Browser: ${now.worker.task}` : now.job ? `Running: ${now.job}` : null;
  if (!label) return null;
  return (
    <Link href="/studio/logs" title={(now.worker.lines || []).slice(-3).join("\n") || "See what runs on Logs"}
      className={`inline-flex h-9 items-center gap-2 rounded-full px-3.5 text-sm font-medium ${
        live ? "bg-signal-fail text-white" : "border border-sea bg-sea-tint text-sea-dark"}`}>
      <span className={`h-2 w-2 rounded-full ${live ? "bg-white" : "bg-sea"} animate-pulse`} />
      <span className="hidden max-w-[16rem] truncate sm:inline">{label}</span>
    </Link>
  );
}
