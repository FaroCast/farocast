"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, API_BASE, authHeaders, Capabilities } from "@/studio/api";
import BrainstormChat from "@/studio/BrainstormChat";
import { Icon } from "@/studio/icons";
import PlatformLogo from "@/studio/PlatformLogo";
import { ago } from "@/studio/TopBar";
import { Button, Notice, PageHeader, platformName, useApi } from "@/studio/ui";

type Source = { n: number; kind: string; title: string; year: number | null; authors: string[]; venue: string | null; url: string | null;
  snippet: string; via: string; keep: boolean; cited_by?: number };
type Section = { heading: string; line: string; sources?: number[] };
type Step = { id: string; label: string; state: string; detail?: string };
type Session = { id: string; idea: string; notes: string; audience: string; state: "running" | "ready" | "failed"; error?: string;
  steps: Step[]; queries?: string[]; sources: Source[]; summary?: string; title?: string; angle?: string; audience_suggested?: string;
  outline: Section[]; check?: string[]; gaps?: string[]; model?: string; project?: string; search_errors?: string[]; material_errors?: string[];
  draft?: { state: string; path?: string; error?: string } };
type Past = { id: string; idea: string; title: string | null; state: string; created: string; project: string | null };

const STEPS = ["Idea", "Research", "Outline", "Create"] as const;
const PLATFORMS = ["substack", "medium", "linkedin_newsletter", "linkedin", "linkedin_page", "x", "instagram", "youtube"];
const KIND: Record<string, string> = { yours: "Yours", paper: "Paper", preprint: "Preprint", background: "Background", discussion: "Discussion" };
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** "[3]" in the summary becomes a link to source 3. */
function Cited({ text, sources }: { text: string; sources: Source[] }) {
  return (
    <>{text.split(/(\[\d+(?:,\s*\d+)*\])/g).map((part, i) => {
      const m = /^\[(.+)\]$/.exec(part);
      if (!m) return <span key={i}>{part}</span>;
      return <span key={i}>[{m[1].split(/,\s*/).map((n, j) => {
        const s = sources.find((x) => String(x.n) === n);
        return <span key={n}>{j > 0 && ", "}{s?.url ? <a href={s.url} target="_blank" rel="noreferrer" title={s.title} className="text-sea-dark hover:underline">{n}</a> : n}</span>;
      })}]</span>;
    })}</>
  );
}

