"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/studio/api";
import { Button, fmtDate, Notice } from "@/studio/ui";
import { abs, Job, JobResult, ProvidersResp } from "./lib";

const field = "mt-1 w-full rounded-md border border-line bg-white px-2.5 py-1.5 text-sm focus:border-sea focus:outline-none focus:ring-2 focus:ring-sea/20";

/** Prompt, provider, model and size; each run is a job polled until it is done. Results wait in a cache until saved. */
export default function GenerateTab({ providers, onSave, onProviders }: {
  providers: ProvidersResp | null; onSave: (job: Job, r: JobResult) => void; onProviders?: () => void;
}) {
  const [prompt, setPrompt] = useState("");
  const [provider, setProvider] = useState("");
  const [model, setModel] = useState("");
  const [size, setSize] = useState("");
  const [count, setCount] = useState(1);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const timers = useRef<Record<string, number>>({});

  useEffect(() => {  // defaults from the settings, once they arrive
    if (!providers) return;
    const p = providers.providers.find((x) => x.id === providers.default_provider) || providers.providers[0];
    setProvider((cur) => cur || p?.id || "");
    setModel((cur) => cur || p?.default_model || "");
    setSize((cur) => cur || providers.default_size || providers.sizes[0]?.id || "");
  }, [providers]);

  useEffect(() => {  // earlier results stay available until saved
    api<Job[]>("/api/images/jobs?limit=12").then((js) => {
      setJobs((cur) => [...cur, ...js.filter((j) => !cur.some((c) => c.id === j.id))]);
      js.filter((j) => j.status === "queued" || j.status === "running").forEach((j) => poll(j.id));
    }).catch(() => { /* the page still works without history */ });
    const t = timers.current;
    return () => Object.values(t).forEach((h) => window.clearTimeout(h));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const prov = providers?.providers.find((p) => p.id === provider);

  function poll(id: string) {
    const tick = async () => {
      try {
        const j = await api<Job>(`/api/images/jobs/${id}`);
        setJobs((cur) => cur.map((x) => (x.id === id ? j : x)).concat(cur.some((x) => x.id === id) ? [] : [j]));
        if (j.status === "queued" || j.status === "running") timers.current[id] = window.setTimeout(tick, 1500);
      } catch { timers.current[id] = window.setTimeout(tick, 4000); }
    };
    timers.current[id] = window.setTimeout(tick, 800);
  }

  async function generate(e: React.FormEvent) {
    e.preventDefault();
    if (!prompt.trim() || !prov) return;
    setSending(true); setErr(null);
    try {
      const r = await api<{ job: string }>("/api/images/generate", { method: "POST",
        body: JSON.stringify({ prompt, provider, model: prov.browser ? null : model, size, count }) });
      const j: Job = { id: r.job, status: "queued", provider, provider_label: prov.label, model: prov.browser ? prov.label : model, size,
        count, prompt: prompt.trim(), created: new Date().toISOString(), results: [], error: null };
      setJobs((cur) => [j, ...cur]);
      poll(r.job);
    } catch (e2) { setErr((e2 as Error).message); } finally { setSending(false); }
  }

  return (
    <div className="grid gap-8 lg:grid-cols-[minmax(300px,380px)_1fr]">
      <form onSubmit={generate} className="h-fit rounded-lg border border-line bg-white p-4 lg:sticky lg:top-4" aria-label="Generate an image">
        <label htmlFor="gen-prompt" className="block text-[13px] font-medium text-ink-soft">Describe the image</label>
        <textarea id="gen-prompt" value={prompt} onChange={(e) => setPrompt(e.target.value)} rows={6} required
          onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) (e.currentTarget.form as HTMLFormElement).requestSubmit(); }}
          placeholder="A lighthouse on a rocky coast at dusk, wide shot, soft light"
          className={`${field} resize-y leading-relaxed`} />
        <div className="mt-3 grid grid-cols-2 gap-3">
          <div className="col-span-2">
            <label htmlFor="gen-provider" className="block text-[13px] font-medium text-ink-soft">Made by</label>
            <select id="gen-provider" value={provider} className={field}
              onChange={(e) => { const p = providers?.providers.find((x) => x.id === e.target.value); setProvider(e.target.value); setModel(p?.default_model || ""); setCount(1); }}>
              {(providers?.providers || []).map((p) => <option key={p.id} value={p.id}>{p.label}{p.experimental ? " (experimental)" : ""}{p.ready ? "" : ` (${p.why.toLowerCase().startsWith("no key") ? "needs a key" : "not available"})`}</option>)}
            </select>
          </div>
          {prov && !prov.browser && (
            <div className="col-span-2">
              <label htmlFor="gen-model" className="block text-[13px] font-medium text-ink-soft">Model</label>
              <select id="gen-model" value={model} onChange={(e) => setModel(e.target.value)} className={field}>
                {prov.models.map((m) => <option key={m} value={m}>{m}</option>)}
              </select>
            </div>
          )}
          <div>
            <label htmlFor="gen-size" className="block text-[13px] font-medium text-ink-soft">Shape</label>
            <select id="gen-size" value={size} onChange={(e) => setSize(e.target.value)} className={field}>
              {(providers?.sizes || []).map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="gen-count" className="block text-[13px] font-medium text-ink-soft">How many</label>
            <select id="gen-count" value={count} onChange={(e) => setCount(Number(e.target.value))} className={field} disabled={(prov?.max_count || 1) <= 1}>
              {Array.from({ length: prov?.max_count || 1 }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </div>
        </div>
        {prov && !prov.ready && <p className="mt-3 text-[13px] text-signal-wait-ink">{prov.why}.</p>}
        {prov?.shell_key && !prov.ready && (
          <Button variant="quiet" className="mt-2" onClick={async () => {
            setErr(null);
            try { await api("/api/settings", { method: "PUT", body: JSON.stringify({ app: { images: { allow_shell_keys: true } } }) }); onProviders?.(); }
            catch (e) { setErr((e as Error).message); }
          }}>Use {prov.shell_key} from my shell</Button>
        )}
        {prov?.shell_key && prov.ready && <p className="mt-3 text-[13px] text-ink-muted">Using {prov.shell_key} from your shell. You can turn this off in Settings, under Keys.</p>}
        {prov?.note && <p className="mt-3 text-[13px] text-ink-muted">{prov.note}</p>}
        {err && <div className="mt-3"><Notice kind="error">{err}</Notice></div>}
        <div className="mt-4 flex items-center justify-between gap-3">
          <span className="text-[12px] text-ink-muted">Ctrl+Enter also generates</span>
          <Button type="submit" disabled={sending || !prompt.trim() || !prov || !prov.ready}>{sending ? "Starting" : "Generate"}</Button>
        </div>
      </form>

      <section aria-labelledby="gen-results" aria-live="polite">
        <h2 id="gen-results" className="mb-3 text-[17px] font-semibold">Results</h2>
        {jobs.length === 0 && <p className="text-sm text-ink-muted">Nothing generated yet. Results stay here until you save them where they belong.</p>}
        <ol className="grid gap-6">
          {jobs.map((j) => (
            <li key={j.id} className="rounded-lg border border-line bg-white p-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <p className="max-w-[70ch] text-[14px] text-ink">{j.prompt}</p>
                <p className="text-[12px] text-ink-muted">{j.provider_label}{j.model && j.model !== j.provider_label ? `, ${j.model}` : ""}, {fmtDate(j.created, true)}</p>
              </div>
              {(j.status === "queued" || j.status === "running") && (
                <p className="mt-3 flex items-center gap-2 text-sm text-ink-soft">
                  <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-sea" aria-hidden />
                  {providers?.providers.find((p) => p.id === j.provider)?.browser ? `Working in your Chrome; ${j.provider_label} can take a minute or two` : "Generating"}
                </p>
              )}
              {j.status === "failed" && <div className="mt-3"><Notice kind="error">{j.error || "Generation failed"}</Notice></div>}
              {j.results.length > 0 && (
                <ul className="mt-3 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                  {j.results.map((r) => (
                    <li key={r.name} className="overflow-hidden rounded-md border border-line">
                      <a href={abs(r.src)} target="_blank" rel="noreferrer" className="block bg-paper" title="Open full size in a new tab">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img src={abs(r.src)} alt={`Generated: ${j.prompt}`} className="max-h-72 w-full object-contain" />
                      </a>
                      <div className="flex items-center justify-between gap-2 px-3 py-2">
                        <span className="text-[12px] text-ink-muted">{r.width} × {r.height}</span>
                        <Button onClick={() => onSave(j, r)}>Save to project</Button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
