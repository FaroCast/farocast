"use client";

// Guests: the people in your shows and clips, read from the clip log (where there is one), transcripts and posts, each fact with its source
// and your decision. Below, the shared graphs: export what a reader may see, import another desk's graph as a separate
// named graph, and search across both with every answer tagged with its graph.
import { useEffect, useState } from "react";
import { api } from "@/studio/api";
import { Icon } from "@/studio/icons";
import PlatformLogo from "@/studio/PlatformLogo";
import { Button, Notice, PageHeader, platformName, useApi } from "@/studio/ui";

type Counts = Record<string, Record<string, number>>;
type GuestRow = { key: string; name: string; aliases: string[]; note: string | null; status: string; readers: string[]; source: string; counts: Counts; proposed: number };
type Fact = { id: string; kind: string; value: string; url: string | null; ref: string | null; at: string | null; source: string; note: string | null; status: string };
type Perf = { words: string; platforms: { platform: string; postings: number; read: number; total_views: number; median_views: number | null }[];
  clips: { clip_id: string; title: string | null; show: string | null; postings: { platform: string; link: string; views: number | null; likes: number | null; age_days: number | null }[] }[];
  posts: { platform: string; url: string; title: string; status: string; impressions: number | null; views: number | null; reactions: number | null; comments: number | null }[] };
type Detail = GuestRow & { facts: Fact[]; performance: Perf };
type Graphs = { own: { name: string; title: string; readers: string[] | string; items: number; shared?: number }[];
  imported: { name: string; title: string; from: string | null; exported_at: string | null; imported_at: string | null; nodes: number }[]; instance: { id: string; name: string } };
type Hit = { graph: string; kind: string; type: string; label: string; text: string; source: string; private?: boolean; subgraph?: string };

const KINDS: [string, string][] = [["topic", "Speaks on"], ["quote", "Quotes"], ["appearance", "Appears in"], ["link", "Their own links"]];
const STATUS: Record<string, string> = { proposed: "To check", confirmed: "Confirmed", rejected: "Rejected" };
const pill = (s: string) => `rounded px-1.5 py-0.5 text-[11px] font-medium ${s === "confirmed" ? "bg-signal-live/10 text-signal-live" : s === "rejected" ? "bg-line/60 text-ink-muted" : "bg-signal-wait-tint text-signal-wait-ink"}`;

