"use client";

// Checks on the review step (Approvals): AI-text signals and plagiarism, experimental and off by default. The local
// checks run on this computer; an outside detector or a web search sends text away only after
// the panel has said what goes where and the user confirms. Nothing here blocks a post.
import { useEffect, useState } from "react";
import { api } from "@/studio/api";

type CheckSettings = { note: string; ai_text: boolean; plagiarism: boolean;
  detectors: { id: string; label: string; ready: boolean; key_name: string; sent_to: string }[];
  web: { provider: string; label: string; ready: boolean; sent_to: string } | null };
type AiText = { score: number; level: string; reasons: string[]; note: string; words: number };
type Plag = { matches: { file: string; share: number; passages: string[] }[]; files_compared?: number; note?: string };
type Ask = { kind: "detector"; id: string; label: string; sent_to: string } | { kind: "web"; sent_to: string; phrases: string[] };

let cached: Promise<CheckSettings> | null = null;
const loadSettings = () => (cached ||= api<CheckSettings>("/api/checks/settings").catch((e) => { cached = null; throw e; }));

export default function ChecksPanel({ text, path }: { text: string; path?: string | null }) {
  const [cs, setCs] = useState<CheckSettings | null>(null);
  const [res, setRes] = useState<{ ai_text: AiText | null; plagiarism: Plag | null } | null>(null);
  const [ask, setAsk] = useState<Ask | null>(null);
  const [extra, setExtra] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { loadSettings().then(setCs).catch(() => setCs(null)); }, []);
  if (!cs || (!cs.ai_text && !cs.plagiarism)) return null;
  const body = (o: object = {}) => JSON.stringify({ text, path: path || null, ...o });
  const runLocal = async () => {
    setBusy(true); setErr(null);
    try { setRes(await api("/api/checks/run", { method: "POST", body: body() })); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const askDetector = async (id: string, label: string) => {
    setErr(null);
    try { const r = await api<{ sent_to: string }>("/api/checks/detector", { method: "POST", body: body({ provider: id }) }); setAsk({ kind: "detector", id, label, sent_to: r.sent_to }); }
    catch (e) { setErr((e as Error).message); }
  };
  const askWeb = async () => {
    setErr(null);
    try { const r = await api<{ sent_to: string; phrases: string[] }>("/api/checks/web", { method: "POST", body: body() }); setAsk({ kind: "web", sent_to: r.sent_to, phrases: r.phrases }); }
    catch (e) { setErr((e as Error).message); }
  };
  const confirm = async () => {
    if (!ask) return;
    setBusy(true); setErr(null);
    try {
      if (ask.kind === "detector") {
        const r = await api<{ label: string; score: number | null; note: string }>("/api/checks/detector", { method: "POST", body: body({ provider: ask.id, confirm: true }) });
        setExtra((x) => [...x, `${r.label}: ${r.score === null ? "no score in the answer" : `${r.score} out of 100`}. ${r.note}`]);
      } else {
        const r = await api<{ label: string; results: { phrase: string; hits: { url: string; title: string }[]; exact_in_snippet: number }[]; note: string }>("/api/checks/web", { method: "POST", body: body({ confirm: true }) });
        setExtra((x) => [...x, ...r.results.map((p) => `"${p.phrase}": ${p.exact_in_snippet ? `found word for word on ${p.exact_in_snippet} page(s)` : "no exact match in the results"}${p.hits[0] ? `, first result ${p.hits[0].url}` : ""}`), r.note]);
      }
      setAsk(null);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="border-t border-line px-4 py-2.5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded bg-signal-wait-tint px-1.5 py-0.5 text-[11px] font-medium uppercase tracking-wide text-signal-wait-ink">Experimental</span>
        <button onClick={runLocal} disabled={busy} className="rounded border border-line px-2 py-0.5 hover:border-ink-muted disabled:opacity-50">
          {busy && !ask ? "Checking" : "Check AI-text signals and my archive"}</button>
        <span className="text-xs text-ink-muted">Runs on this computer; nothing is sent.</span>
        {cs.detectors.map((d) => (
          <button key={d.id} onClick={() => askDetector(d.id, d.label)} disabled={busy || !d.ready} title={d.ready ? d.sent_to : `Add ${d.key_name} under Settings > Keys`}
            className="rounded border border-line px-2 py-0.5 text-xs hover:border-ink-muted disabled:opacity-50">Ask {d.label}</button>
        ))}
        {cs.web && <button onClick={askWeb} disabled={busy || !cs.web.ready} title={cs.web.sent_to}
          className="rounded border border-line px-2 py-0.5 text-xs hover:border-ink-muted disabled:opacity-50">Search the web for copies ({cs.web.label})</button>}
      </div>
      {ask && (
        <div role="alertdialog" aria-label="Send text away?" className="mt-2 rounded-md border border-signal-wait/50 bg-signal-wait-tint px-3 py-2 text-[13px]">
          <p className="text-signal-wait-ink">{ask.sent_to}</p>
          {ask.kind === "web" && <ul className="mt-1 list-disc pl-5 text-ink-soft">{ask.phrases.map((p) => <li key={p}>&quot;{p}&quot;</li>)}</ul>}
          <div className="mt-2 flex gap-2">
            <button onClick={confirm} disabled={busy} className="rounded bg-sea px-2 py-0.5 font-medium text-white hover:bg-sea-dark disabled:opacity-50">{busy ? "Sending" : "Send"}</button>
            <button onClick={() => setAsk(null)} className="rounded border border-line bg-white px-2 py-0.5">Cancel</button>
          </div>
        </div>
      )}
      {res?.ai_text && (
        <div className="mt-2">
          <p><span className="font-medium">AI-text signals: {res.ai_text.level}</span> <span className="text-ink-muted">(score {res.ai_text.score} of 100, {res.ai_text.words} words)</span></p>
          <ul className="list-disc pl-5 text-ink-soft">{res.ai_text.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          <p className="text-xs text-ink-muted">{res.ai_text.note}</p>
        </div>
      )}
      {res?.plagiarism && (
        <div className="mt-2">
          <p className="font-medium">Your archive: {res.plagiarism.matches.length ? `${res.plagiarism.matches.length} file(s) share passages` : "no file shares a passage"}
            <span className="font-normal text-ink-muted">{res.plagiarism.files_compared !== undefined ? ` (${res.plagiarism.files_compared} files compared)` : ""}</span></p>
          <ul className="list-disc pl-5 text-ink-soft">
            {res.plagiarism.matches.map((m) => <li key={m.file}><code className="text-xs">{m.file}</code>: {Math.round(m.share * 100)}% of the draft{m.passages[0] ? `, e.g. "${m.passages[0].slice(0, 160)}"` : ""}</li>)}
          </ul>
        </div>
      )}
      {extra.length > 0 && <ul className="mt-2 list-disc pl-5 text-ink-soft">{extra.map((x, i) => <li key={i}>{x}</li>)}</ul>}
      {err && <p role="alert" className="mt-2 text-signal-fail">{err}</p>}
    </div>
  );
}