export default function Brainstorm() {
  const past = useApi<Past[]>("/api/brainstorm");
  const caps = useApi<Capabilities>("/api/capabilities");  // a LinkedIn page is offered once it is set up
  const [mode, setMode] = useState<"research" | "talk">("research");
  const [s, setS] = useState<Session | null>(null);
  const [step, setStep] = useState<typeof STEPS[number]>("Idea");
  const [idea, setIdea] = useState({ idea: "", notes: "", audience: "", urls: "" });
  const [files, setFiles] = useState<File[]>([]);
  const [over, setOver] = useState(false);
  const ideaBox = useRef<HTMLTextAreaElement>(null);
  const filePick = useRef<HTMLInputElement>(null);
  const [err, setErr] = useState<string | null>(null);
  const [plats, setPlats] = useState<string[]>(["substack", "medium", "linkedin_newsletter", "linkedin", "x"]);
  const [draft, setDraft] = useState(true);
  const [busy, setBusy] = useState(false);

  // ?idea=...&notes=... from Insights or Home: start with the idea filled in
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    if (q.get("idea")) setIdea({ idea: q.get("idea") || "", notes: q.get("notes") || "", audience: "", urls: "" });
  }, []);
  const open = useCallback(async (id: string) => {
    const x = await api<Session>(`/api/brainstorm/${id}`);
    setS(x); setErr(null);
    setStep(x.project ? "Create" : x.state === "ready" ? "Outline" : "Research");
  }, []);
  useEffect(() => {
    if (!s || (s.state !== "running" && s.draft?.state !== "running")) return;
    const t = setInterval(async () => {
      const x = await api<Session>(`/api/brainstorm/${s.id}`);
      setS(x);
      if (x.state !== "running" && x.draft?.state !== "running") past.reload();
    }, 3000);
    return () => clearInterval(t);
  }, [s?.id, s?.state, s?.draft?.state]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    setErr(null); setBusy(true);
    try {
      const f = new FormData();
      Object.entries(idea).forEach(([k, v]) => f.append(k, v));
      files.forEach((x) => f.append("files", x));
      const r = await fetch(`${API_BASE}/api/brainstorm`, { method: "POST", body: f, headers: authHeaders() });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.detail || `Studio answered ${r.status}`);
      setS(body as Session); setStep("Research"); setFiles([]); past.reload();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const patch = async (body: Partial<Session> & { keep?: Record<string, boolean> }) => {
    if (!s) return;
    try { setS(await api<Session>(`/api/brainstorm/${s.id}`, { method: "PATCH", body: JSON.stringify(body) })); }
    catch (e) { setErr((e as Error).message); }
  };
  const setOutline = (o: Section[]) => { if (s) { setS({ ...s, outline: o }); } };
  const saveOutline = () => s && patch({ outline: s.outline, title: s.title, angle: s.angle });
  const create = async () => {
    if (!s) return;
    setBusy(true); setErr(null);
    try {
      await patch({ outline: s.outline, title: s.title, angle: s.angle });
      await api(`/api/brainstorm/${s.id}/create`, { method: "POST", body: JSON.stringify({ title: s.title || s.idea, platforms: plats, draft }) });
      await open(s.id); past.reload();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const fresh = () => {
    setS(null); setStep("Idea"); setErr(null); setFiles([]); setMode("research");
    setIdea({ idea: "", notes: "", audience: "", urls: "" });
    if (window.location.search) window.history.replaceState(null, "", window.location.pathname);
    window.scrollTo({ top: 0, behavior: "smooth" });
    setTimeout(() => ideaBox.current?.focus(), 50);
  };
  const addFiles = (list: FileList | null) => { if (list) setFiles((f) => [...f, ...Array.from(list)].slice(0, 10)); };
  const reached = (x: typeof STEPS[number]) => x === "Idea" || (!!s && (x === "Research" || s.state === "ready"));
  const kept = s?.sources.filter((x) => x.keep).length || 0;

  return (
    <>
      <PageHeader title="Ideas" lead="Start from an idea. Studio searches papers, preprints, background and what people discuss, saves every source, and proposes an outline. When you agree, it creates the project and starts the draft.">
        <div className="flex rounded-full border border-line bg-white p-0.5" role="tablist">
          {([["research", "Research an idea"], ["talk", "Talk it through"]] as const).map(([v, l]) => (
            <button key={v} role="tab" aria-selected={mode === v} onClick={() => setMode(v)}
              className={`rounded-full px-3.5 py-1.5 text-sm font-medium ${mode === v ? "bg-sea text-white" : "text-ink-soft hover:text-ink"}`}>{l}</button>
          ))}
        </div>
      </PageHeader>
      {err && <div className="mb-4"><Notice kind="error">{err}</Notice></div>}

      {mode === "talk" ? (
        <BrainstormChat onResearch={(i, n) => { fresh(); setIdea({ idea: i, notes: n, audience: "", urls: "" }); }} />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[15rem_minmax(0,1fr)]">
          <aside className="space-y-4">
            <button onClick={fresh} className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-dashed border-sea/50 bg-white px-3 py-2 text-sm font-medium text-sea-dark hover:bg-sea-tint">
              <Icon name="plus" size={15} />New idea
            </button>
            <nav aria-label="Earlier brainstorms">
              <p className="mb-1.5 px-1 text-xs font-medium text-ink-muted">Earlier</p>
              <ul className="space-y-0.5">
                {(past.data || []).map((p) => (
                  <li key={p.id}>
                    <button onClick={() => open(p.id)} aria-current={s?.id === p.id ? "true" : undefined}
                      className={`block w-full rounded-lg px-2.5 py-2 text-left ${s?.id === p.id ? "bg-sea-tint" : "hover:bg-ink/[0.04]"}`}>
                      <span className="line-clamp-2 text-[13px] font-medium text-ink">{p.title || p.idea}</span>
                      <span className="text-xs text-ink-muted">{p.project ? "Project created" : p.state === "running" ? "Researching" : p.state === "failed" ? "Stopped" : "Outline ready"}, {ago(p.created)}</span>
                    </button>
                  </li>
                ))}
                {past.data && !past.data.length && <li className="px-1 text-xs text-ink-muted">Nothing yet.</li>}
              </ul>
            </nav>
          </aside>

          <div className="min-w-0">
            <ol className="mb-5 flex flex-wrap items-center gap-2 text-sm" aria-label="Steps">
              {STEPS.map((x, i) => (
                <li key={x} className="flex items-center gap-2">
                  {i > 0 && <span className="h-px w-6 bg-line" aria-hidden />}
                  <button disabled={!reached(x)} onClick={() => setStep(x)} aria-current={step === x ? "step" : undefined}
                    className={`flex items-center gap-2 rounded-full px-3 py-1 ${step === x ? "bg-ink text-white" : reached(x) ? "text-ink hover:bg-ink/[0.05]" : "text-ink-muted/60"}`}>
                    <span className={`grid h-5 w-5 place-items-center rounded-full text-[11px] font-semibold ${step === x ? "bg-white text-ink" : "border border-current"}`}>{i + 1}</span>{x}
                  </button>
                </li>
              ))}
            </ol>

            {step === "Idea" && (
              <form onSubmit={(e) => { e.preventDefault(); start(); }} className="max-w-2xl space-y-4 rounded-xl border border-line bg-white p-6">
                <div>
                  <label htmlFor="idea" className="block text-sm font-semibold">What do you want to write about?</label>
                  <textarea id="idea" ref={ideaBox} required rows={2} value={idea.idea} onChange={(e) => setIdea({ ...idea, idea: e.target.value })}
                    placeholder="For example, small language models running offline for wind turbine technicians"
                    className="mt-1.5 w-full rounded-lg border border-line px-3 py-2 text-[15px] focus:border-sea focus:outline-none" />
                </div>
                <div>
                  <label htmlFor="notes" className="block text-sm font-medium">What you already think, or want to find out <span className="font-normal text-ink-muted">(optional)</span></label>
                  <textarea id="notes" rows={4} value={idea.notes} onChange={(e) => setIdea({ ...idea, notes: e.target.value })}
                    className="mt-1.5 w-full rounded-lg border border-line px-3 py-2 text-sm focus:border-sea focus:outline-none" />
                </div>
                <div>
                  <label htmlFor="aud" className="block text-sm font-medium">Who is it for? <span className="font-normal text-ink-muted">(optional)</span></label>
                  <input id="aud" value={idea.audience} onChange={(e) => setIdea({ ...idea, audience: e.target.value })} placeholder="Practitioners, researchers, general readers"
                    className="mt-1.5 w-full rounded-lg border border-line px-3 py-2 text-sm focus:border-sea focus:outline-none" />
                </div>
                <div>
                  <label htmlFor="urls" className="block text-sm font-medium">Links to read first <span className="font-normal text-ink-muted">(optional, one per line)</span></label>
                  <textarea id="urls" rows={2} value={idea.urls} onChange={(e) => setIdea({ ...idea, urls: e.target.value })} placeholder="https://..."
                    className="mt-1.5 w-full rounded-lg border border-line px-3 py-2 font-mono text-[13px] focus:border-sea focus:outline-none" />
                </div>
                <div>
                  <p className="text-sm font-medium">Documents <span className="font-normal text-ink-muted">(optional: PDF, Word, ODT, RTF, EPUB, Markdown, text, HTML)</span></p>
                  <div onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
                    onDrop={(e) => { e.preventDefault(); setOver(false); addFiles(e.dataTransfer.files); }}
                    className={`mt-1.5 rounded-lg border border-dashed px-3 py-3 text-sm ${over ? "border-sea bg-sea-tint" : "border-line"}`}>
                    <input ref={filePick} type="file" multiple className="sr-only" aria-label="Add documents"
                      accept=".pdf,.docx,.odt,.rtf,.epub,.md,.markdown,.txt,.html,.htm,.csv,.json" onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
                    <span className="text-ink-muted">Drop files here or </span>
                    <button type="button" onClick={() => filePick.current?.click()} className="font-medium text-sea-dark hover:underline">choose files</button>
                    {files.length > 0 && (
                      <ul className="mt-2 space-y-1">
                        {files.map((f, i) => (
                          <li key={i} className="flex items-center gap-2 text-[13px]">
                            <Icon name="file" size={14} className="text-ink-muted" /><span className="min-w-0 flex-1 truncate">{f.name}</span>
                            <span className="text-xs tabular-nums text-ink-muted">{(f.size / 1024).toFixed(0)} KB</span>
                            <button type="button" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((_, j) => j !== i))} className="rounded p-0.5 text-ink-muted hover:text-signal-fail"><Icon name="close" size={13} /></button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  <Button type="submit" disabled={busy || !idea.idea.trim()}>{busy ? "Starting" : "Research it"}</Button>
                  <span className="text-xs text-ink-muted">Takes one to two minutes. Every source is saved before it is read.</span>
                </div>
              </form>
            )}

            {step === "Research" && s && (
              <div className="space-y-5">
                <section className="rounded-xl border border-line bg-white p-5">
                  <h2 className="text-[16px] font-semibold">{s.idea}</h2>
                  <ol className="mt-3 space-y-2">
                    {s.steps.map((x) => (
                      <li key={x.id} className="flex items-start gap-2.5 text-sm">
                        <span className={`mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full ${x.state === "done" ? "bg-signal-live text-white" : x.state === "failed" ? "bg-signal-fail text-white" : x.state === "running" ? "animate-spin border-2 border-sea border-t-transparent" : "border border-line"}`}>
                          {x.state === "done" && <Icon name="check" size={12} />}
                        </span>
                        <span><span className={x.state === "waiting" ? "text-ink-muted" : ""}>{x.label}</span>{x.detail && <span className="block text-xs text-ink-muted">{x.detail}</span>}</span>
                      </li>
                    ))}
                  </ol>
                  {s.error && <div className="mt-3"><Notice kind="error">{s.error}</Notice></div>}
                  {!!s.material_errors?.length && <p className="mt-2 text-xs text-signal-wait-ink">Could not read: {s.material_errors.join("; ")}</p>}
                  {!!s.search_errors?.length && <p className="mt-2 text-xs text-signal-wait-ink">Some searches failed: {s.search_errors.join("; ")}</p>}
                </section>
                {s.summary && (
                  <section className="rounded-xl border border-line bg-white p-5">
                    <h2 className="text-[16px] font-semibold">What the sources say</h2>
                    <p className="mt-0.5 text-xs text-ink-muted">A first pass by {s.model}. Check every claim in the source before you write it.</p>
                    <p className="mt-3 max-w-[75ch] text-[14.5px] leading-relaxed"><Cited text={s.summary} sources={s.sources} /></p>
                    {!!s.check?.length && (<>
                      <h3 className="mt-4 text-sm font-semibold">To verify before writing</h3>
                      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-ink-soft">{s.check.map((c, i) => <li key={i}><Cited text={c} sources={s.sources} /></li>)}</ul>
                    </>)}
                    {!!s.gaps?.length && (<>
                      <h3 className="mt-4 text-sm font-semibold">What the sources do not cover</h3>
                      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-ink-soft">{s.gaps.map((c, i) => <li key={i}>{c}</li>)}</ul>
                    </>)}
                  </section>
                )}
                {s.sources.length > 0 && (
                  <section className="rounded-xl border border-line bg-white">
                    <div className="flex items-center justify-between border-b border-line px-5 py-3">
                      <h2 className="text-[16px] font-semibold">Sources <span className="font-normal text-ink-muted">{kept} kept of {s.sources.length}</span></h2>
                      <span className="text-xs text-ink-muted">Kept sources go into the project&apos;s references.</span>
                    </div>
                    <ul className="divide-y divide-line">
                      {s.sources.map((x) => (
                        <li key={x.n} className={`flex gap-3 px-5 py-3 ${x.keep ? "" : "opacity-55"}`}>
                          <span className="w-6 shrink-0 pt-0.5 text-right text-xs tabular-nums text-ink-muted">{x.n}</span>
                          <div className="min-w-0 flex-1">
                            <a href={x.url || undefined} target="_blank" rel="noreferrer" className="text-sm font-medium hover:text-sea-dark">{x.title}</a>
                            <p className="text-xs text-ink-muted">
                              <span className={`mr-1.5 rounded px-1.5 py-px text-[11px] font-medium ${x.kind === "yours" ? "bg-sea-tint text-sea-dark" : "bg-line/60 text-ink-soft"}`}>{KIND[x.kind] || x.kind}</span>
                              {[x.authors.slice(0, 3).join(", "), x.year, x.venue, x.cited_by ? `cited ${x.cited_by} times` : null].filter(Boolean).join(", ")}
                            </p>
                            {x.snippet && <p className="mt-1 line-clamp-2 text-[13px] text-ink-soft">{x.snippet}</p>}
                          </div>
                          <label className="flex shrink-0 cursor-pointer items-start gap-1.5 pt-0.5 text-xs text-ink-soft">
                            <input type="checkbox" checked={x.keep} onChange={(e) => patch({ keep: { [x.n]: e.target.checked } })} className="accent-sea" />Keep
                          </label>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}
                {s.state === "ready" && <div className="flex justify-end"><Button onClick={() => setStep("Outline")}>Next</Button></div>}
              </div>
            )}

            {step === "Outline" && s && (
              <div className="space-y-5">
                <section className="space-y-3 rounded-xl border border-line bg-white p-5">
                  <div>
                    <label htmlFor="t" className="text-xs font-medium text-ink-muted">Working title</label>
                    <input id="t" value={s.title || ""} onChange={(e) => setS({ ...s, title: e.target.value })} onBlur={saveOutline}
                      className="mt-1 w-full rounded-lg border border-line px-3 py-2 text-[17px] font-semibold focus:border-sea focus:outline-none" />
                  </div>
                  <div>
                    <label htmlFor="a" className="text-xs font-medium text-ink-muted">The position the article takes</label>
                    <textarea id="a" rows={2} value={s.angle || ""} onChange={(e) => setS({ ...s, angle: e.target.value })} onBlur={saveOutline}
                      className="mt-1 w-full rounded-lg border border-line px-3 py-2 text-sm focus:border-sea focus:outline-none" />
                  </div>
                  {s.audience_suggested && <p className="text-xs text-ink-muted">Suggested reader: {s.audience_suggested}</p>}
                </section>
                <section className="rounded-xl border border-line bg-white">
                  <h2 className="border-b border-line px-5 py-3 text-[16px] font-semibold">Sections</h2>
                  <ol className="divide-y divide-line">
                    {s.outline.map((o, i) => (
                      <li key={i} className="flex gap-3 px-5 py-3">
                        <span className="pt-2 text-sm tabular-nums text-ink-muted">{i + 1}</span>
                        <div className="min-w-0 flex-1 space-y-1">
                          <input aria-label={`Heading ${i + 1}`} value={cap(o.heading)} onBlur={saveOutline}
                            onChange={(e) => setOutline(s.outline.map((x, j) => (j === i ? { ...x, heading: e.target.value } : x)))}
                            className="w-full rounded-md border border-transparent px-2 py-1 text-[15px] font-semibold hover:border-line focus:border-sea focus:outline-none" />
                          <textarea aria-label={`What section ${i + 1} argues`} rows={2} value={o.line} onBlur={saveOutline}
                            onChange={(e) => setOutline(s.outline.map((x, j) => (j === i ? { ...x, line: e.target.value } : x)))}
                            className="w-full resize-y rounded-md border border-transparent px-2 py-1 text-sm text-ink-soft hover:border-line focus:border-sea focus:outline-none" />
                          {!!o.sources?.length && <p className="px-2 text-xs text-ink-muted">Rests on <Cited text={`[${o.sources.join(", ")}]`} sources={s.sources} /></p>}
                        </div>
                        <div className="flex flex-col gap-1 pt-1">
                          <button aria-label="Move up" disabled={i === 0} onClick={() => { const o2 = [...s.outline]; [o2[i - 1], o2[i]] = [o2[i], o2[i - 1]]; setOutline(o2); patch({ outline: o2 }); }} className="rounded p-1 text-ink-muted hover:bg-paper disabled:opacity-30"><Icon name="down" size={14} className="rotate-180" /></button>
                          <button aria-label="Move down" disabled={i === s.outline.length - 1} onClick={() => { const o2 = [...s.outline]; [o2[i + 1], o2[i]] = [o2[i], o2[i + 1]]; setOutline(o2); patch({ outline: o2 }); }} className="rounded p-1 text-ink-muted hover:bg-paper disabled:opacity-30"><Icon name="down" size={14} /></button>
                          <button aria-label="Remove section" onClick={() => { const o2 = s.outline.filter((_, j) => j !== i); setOutline(o2); patch({ outline: o2 }); }} className="rounded p-1 text-ink-muted hover:bg-paper hover:text-signal-fail"><Icon name="close" size={14} /></button>
                        </div>
                      </li>
                    ))}
                  </ol>
                  <div className="border-t border-line px-5 py-2.5">
                    <button onClick={() => { const o2 = [...s.outline, { heading: "New section", line: "" }]; setOutline(o2); patch({ outline: o2 }); }}
                      className="inline-flex items-center gap-1 text-sm font-medium text-sea-dark hover:underline"><Icon name="plus" size={14} />Add a section</button>
                  </div>
                </section>
                <div className="flex justify-between">
                  <Button variant="quiet" onClick={() => setStep("Research")}>Back</Button>
                  <Button onClick={() => setStep("Create")}>Next</Button>
                </div>
              </div>
            )}

            {step === "Create" && s && (
              s.project ? (
                <section className="max-w-2xl rounded-xl border border-line bg-white p-6">
                  <p className="flex items-center gap-2 text-[16px] font-semibold"><Icon name="check" size={18} className="text-signal-live" />Project created</p>
                  <p className="mt-1 text-sm text-ink-soft">The folder holds the outline, the research brief and every source the search saved.</p>
                  {s.draft && (
                    <p className="mt-3 text-sm">
                      {s.draft.state === "running" ? "Writing a first draft of the Substack article with the local model, about two minutes." :
                        s.draft.state === "done" ? <>First draft written: <span className="font-mono text-xs">{s.draft.path}</span>. It is marked as an AI draft for you to rework.</> :
                        <span className="text-signal-fail">The draft stopped: {s.draft.error}</span>}
                    </p>
                  )}
                  <div className="mt-4 flex flex-wrap gap-2">
                    <Link href={`/studio/project?slug=${encodeURIComponent(s.project)}`} className="rounded-md bg-sea px-3.5 py-1.5 text-sm font-medium text-white hover:bg-sea-dark">Open the project</Link>
                    {s.draft?.path && <Link href={`/studio/explorer?open=${encodeURIComponent(s.draft.path)}`} className="rounded-md border border-line px-3.5 py-1.5 text-sm font-medium hover:border-ink-muted">Edit the draft</Link>}
                  </div>
                </section>
              ) : (
                <section className="max-w-2xl space-y-4 rounded-xl border border-line bg-white p-6">
                  <h2 className="text-[16px] font-semibold">Create “{s.title || s.idea}”</h2>
                  <fieldset>
                    <legend className="text-sm font-medium">Where will it go?</legend>
                    <div className="mt-2 grid gap-1.5 sm:grid-cols-2">
                      {PLATFORMS.filter((p) => p !== "linkedin_page" || !!caps.data?.platforms[p]).map((p) => (
                        <label key={p} className="flex cursor-pointer items-center gap-2.5 rounded-md px-1.5 py-1 text-sm hover:bg-paper">
                          <input type="checkbox" checked={plats.includes(p)} onChange={(e) => setPlats(e.target.checked ? [...plats, p] : plats.filter((x) => x !== p))} className="h-4 w-4 accent-sea" />
                          <PlatformLogo platform={p} size={18} />{platformName(p)}
                        </label>
                      ))}
                    </div>
                  </fieldset>
                  <label className="flex items-start gap-2.5 text-sm">
                    <input type="checkbox" checked={draft} onChange={(e) => setDraft(e.target.checked)} className="mt-0.5 h-4 w-4 accent-sea" />
                    <span>Write a first draft of the Substack article from the outline and the kept sources<span className="block text-xs text-ink-muted">Marked as an AI draft. Facts it cannot source are left as [CHECK] notes.</span></span>
                  </label>
                  <p className="text-xs text-ink-muted">Creates the project folder with a folder per platform, copies the {kept} kept sources into references, and writes the outline and the research brief.</p>
                  <div className="flex justify-between">
                    <Button variant="quiet" onClick={() => setStep("Outline")}>Back</Button>
                    <Button onClick={create} disabled={busy || !plats.length}>{busy ? "Creating" : "Create the project"}</Button>
                  </div>
                </section>
              )
            )}
          </div>
        </div>
      )}
    </>
  );
}