function GuestDetail({ k, onChange }: { k: string; onChange: () => void }) {
  const d = useApi<Detail>(`/api/guests/${k}`, [k]);
  const [err, setErr] = useState<string | null>(null);
  const [nf, setNf] = useState({ kind: "topic", value: "", url: "", at: "" });
  const [aliases, setAliases] = useState("");
  const [note, setNote] = useState("");
  useEffect(() => { if (d.data) { setAliases(d.data.aliases.join(", ")); setNote(d.data.note || ""); } }, [d.data]);
  const act = async (fn: () => Promise<unknown>) => { setErr(null); try { await fn(); d.reload(); onChange(); } catch (e) { setErr((e as Error).message); } };
  const patch = (body: Record<string, unknown>) => act(() => api(`/api/guests/${k}`, { method: "PATCH", body: JSON.stringify(body) }));
  const decide = (id: string, status: string) => act(() => api(`/api/guests/facts/${id}`, { method: "POST", body: JSON.stringify({ status }) }));
  const add = () => act(async () => {
    await api(`/api/guests/${k}/facts`, { method: "POST", body: JSON.stringify({ kind: nf.kind, value: nf.kind === "link" ? nf.url || nf.value : nf.value,
      url: nf.kind === "link" ? nf.url || nf.value : nf.url || null, at: nf.at || null }) });
    setNf({ kind: nf.kind, value: "", url: "", at: "" });
  });
  const g = d.data;
  if (d.error) return <Notice kind="error">{d.error}</Notice>;
  if (!g) return <p className="text-sm text-ink-muted">Opening the profile.</p>;
  const shared = g.readers.includes("*") ? "all" : g.readers.length ? "some" : "none";
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-[20px] font-semibold">{g.name} <span className={pill(g.status)}>{STATUS[g.status]}</span></h2>
          <p className="text-xs text-ink-muted">First found in {g.source}</p>
        </div>
        <div className="flex gap-2">
          {g.status !== "confirmed" && <Button onClick={() => patch({ status: "confirmed" })}>Confirm this person</Button>}
          {g.status !== "rejected" && <Button variant="quiet" onClick={() => patch({ status: "rejected" })}>Not a guest</Button>}
        </div>
      </div>
      {err && <Notice kind="error">{err}</Notice>}
      <section className="grid gap-3 rounded-xl border border-line bg-white px-5 py-4 md:grid-cols-2">
        <label className="text-sm">Other names, as transcripts write them
          <input value={aliases} onChange={(e) => setAliases(e.target.value)} onBlur={() => patch({ aliases: aliases.split(",").map((x) => x.trim()).filter(Boolean) })}
            className="mt-1 w-full rounded-md border border-line px-2 py-1.5" placeholder="first name, nickname" /></label>
        <label className="text-sm">Shared with
          <select value={shared} onChange={(e) => patch({ readers: e.target.value === "all" ? ["*"] : [] })} className="mt-1 w-full rounded-md border border-line bg-white px-2 py-1.5">
            <option value="none">Nobody, only you</option><option value="all">Anyone you send an export to</option>{shared === "some" && <option value="some">{g.readers.join(", ")}</option>}
          </select></label>
        <label className="text-sm md:col-span-2">Note
          <textarea value={note} onChange={(e) => setNote(e.target.value)} onBlur={() => patch({ note })} rows={2} className="mt-1 w-full rounded-md border border-line px-2 py-1.5" /></label>
      </section>

      {KINDS.map(([kind, label]) => {
        const fs = g.facts.filter((f) => f.kind === kind);
        return (
          <section key={kind}>
            <h3 className="mb-1.5 text-sm font-semibold">{label} <span className="font-normal text-ink-muted">{fs.filter((f) => f.status === "confirmed").length}</span></h3>
            {!fs.length && <p className="text-sm text-ink-muted">{kind === "link" ? "No links yet. Add the person's own pages yourself; Studio never guesses an address." : "None found yet."}</p>}
            <ul className="space-y-1.5">{fs.map((f) => (
              <li key={f.id} className={`rounded-lg border border-line bg-white px-3 py-2 text-sm ${f.status === "rejected" ? "opacity-60" : ""}`}>
                <div className="flex items-start justify-between gap-3">
                  <span className="min-w-0">{kind === "quote" ? <q>{f.value}</q> : f.url ? <a href={f.url} target="_blank" rel="noreferrer" className="hover:text-sea-dark">{f.value}</a> : f.value}
                    <span className="block text-xs text-ink-muted">{f.source}{f.at ? `, at ${f.at}` : ""}{f.note ? `. ${f.note}` : ""}</span></span>
                  <span className="flex shrink-0 items-center gap-1.5"><span className={pill(f.status)}>{STATUS[f.status]}</span>
                    {f.status !== "confirmed" && <button onClick={() => decide(f.id, "confirmed")} className="rounded p-1 text-ink-muted hover:bg-paper hover:text-signal-live" aria-label="Confirm"><Icon name="check" size={15} /></button>}
                    {f.status !== "rejected" && <button onClick={() => decide(f.id, "rejected")} className="rounded p-1 text-ink-muted hover:bg-paper hover:text-signal-fail" aria-label="Reject"><Icon name="close" size={15} /></button>}</span>
                </div>
              </li>))}</ul>
          </section>
        );
      })}

      <section className="rounded-xl border border-line bg-white px-5 py-4">
        <h3 className="text-sm font-semibold">Add what you know</h3>
        <div className="mt-2 grid gap-2 md:grid-cols-[9rem_1fr_7rem_auto]">
          <select value={nf.kind} onChange={(e) => setNf({ ...nf, kind: e.target.value })} className="rounded-md border border-line bg-white px-2 py-1.5 text-sm" aria-label="Kind">
            {KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          <input value={nf.kind === "link" ? nf.url : nf.value} onChange={(e) => setNf(nf.kind === "link" ? { ...nf, url: e.target.value } : { ...nf, value: e.target.value })}
            placeholder={nf.kind === "link" ? "https://their own page" : nf.kind === "quote" ? "Their words, as said" : "Text"} className="rounded-md border border-line px-2 py-1.5 text-sm" aria-label="Value" />
          <input value={nf.at} onChange={(e) => setNf({ ...nf, at: e.target.value })} placeholder="00:12:30" className="rounded-md border border-line px-2 py-1.5 text-sm" aria-label="Where in the recording" />
          <Button onClick={add} disabled={!(nf.kind === "link" ? nf.url : nf.value).trim()}>Add</Button>
        </div>
      </section>

      <section className="rounded-xl border border-line bg-white px-5 py-4">
        <h3 className="text-sm font-semibold">How their clips and posts did</h3>
        <p className="mt-1 text-sm text-ink-soft">{g.performance.words}</p>
        {!!g.performance.platforms.length && <table className="mt-2 w-full text-sm">
          <thead className="text-left text-xs text-ink-muted"><tr><th className="py-1 font-medium">Platform</th><th className="py-1 text-right font-medium">Postings</th>
            <th className="py-1 text-right font-medium">With numbers</th><th className="py-1 text-right font-medium">Views, all</th><th className="py-1 text-right font-medium">Views, typical</th></tr></thead>
          <tbody className="divide-y divide-line">{g.performance.platforms.map((p) => (
            <tr key={p.platform}><td className="py-1.5"><span className="flex items-center gap-1.5"><PlatformLogo platform={p.platform} size={15} />{platformName(p.platform)}</span></td>
              <td className="py-1.5 text-right tabular-nums">{p.postings}</td><td className="py-1.5 text-right tabular-nums">{p.read}</td>
              <td className="py-1.5 text-right tabular-nums">{p.total_views.toLocaleString()}</td><td className="py-1.5 text-right tabular-nums">{p.median_views == null ? "" : Math.round(p.median_views).toLocaleString()}</td></tr>))}</tbody>
        </table>}
        {!!g.performance.posts.length && <ul className="mt-3 space-y-1 text-sm">{g.performance.posts.map((p) => (
          <li key={p.url} className="flex items-center gap-2"><PlatformLogo platform={p.platform} size={15} /><a href={p.url} target="_blank" rel="noreferrer" className="line-clamp-1 hover:text-sea-dark">{p.title}</a>
            <span className="text-xs text-ink-muted">{p.impressions ?? p.views ?? ""}{p.impressions != null ? " impressions" : p.views != null ? " views" : ""}{p.status !== "confirmed" ? " (to check)" : ""}</span></li>))}</ul>}
      </section>
    </div>
  );
}

