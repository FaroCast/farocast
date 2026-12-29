"use client";

// The two buttons a file gets when the workspace is a pulled copy of a bucket or another folder. Save locally is the
// editor's own save; Update live shows what will change and writes only after a confirm. A published post keeps its
// live version on its platform.
import { useEffect, useState } from "react";
import { api } from "@/studio/api";

export type StorageStatus = { enabled: boolean; configured: boolean; active: boolean; label: string; kind: string;
  cache_dir: string; why: string | null; last_pull: string | null; files: number; key_names: string[] };
type Plan = { path: string; key: string; label: string; new_file: boolean; same: boolean; remote_changed: boolean;
  remote_etag: string | null; diff: string | null; added?: number; removed?: number; bytes: number;
  published: boolean; published_note: string | null };

export function useStorage() {
  const [s, setS] = useState<StorageStatus | null>(null);
  useEffect(() => { api<StorageStatus>("/api/storage/status").then(setS).catch(() => setS(null)); }, []);
  return s;
}

export default function RemoteBar({ path, dirty, saveLocal, status, say }:
  { path: string; dirty: boolean; saveLocal: () => Promise<void>; status: StorageStatus; say: (m: string) => void }) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (!status.active) return null;
  const look = async () => {
    setErr(null); setBusy(true);
    try {
      if (dirty) await saveLocal();  // Update live sends what is saved on this computer
      setPlan(await api<Plan>(`/api/storage/plan?path=${encodeURIComponent(path)}`));
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const send = async () => {
    if (!plan) return;
    setBusy(true); setErr(null);
    try {
      const r = await api<{ note: string }>("/api/storage/push", { method: "POST",
        body: JSON.stringify({ path: plan.path, confirm: true, remote_etag: plan.remote_etag }) });
      say(r.note); setPlan(null);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-line bg-paper px-4 py-1.5 text-[12.5px] text-ink-soft">
      <span>Kept in {status.label || "the remote"}.</span>
      <button onClick={() => saveLocal()} disabled={!dirty || busy}
        className="rounded border border-line bg-white px-2 py-0.5 text-ink hover:border-ink-muted disabled:opacity-50"
        title="Saves on this computer only; the remote stays as it is">Save Locally</button>
      <button onClick={look} disabled={busy}
        className="rounded bg-sea px-2 py-0.5 font-medium text-white hover:bg-sea-dark disabled:opacity-50"
        title="Shows what will change in the remote, then asks before writing">Update Live</button>
      {err && <span role="alert" className="text-signal-fail">{err}</span>}
      {plan && (
        <div className="fixed inset-0 z-50 flex items-start justify-center bg-ink/20 pt-[10vh]" onMouseDown={() => setPlan(null)}>
          <div role="dialog" aria-modal="true" aria-labelledby="push-title" onMouseDown={(e) => e.stopPropagation()}
            onKeyDown={(e) => { if (e.key === "Escape") setPlan(null); }}
            className="flex max-h-[78vh] w-[min(760px,94vw)] flex-col rounded-lg border border-line bg-white p-5 shadow-xl">
            <h2 id="push-title" className="text-[16px] font-semibold text-ink">Update {plan.key} in {plan.label}?</h2>
            <p className="mt-1 text-[13px] text-ink-soft">
              {plan.same ? "The remote already holds exactly this version; nothing would change."
                : plan.new_file ? `This file is not in the remote yet; it will be added (${plan.bytes.toLocaleString()} bytes).`
                : plan.diff !== null ? `${plan.added ?? 0} lines added, ${plan.removed ?? 0} removed.` : `The file will be replaced (${plan.bytes.toLocaleString()} bytes).`}
            </p>
            {plan.remote_changed && <p className="mt-2 text-[13px] text-signal-wait-ink">The remote copy changed since your last pull. Updating it replaces that change; pull first if you want to keep it.</p>}
            {plan.published && <p className="mt-2 rounded border border-signal-wait/50 bg-signal-wait-tint px-2 py-1.5 text-[13px] text-signal-wait-ink">{plan.published_note}</p>}
            {plan.diff && <pre className="mt-3 min-h-0 flex-1 overflow-auto rounded border border-line bg-sheet p-2 font-mono text-[12px] leading-snug">
              {plan.diff.split("\n").map((l, i) => <span key={i} className={l.startsWith("+") && !l.startsWith("+++") ? "block text-signal-live" : l.startsWith("-") && !l.startsWith("---") ? "block text-signal-fail" : "block"}>{l || " "}</span>)}
            </pre>}
            <div className="mt-4 flex justify-end gap-2">
              <button onClick={() => setPlan(null)} className="rounded-md border border-line px-3 py-1.5 text-[14px] text-ink hover:border-ink-muted">Cancel</button>
              <button onClick={send} disabled={busy || plan.same} autoFocus
                className="rounded-md bg-sea px-3 py-1.5 text-[14px] font-medium text-white hover:bg-sea-dark disabled:opacity-50">{busy ? "Updating" : "Update Live"}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
