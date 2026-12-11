"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { api } from "@/studio/api";
import { Button, fmtDate, Notice, platformName, useApi } from "@/studio/ui";

type Proposal = { id: string; platform: string; url: string; live_title: string; time: string | null; project: string;
  path: string; file_title: string; key: string; mirror: boolean; score: number; sure: boolean };
type Unmatched = { url: string; title?: string; text?: string; time?: string | null };
type Latest = { at: string; counts: Record<string, number>; already: Record<string, number>; errors: Record<string, string>;
  proposals: Proposal[]; unmatched: Record<string, Unmatched[]> } | null;
type Status = { running: boolean; started: string | null; ended: string | null; error: string | null };

// Compares what is live on each platform with the files and fills in the links that are missing.
export function SyncPanel({ onApplied }: { onApplied: () => void }) {
  const latest = useApi<Latest>("/api/sync/latest");
  const [status, setStatus] = useState<Status | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [showUnmatched, setShowUnmatched] = useState(false);

  useEffect(() => { api<Status>("/api/sync/status").then(setStatus).catch(() => {}); }, []);
  useEffect(() => {
    if (!status?.running) return;
    const t = setInterval(async () => {
      const s = await api<Status>("/api/sync/status");
      setStatus(s);
      if (!s.running) latest.reload();
    }, 4000);
    return () => clearInterval(t);
  }, [status?.running]); // eslint-disable-line react-hooks/exhaustive-deps

  const d = latest.data;
  const sure = useMemo(() => (d?.proposals || []).filter((p) => p.sure).length, [d]);
  const unmatchedCount = useMemo(() => Object.values(d?.unmatched || {}).reduce((a, x) => a + x.length, 0), [d]);

  const start = async () => {
    setMsg(null);
    await api("/api/sync/run", { method: "POST" });
    setTimeout(async () => setStatus(await api<Status>("/api/sync/status")), 800);
  };
  const apply = async (body: { ids?: string[]; sure?: boolean }) => {
    setBusy(true); setMsg(null);
    try {
      const r = await api<{ applied: { result: string }[]; backup: string }>("/api/sync/apply", { method: "POST", body: JSON.stringify(body) });
      const n = r.applied.filter((x) => x.result === "written").length;
      setMsg({ kind: "ok", text: `${n} links written into your files. The originals are kept in ${r.backup}.` });
      setPicked(new Set());
      latest.reload(); onApplied();
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); } finally { setBusy(false); }
  };
  const toggle = (id: string) => setPicked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  return (
    <section className="mb-6 rounded-lg border border-line bg-white p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold">Check against the platforms</h2>
          <p className="mt-0.5 max-w-2xl text-sm text-ink-muted">
            Reads what is live on the platforms you use in browser mode, finds the file each one belongs to,
            and fills in links your files are missing. Nothing is written until you accept it.
          </p>
          {status?.running && <p className="mt-1 text-sm text-ink-soft" aria-live="polite">Reading the platforms since {fmtDate(status.started, true)}. This takes a few minutes.</p>}
          {!status?.running && d && (
            <p className="mt-1 text-sm text-ink-soft">
              Last check {fmtDate(d.at, true)}: {Object.entries(d.counts).map(([p, n]) => `${platformName(p)} ${n} live, ${d.already[p] ?? 0} already recorded`).join("; ")}.
            </p>
          )}
          {d && Object.keys(d.errors || {}).length > 0 && (
            <p className="mt-1 text-sm text-signal-fail">Could not read {Object.entries(d.errors).map(([p, e]) => `${platformName(p)} (${e})`).join("; ")}</p>
          )}
        </div>
        <div className="flex gap-2">
          <Button variant="quiet" onClick={start} disabled={!!status?.running}>{status?.running ? "Checking..." : "Check now"}</Button>
          {sure > 0 && <Button onClick={() => apply({ sure: true })} disabled={busy}>Accept the {sure} sure matches</Button>}
        </div>
      </div>
      {msg && <div className="mt-3"><Notice kind={msg.kind}>{msg.text}</Notice></div>}

      {!!d?.proposals.length && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-line text-left text-xs text-ink-muted">
              <tr><th className="w-8 py-2" /><th className="py-2 pr-2 font-medium">Live post</th><th className="px-2 py-2 font-medium">Goes into</th>
                <th className="px-2 py-2 text-right font-medium">Match</th></tr>
            </thead>
            <tbody className="divide-y divide-line">
              {d.proposals.map((p) => (
                <tr key={p.id}>
                  <td className="py-2"><input type="checkbox" aria-label={`Accept ${p.live_title}`} checked={picked.has(p.id)} onChange={() => toggle(p.id)} /></td>
                  <td className="max-w-[22rem] py-2 pr-2">
                    <a href={p.url} target="_blank" rel="noreferrer" className="block truncate hover:text-sea">{p.live_title || p.url}</a>
                    <span className="text-xs text-ink-muted">{platformName(p.platform)}{p.time ? `, ${fmtDate(p.time)}` : ""}</span>
                  </td>
                  <td className="max-w-[22rem] px-2 py-2">
                    <Link href={`/studio/project?slug=${encodeURIComponent(p.project)}`} className="block truncate hover:text-sea">{p.file_title}</Link>
                    <span className="block truncate text-xs text-ink-muted">{p.path} gets {p.key}{p.mirror ? " (a copy of the article)" : ""}</span>
                  </td>
                  <td className={`px-2 py-2 text-right tabular-nums ${p.sure ? "text-signal-live" : "text-ink-soft"}`}>{Math.round(p.score * 100)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="mt-3 flex gap-2">
            <Button onClick={() => apply({ ids: Array.from(picked) })} disabled={busy || !picked.size}>Accept {picked.size || ""} chosen</Button>
            <Button variant="quiet" onClick={() => setPicked(new Set(d.proposals.map((p) => p.id)))}>Choose all</Button>
          </div>
        </div>
      )}
      {d && !d.proposals.length && !status?.running && <p className="mt-3 text-sm text-ink-muted">Every live post that matches a file already has its link.</p>}

      {unmatchedCount > 0 && (
        <div className="mt-4">
          <button className="text-sm text-sea hover:underline" onClick={() => setShowUnmatched((x) => !x)} aria-expanded={showUnmatched}>
            {showUnmatched ? "Hide" : "Show"} {unmatchedCount} live posts with no file in the folder
          </button>
          {showUnmatched && (
            <ul className="mt-2 space-y-1 text-sm">
              {Object.entries(d!.unmatched).flatMap(([p, list]) => list.map((u) => (
                <li key={u.url} className="truncate"><span className="text-ink-muted">{platformName(p)}{u.time ? `, ${fmtDate(u.time)}` : ""}: </span>
                  <a href={u.url} target="_blank" rel="noreferrer" className="hover:text-sea">{u.title || u.text || u.url}</a></li>
              )))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