function SharedGraphs() {
  const gl = useApi<Graphs>("/api/graphs");
  const [reader, setReader] = useState("*");
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [replace, setReplace] = useState(false);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const download = async () => {
    try {
      const data = await api(`/api/graphs/export?reader=${encodeURIComponent(reader || "*")}`);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 1)], { type: "application/ld+json" }));
      a.download = `farocast-graph-${new Date().toISOString().slice(0, 10)}.jsonld`;
      a.click();
      URL.revokeObjectURL(a.href);
      setMsg({ kind: "ok", text: "Saved. Nothing was sent; give the file to the other desk yourself." });
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  };
  const doImport = async () => {
    if (!file) return;
    try {
      const data = JSON.parse(await file.text());
      const r = await api<{ nodes: number; replaced: boolean }>("/api/graphs/import", { method: "POST", body: JSON.stringify({ name, data, replace }) });
      setMsg({ kind: "ok", text: `Imported ${r.nodes} nodes as imported:${name}${r.replaced ? ", in place of the earlier one" : ""}. It stays apart from your own graphs.` });
      gl.reload();
    } catch (e) { setMsg({ kind: "error", text: e instanceof SyntaxError ? "That file is not JSON." : (e as Error).message }); }
  };
  const remove = async (n: string) => { await api(`/api/graphs/imported/${n.replace(/^imported:/, "")}`, { method: "DELETE" }); gl.reload(); };
  const search = async () => { try { setHits((await api<{ results: Hit[] }>(`/api/graphs/search?q=${encodeURIComponent(q)}`)).results); } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); } };
  return (
    <section className="mt-10 space-y-4">
      <div>
        <h2 className="text-[18px] font-semibold">Shared graphs</h2>
        <p className="text-[13.5px] text-ink-muted">Your writer graph (with the agent team), the post graph and the guests you share, as JSON-LD (schema.org, FOAF, SKOS, PROV-O). Each goes only to readers its sharing list names; private facts never leave. An imported graph keeps its own name and is never merged into yours.</p>
      </div>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-line bg-white px-5 py-4">
          <h3 className="text-sm font-semibold">Export</h3>
          <label className="mt-2 block text-sm">For which reader
            <input value={reader} onChange={(e) => setReader(e.target.value)} className="mt-1 w-full rounded-md border border-line px-2 py-1.5" aria-describedby="reader-help" /></label>
          <p id="reader-help" className="mt-1 text-xs text-ink-muted">* means anyone; a name exports what that reader is on the list for.{gl.data ? ` This desk: ${gl.data.instance.name}.` : ""}</p>
          <Button className="mt-3" onClick={download}>Download the export</Button>
        </div>
        <div className="rounded-xl border border-line bg-white px-5 py-4">
          <h3 className="text-sm font-semibold">Import another desk&apos;s graph</h3>
          <div className="mt-2 grid gap-2">
            <input type="file" accept=".json,.jsonld,application/json,application/ld+json" onChange={(e) => setFile(e.target.files?.[0] || null)} className="text-sm" aria-label="Graph file" />
            <input value={name} onChange={(e) => setName(e.target.value.toLowerCase())} placeholder="a short name, e.g. a-colleague" className="rounded-md border border-line px-2 py-1.5 text-sm" aria-label="Name for the imported graph" />
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} />Put it in place of an import with the same name</label>
            <Button onClick={doImport} disabled={!file || !/^[a-z0-9][a-z0-9-]{1,62}$/.test(name)}>Import</Button>
          </div>
        </div>
      </div>
      {gl.data && <div className="overflow-hidden rounded-xl border border-line bg-white">
        <table className="w-full text-sm">
          <thead className="border-b border-line text-left text-xs text-ink-muted"><tr><th className="px-4 py-2 font-medium">Graph</th><th className="px-2 py-2 font-medium">What it is</th>
            <th className="px-2 py-2 text-right font-medium">Items</th><th className="px-4 py-2 font-medium">Read by</th></tr></thead>
          <tbody className="divide-y divide-line">
            {gl.data.own.map((g) => <tr key={g.name}><td className="px-4 py-2 font-mono text-xs">{g.name}</td><td className="px-2 py-2">{g.title}</td>
              <td className="px-2 py-2 text-right tabular-nums">{g.items}</td><td className="px-4 py-2 text-ink-soft">{Array.isArray(g.readers) ? (g.readers.join(", ") || "you only") : g.readers}{g.shared != null ? `, ${g.shared} shared` : ""}</td></tr>)}
            {gl.data.imported.map((g) => <tr key={g.name}><td className="px-4 py-2 font-mono text-xs">{g.name}</td><td className="px-2 py-2">{g.title}{g.from ? `, from ${g.from}` : ""}</td>
              <td className="px-2 py-2 text-right tabular-nums">{g.nodes}</td><td className="px-4 py-2"><button onClick={() => remove(g.name)} className="text-xs text-signal-fail hover:underline">Remove</button></td></tr>)}
          </tbody>
        </table>
      </div>}
      <div className="rounded-xl border border-line bg-white px-5 py-4">
        <h3 className="text-sm font-semibold">Search across graphs</h3>
        <form onSubmit={(e) => { e.preventDefault(); search(); }} className="mt-2 flex gap-2">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="a person, a theme, a claim" className="min-w-0 flex-1 rounded-md border border-line px-2 py-1.5 text-sm" aria-label="Search" />
          <Button type="submit" disabled={!q.trim()}>Search</Button>
        </form>
        {hits && (hits.length ? <ul className="mt-3 divide-y divide-line">{hits.map((h, i) => (
          <li key={i} className="grid gap-2 py-2 text-sm md:grid-cols-[11rem_1fr]">
            <span className={`h-fit w-fit rounded px-1.5 py-0.5 font-mono text-[11px] ${h.graph.startsWith("imported:") ? "bg-signal-wait-tint text-signal-wait-ink" : "bg-sea-tint text-sea-dark"}`}>{h.graph}</span>
            <span className="min-w-0">{h.label}<span className="block text-xs text-ink-muted">{h.type}{h.text ? `, ${h.text.slice(0, 140)}` : ""}{h.source ? `. From ${h.source}` : ""}{h.private ? ". Private, never exported" : ""}</span></span>
          </li>))}</ul> : <p className="mt-2 text-sm text-ink-muted">Nothing in any graph holds all of those words.</p>)}
      </div>
    </section>
  );
}

export default function Guests() {
  const list = useApi<{ guests: GuestRow[]; sources_set: boolean; owner_names_set: boolean }>("/api/guests");
  const [sel, setSel] = useState<string | null>(null);
  const [show, setShow] = useState<"open" | "all">("open");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const rows = (list.data?.guests || []).filter((g) => show === "all" || g.status !== "rejected");
  useEffect(() => { if (!sel && rows.length) setSel(rows[0].key); }, [rows, sel]);
  const build = async () => {
    setBusy(true); setMsg(null);
    try {
      const n = await api<Record<string, number>>("/api/guests/build", { method: "POST" });
      setMsg(`Read again: ${n.guests} new people, ${n.appearances} appearances, ${n.quotes} quotes, ${n.topics} topics, ${n.links} links${n.transcripts ? `, from ${n.transcripts} transcripts` : ""}.`);
      list.reload();
    } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  };
  const add = async () => {
    const r = await api<GuestRow>("/api/guests", { method: "POST", body: JSON.stringify({ name: newName }) });
    setNewName(""); setSel(r.key); list.reload();
  };
  return (
    <>
      <PageHeader title="Guests" lead="The people in your shows and clips: what they speak on, their words with the place they said them, where they appear and how those clips did. Read from your transcripts, posts and clip log (where you keep one); you confirm each fact.">
        <Button variant="quiet" onClick={build} disabled={busy}><span className="inline-flex items-center gap-1.5"><Icon name="refresh" size={15} className={busy ? "animate-spin" : ""} />{busy ? "Reading" : "Read the sources again"}</span></Button>
      </PageHeader>
      {msg && <div className="mb-4"><Notice>{msg}</Notice></div>}
      {list.data && !list.data.owner_names_set && <div className="mb-4"><Notice>Set guests.owner_names in Settings to your own names as your transcripts and clip log write them, so you are not listed as a guest.</Notice></div>}
      {list.error && <Notice kind="error">{list.error}</Notice>}
      <div className="grid gap-6 lg:grid-cols-[17rem_minmax(0,1fr)]">
        <aside className="space-y-3">
          <div className="flex rounded-full border border-line bg-white p-0.5 text-sm" role="group" aria-label="Show">
            {(["open", "all"] as const).map((v) => <button key={v} onClick={() => setShow(v)} aria-pressed={show === v} className={`flex-1 rounded-full px-3 py-1 ${show === v ? "bg-ink text-white" : "text-ink-soft"}`}>{v === "open" ? "Guests" : "With rejected"}</button>)}
          </div>
          <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-white">
            {rows.map((g) => (
              <li key={g.key}><button onClick={() => setSel(g.key)} aria-current={sel === g.key}
                className={`flex w-full items-start justify-between gap-2 px-3 py-2.5 text-left text-sm ${sel === g.key ? "bg-sea-tint/60" : "hover:bg-paper"}`}>
                <span className="min-w-0"><span className="block truncate font-medium">{g.name}</span>
                  <span className="text-xs text-ink-muted">{(g.counts.appearance?.confirmed || 0) + (g.counts.appearance?.proposed || 0)} appearances{g.proposed ? `, ${g.proposed} to check` : ""}</span></span>
                <span className={pill(g.status)}>{STATUS[g.status]}</span>
              </button></li>))}
            {!rows.length && <li className="px-3 py-4 text-sm text-ink-muted">No guests yet. Read the sources, or add a person below.</li>}
          </ul>
          <form onSubmit={(e) => { e.preventDefault(); if (newName.trim().length > 1) add(); }} className="flex gap-2">
            <input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="Add a person by name" className="min-w-0 flex-1 rounded-md border border-line px-2 py-1.5 text-sm" aria-label="New guest name" />
            <Button type="submit" variant="quiet" disabled={newName.trim().length < 2}>Add</Button>
          </form>
        </aside>
        <div className="min-w-0">{sel ? <GuestDetail k={sel} onChange={list.reload} /> : <p className="text-sm text-ink-muted">Pick a person.</p>}</div>
      </div>
      <SharedGraphs />
    </>
  );
}
