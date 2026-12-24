"use client";

import { useCallback, useEffect, useState } from "react";
import { api, API_BASE } from "@/studio/api";
import { Button, fmtDate, Notice, PageHeader, StatusPill, useApi } from "@/studio/ui";

type Row = { id: string; title: string | null; second_line: string | null; kind: string | null; seconds: number | null; show: string | null; speaker: string | null; mood: string | null;
  language: string | null; version: number; permission: string; condition: string | null; permission_by: string | null; to_check: string | null; posted: string[] };
type Plat = Record<string, { label: string; upload_url: string | null; accounts: string[]; note: string | null }>;
type List = { total: number; all: number; clips: Row[]; counts: Record<string, number>; facets: Record<string, string[]>; postings: number; due: number; platforms: Plat; has_list: boolean };
type Reading = { read_at: string; age_days: number; slot: number | null; source: string } & Record<string, number | string | null>;
type Posting = { id: string; platform: string; account: string; version: number; posted_at: string; link: string; title_as_posted: string | null; status: string; claim: string | null; claim_by: string | null; note: string | null; readings: Reading[]; due: number | null };
type Detail = Row & { recorded: string | null; full_show: string | null; article_substack: string | null; article_medium: string | null; music: string | null; music_credit: string | null; first_words: string | null; question: string | null;
  has_film: boolean; has_cover: boolean; text: string | null; film: string | null; versions: { version: number; sha256: string; since: string }[]; postings: Posting[] };
type Due = { posting: string; clip: string; title: string; platform: string; account: string; link: string; slot: number; age_days: number; missed: number[] };

const input = "rounded-md border border-line bg-white px-2.5 py-1.5 text-sm";
const PAGE = 50;
const clock = (s: number | null) => (s == null ? "" : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`);
const FACET: Record<string, string> = { kind: "Length", show: "Show", speaker: "Speaker", mood: "Mood", language: "Language" };
const NUM: [string, string][] = [["views", "Views"], ["engaged_views", "Engaged views"], ["reach", "Reach"], ["cover_click_rate", "Cover clicks %"], ["avg_seconds", "Average seconds"], ["watched_share", "Watched %"], ["skipped_3s", "Skipped in 3 s %"],
  ["likes", "Likes"], ["comments", "Comments"], ["shares", "Shares"], ["saves", "Saves"], ["follows", "Follows"], ["article_clicks", "Article clicks"]];

export default function ClipsPage() {
  const [f, setF] = useState<Record<string, string>>({});
  const [q, setQ] = useState("");
  const [page, setPage] = useState(0);
  const query = new URLSearchParams({ ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)), ...(q ? { q } : {}), limit: String(PAGE), offset: String(page * PAGE) }).toString();
  const { data, error, reload } = useApi<List>(`/api/clips?${query}`);
  const [pick, setPick] = useState<string[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: string) => { setF({ ...f, [k]: v }); setPage(0); setPick([]); };
  const say = (text: string, kind: "ok" | "error" = "ok") => setMsg({ kind, text });
  const run = async (path: string, done: (r: Record<string, number> & { folder?: string }) => string) => {
    setBusy(true); setMsg(null);
    try { say(done(await api(path, { method: "POST" }))); reload(); } catch (e) { say((e as Error).message, "error"); } finally { setBusy(false); }
  };
  const all = data?.clips.map((c) => c.id) || [];
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Clips" lead="Which clips exist, whether each may be posted, where it went up, and how it did after 1, 3, 7, 28 and 90 days. Nothing is uploaded from here.">
        <Button variant="quiet" disabled={busy} onClick={() => run("/api/clips/export", (r) => `${r.postings} postings and ${r.readings} readings written to ${r.folder}.`)}>Write CSV</Button>
        <Button disabled={busy || !data?.has_list} onClick={() => run("/api/clips/import", (r) => `${r.rows} clips read: ${r.new_clips} new, ${r.new_versions} new versions, ${r.changed} changed, ${r.kept_decisions} decisions of yours kept.`)}>{busy ? "Working" : "Read the clip list"}</Button>
      </PageHeader>
      <div className="space-y-4">
        {error && <Notice kind="error">{error}</Notice>}
        {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
        {data && !data.has_list && <Notice>Name your list of clips under Settings, clips, import_csv. Then read it here.</Notice>}
        {data && <DueBox n={data.due} platforms={data.platforms} onDone={reload} />}
        <div className="flex flex-wrap gap-2">
          {[["", "All", data?.all], ["yes", "May be posted", data?.counts.yes], ["open", "Not decided", data?.counts.open], ["held", "Held", data?.counts.held], ["no", "Not allowed", data?.counts.no]].map(([v, l, n]) => (
            <button key={String(l)} aria-pressed={(f.permission || "") === v} onClick={() => set("permission", String(v))} className={`rounded-full border px-3 py-1 text-sm ${(f.permission || "") === v ? "border-sea bg-sea-tint font-semibold text-sea-dark" : "border-line bg-white text-ink-soft hover:border-ink-muted"}`}>{l} <span className="tabular-nums">{n ?? ""}</span></button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <input aria-label="Search clips" placeholder="Search titles and first words" value={q} onChange={(e) => { setQ(e.target.value); setPage(0); setPick([]); }} className={`min-w-56 flex-1 ${input}`} />
          {data && Object.entries(FACET).map(([k, l]) => (data.facets[k] || []).length > 1 && (
            <select key={k} aria-label={l} value={f[k] || ""} onChange={(e) => set(k, e.target.value)} className={`max-w-44 ${input}`}><option value="">{l}: all</option>{data.facets[k].map((v) => <option key={v}>{v}</option>)}</select>
          ))}
          <select aria-label="Not posted on" value={f.not_on || ""} onChange={(e) => set("not_on", e.target.value)} className={input}><option value="">Posted or not</option>{Object.entries(data?.platforms || {}).map(([k, p]) => <option key={k} value={k}>Not yet on {p.label}</option>)}</select>
        </div>
        {!!pick.length && <Bulk ids={pick} onDone={(t) => { setPick([]); say(t); reload(); }} onError={(t) => say(t, "error")} />}
        <div className="overflow-x-auto rounded-lg border border-line bg-white">
          <table className="w-full text-sm"><thead className="bg-paper text-left text-ink-soft"><tr>
            <th className="w-8 px-3 py-2"><input type="checkbox" aria-label="Choose all on this page" checked={!!all.length && all.every((i) => pick.includes(i))} onChange={(e) => setPick(e.target.checked ? all : [])} /></th>
            <th className="px-3 py-2 font-medium">Clip</th><th className="px-3 py-2 font-medium">Length</th><th className="px-3 py-2 font-medium">Mood</th><th className="px-3 py-2 font-medium">Permission</th><th className="px-3 py-2 font-medium">Posted on</th></tr></thead>
            <tbody>{data?.clips.map((c) => (
              <tr key={c.id} className={`border-t border-line align-top ${open === c.id ? "bg-sea-tint/50" : ""}`}>
                <td className="px-3 py-2"><input type="checkbox" aria-label={`Choose ${c.title || c.id}`} checked={pick.includes(c.id)} onChange={() => setPick(pick.includes(c.id) ? pick.filter((x) => x !== c.id) : [...pick, c.id])} /></td>
                <td className="px-3 py-2"><button onClick={() => setOpen(c.id)} className="text-left font-medium text-sea-dark underline-offset-2 hover:underline">{c.title || c.id}</button><span className="block text-xs text-ink-muted">{[c.speaker, c.show].filter(Boolean).join(", ")}</span></td>
                <td className="whitespace-nowrap px-3 py-2 tabular-nums">{clock(c.seconds)}</td><td className="px-3 py-2">{c.mood}</td>
                <td className="px-3 py-2"><StatusPill status={c.permission} />{c.condition && <span className="block max-w-[16rem] text-xs text-ink-muted">{c.condition}</span>}</td>
                <td className="px-3 py-2">{c.posted.map((p) => data.platforms[p]?.label || p).join(", ")}</td></tr>))}</tbody></table>
          {data && !data.clips.length && <p className="px-4 py-5 text-sm text-ink-muted">{data.all ? "No clip fits these filters." : "The log is empty."}</p>}
        </div>
        {data && data.total > PAGE && <div className="flex items-center gap-3 text-sm"><Button variant="quiet" disabled={!page} onClick={() => { setPage(page - 1); setPick([]); }}>Back</Button><span className="tabular-nums">{page * PAGE + 1} to {Math.min(data.total, (page + 1) * PAGE)} of {data.total}</span><Button variant="quiet" disabled={(page + 1) * PAGE >= data.total} onClick={() => { setPage(page + 1); setPick([]); }}>Next</Button></div>}
      </div>
      {open && data && <ClipPanel key={open} id={open} platforms={data.platforms} onClose={() => setOpen(null)} onChange={reload} />}
    </div>
  );
}

function Bulk({ ids, onDone, onError }: { ids: string[]; onDone: (t: string) => void; onError: (t: string) => void }) {
  const [p, setP] = useState("yes");
  const [why, setWhy] = useState("");
  const go = async () => { try { const r = await api<{ changed: number }>("/api/clips/permission", { method: "POST", body: JSON.stringify({ clip_ids: ids, permission: p, condition: why || null }) }); onDone(`Permission set for ${r.changed} clip${r.changed > 1 ? "s" : ""}.`); } catch (e) { onError((e as Error).message); } };
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-sea bg-sea-tint px-4 py-2.5 text-sm"><b>{ids.length > 1 ? `${ids.length} clips` : "This clip"}</b>
      <select aria-label="Permission" value={p} onChange={(e) => setP(e.target.value)} className={input}><option value="yes">may be posted</option><option value="held">is held</option><option value="no">is not allowed</option><option value="open">is not decided</option></select>
      <input aria-label="Condition or reason" value={why} onChange={(e) => setWhy(e.target.value)} placeholder={p === "held" ? "What does it wait for?" : p === "yes" ? "Only if ... (optional)" : "Why? (optional)"} className={`min-w-52 flex-1 ${input}`} /><Button onClick={go}>Set</Button></div>
  );
}

function Numbers({ posting, onDone }: { posting: string; onDone: () => void }) {
  const [v, setV] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const save = async () => { setErr(null); try { await api(`/api/clips/postings/${posting}/readings`, { method: "POST", body: JSON.stringify({ values: Object.fromEntries(Object.entries(v).filter(([, x]) => x !== "").map(([k, x]) => [k, Number(x)])) }) }); setV({}); onDone(); } catch (e) { setErr((e as Error).message); } };
  return (
    <div className="mt-2 space-y-2"><div className="grid grid-cols-2 gap-2 sm:grid-cols-4">{NUM.map(([k, l]) => <label key={k} className="text-xs text-ink-soft">{l}<input type="number" min={0} step="any" value={v[k] || ""} onChange={(e) => setV({ ...v, [k]: e.target.value })} className={`mt-0.5 w-full ${input}`} /></label>)}</div>
      <p className="text-xs text-ink-muted">Leave a field empty when the platform does not show the number. Empty is not zero.</p>{err && <Notice kind="error">{err}</Notice>}<Button variant="quiet" onClick={save}>Save these numbers</Button></div>
  );
}

function DueBox({ n, platforms, onDone }: { n: number; platforms: Plat; onDone: () => void }) {
  const { data, reload } = useApi<{ due: Due[]; connections_on_but_not_built: string[] }>("/api/clips/due", [n]);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [day, setDay] = useState(() => new Date().toLocaleDateString("en-CA"));
  const send = async (file: File | undefined) => {
    if (!file) return;
    const b = new FormData(); b.append("file", file); b.append("read_on", day);
    try {
      const r = await api<{ added: number; known: number; no_such_link: string[]; refused: string[]; left_out: string[] }>("/api/clips/readings/import", { method: "POST", body: b });
      setMsg({ kind: r.refused.length ? "error" : "ok", text: `${r.added} readings added, ${r.known} known already.${r.no_such_link.length ? ` ${r.no_such_link.length} links are not in the log.` : ""}${r.refused.length ? ` Not taken: ${r.refused.slice(0, 3).join("; ")}.` : ""}${r.left_out.length ? ` Columns not used: ${r.left_out.join(", ")}.` : ""}` });
      reload(); onDone();
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  };
  return (
    <details className="rounded-lg border border-line bg-white px-4 py-3 text-sm"><summary className="cursor-pointer"><b>{n}</b> posted clip{n === 1 ? "" : "s"} due for a reading</summary>
      <div className="mt-3 space-y-3">
        {data?.due.map((d) => <div key={d.posting} className="border-t border-line pt-3"><a href={d.link} target="_blank" rel="noreferrer" className="font-medium text-sea-dark underline">{d.title || d.clip}</a> <span className="text-ink-muted">{platforms[d.platform]?.label || d.platform}, {d.account}, day {d.slot} (now {d.age_days} days old){d.missed.length ? `. Missed: day ${d.missed.join(", ")}` : ""}</span><Numbers posting={d.posting} onDone={() => { reload(); onDone(); }} /></div>)}
        {!!data?.connections_on_but_not_built.length && <Notice>Reading from {data.connections_on_but_not_built.join(", ")} is not built yet. Enter the numbers here or read a file.</Notice>}
        <div className="flex flex-wrap items-end gap-3 border-t border-line pt-3"><label>Numbers from a CSV file<input type="file" accept=".csv,text/csv" onChange={(e) => { send(e.target.files?.[0]); e.target.value = ""; }} className="mt-1 block text-sm" /></label>
          <label>They were read on<input type="date" value={day} onChange={(e) => setDay(e.target.value)} className={`mt-1 block ${input}`} /></label><p className="max-w-[44ch] text-xs text-ink-muted">Rows are matched by the link of the post. Save an Excel export as CSV first.</p></div>
        {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      </div></details>
  );
}

function ClipPanel({ id, platforms, onClose, onChange }: { id: string; platforms: Plat; onClose: () => void; onChange: () => void }) {
  const { data: c, error, reload } = useApi<Detail>(`/api/clips/detail/${encodeURIComponent(id)}`);
  const [err, setErr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const close = useCallback((e: KeyboardEvent) => { if (e.key === "Escape") onClose(); }, [onClose]);
  useEffect(() => { window.addEventListener("keydown", close); return () => window.removeEventListener("keydown", close); }, [close]);
  const done = () => { reload(); onChange(); };
  const patch = async (p: string, b: object) => { setErr(null); try { await api(`/api/clips/postings/${p}`, { method: "PATCH", body: JSON.stringify(b) }); done(); } catch (e) { setErr((e as Error).message); } };
  const file = (w: string) => `${API_BASE}/api/clips/file/${encodeURIComponent(id)}/${w}`;
  return (
    <aside role="dialog" aria-label="Clip" className="fixed inset-y-0 right-0 z-30 w-full max-w-2xl overflow-y-auto border-l border-line bg-paper p-5 shadow-xl">
      <div className="mb-4 flex items-start justify-between gap-3"><div><h2 className="text-xl font-semibold">{c?.title || id}</h2><p className="text-sm text-ink-soft">{c?.second_line}</p></div><Button variant="quiet" onClick={onClose} autoFocus>Close</Button></div>
      {(error || err) && <Notice kind="error">{error || err}</Notice>}
      {c && <div className="space-y-5 text-sm">
        {c.has_film ? <video controls preload="metadata" poster={c.has_cover ? file("cover") : undefined} src={file("film")} className="max-h-[26rem] w-full rounded-lg bg-ink" />
          : <>{c.has_cover &&
            // eslint-disable-next-line @next/next/no-img-element
            <img src={file("cover")} alt={`Cover of ${c.title}`} className="max-h-72 rounded-lg" />}<Notice>The film is not on this computer. It may lie on a drive: {c.film}</Notice></>}
        <p className="flex flex-wrap items-center gap-2"><StatusPill status={c.permission} />{c.condition}{c.permission_by && <span className="text-ink-muted">set by {c.permission_by}</span>}</p>
        {c.to_check && <Notice>To check first: {c.to_check}</Notice>}
        <dl className="grid grid-cols-[8rem_1fr] gap-x-3 gap-y-1">{([["Length", clock(c.seconds)], ["Speaker", c.speaker], ["Show", c.show], ["Language", c.language], ["Mood", c.mood], ["Music", c.music], ["Credit", c.music_credit], ["First words", c.first_words], ["Closing question", c.question], ["Full episode", c.full_show], ["Version", `${c.version}${c.versions.length > 1 ? ` (${c.versions.length} kept)` : ""}`]] as [string, string | null][]).filter(([, v]) => v).map(([k, v]) => <div key={k} className="contents"><dt className="text-ink-muted">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>)}</dl>
        {c.text && <div><div className="mb-1 flex items-center justify-between"><h3 className="font-semibold">Post text</h3><Button variant="quiet" onClick={async () => { await navigator.clipboard.writeText(c.text!); setCopied(true); }}>{copied ? "Copied" : "Copy"}</Button></div><pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded-md border border-line bg-white p-3 font-sans">{c.text}</pre></div>}
        <section><h3 className="mb-2 text-base font-semibold">Where it went up</h3>
          {!c.postings.length && <p className="text-ink-muted">Nowhere yet.</p>}
          <ul className="space-y-3">{c.postings.map((p) => (
            <li key={p.id} className="rounded-lg border border-line bg-white p-3"><a href={p.link} target="_blank" rel="noreferrer" className="font-medium text-sea-dark underline">{platforms[p.platform]?.label || p.platform}, {p.account}</a> <span className="text-ink-muted">{fmtDate(p.posted_at, true)}, version {p.version}{p.status === "taken_down" ? ", taken down" : ""}</span>
              {p.claim && p.claim !== "none" && <p className="text-signal-fail">Music claim: {p.claim}{p.claim_by ? ` (${p.claim_by})` : ""}</p>}
              {!!p.readings.length && <ul className="mt-1 text-ink-soft">{p.readings.map((r, i) => <li key={i}>Day {Math.floor(r.age_days)}: {NUM.filter(([k]) => r[k] != null).map(([k, l]) => `${l} ${r[k]}`).join(", ")} <span className="text-ink-muted">({r.source})</span></li>)}</ul>}
              <div className="mt-2 flex flex-wrap gap-3 text-sea-dark">{p.status === "posted" && <button className="hover:underline" onClick={() => patch(p.id, { status: "taken_down" })}>It was taken down</button>}{p.claim !== "claimed" && <button className="hover:underline" onClick={() => patch(p.id, { claim: "claimed" })}>The music was claimed</button>}</div>
              <details className="mt-1" open={!!p.due}><summary className="cursor-pointer text-sea-dark">{p.due ? `Numbers for day ${p.due} are due` : "Enter numbers"}</summary><Numbers posting={p.id} onDone={done} /></details></li>))}</ul>
          <PostForm c={c} platforms={platforms} onDone={done} /></section>
        <section><h3 className="mb-2 text-base font-semibold">Permission</h3><Bulk ids={[c.id]} onDone={done} onError={setErr} /></section>
      </div>}
    </aside>
  );
}

function PostForm({ c, platforms, onDone }: { c: Detail; platforms: Plat; onDone: () => void }) {
  const first = Object.keys(platforms)[0] || "";
  const [f, setF] = useState({ platform: first, account: platforms[first]?.accounts[0] || "", link: "", posted_at: "", condition_met: false });
  const [err, setErr] = useState<string | null>(null);
  const p = platforms[f.platform];
  const save = async () => { setErr(null); try { await api(`/api/clips/detail/${encodeURIComponent(c.id)}/postings`, { method: "POST", body: JSON.stringify(f) }); setF({ ...f, link: "", posted_at: "", condition_met: false }); onDone(); } catch (e) { setErr((e as Error).message); } };
  if (c.permission !== "yes") return <div className="mt-3"><Notice>This clip may not be posted until you set the permission to yes.</Notice></div>;
  return (
    <form className="mt-3 grid gap-3 rounded-lg border border-line bg-white p-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <p className="font-medium sm:col-span-2">You posted it? Write it down.</p>
      <label>Platform<select value={f.platform} onChange={(e) => setF({ ...f, platform: e.target.value, account: platforms[e.target.value]?.accounts[0] || "" })} className={`mt-1 w-full ${input}`}>{Object.entries(platforms).map(([k, x]) => <option key={k} value={k}>{x.label}</option>)}</select></label>
      <label>Account<input required list="clip-accounts" value={f.account} onChange={(e) => setF({ ...f, account: e.target.value })} className={`mt-1 w-full ${input}`} /><datalist id="clip-accounts">{p?.accounts.map((a) => <option key={a} value={a} />)}</datalist></label>
      <label>Link of the live clip<input required type="url" value={f.link} onChange={(e) => setF({ ...f, link: e.target.value })} className={`mt-1 w-full ${input}`} /></label>
      <label>When did it go up?<input required type="datetime-local" value={f.posted_at} onChange={(e) => setF({ ...f, posted_at: e.target.value })} className={`mt-1 w-full ${input}`} /></label>
      {c.condition && <label className="flex items-start gap-2 sm:col-span-2"><input type="checkbox" checked={f.condition_met} onChange={(e) => setF({ ...f, condition_met: e.target.checked })} className="mt-1" />Done: {c.condition}</label>}
      {p?.note && <p className="text-xs text-ink-muted sm:col-span-2">{p.note}</p>}
      {err && <div className="sm:col-span-2"><Notice kind="error">{err}</Notice></div>}
      <div className="flex items-center gap-3 sm:col-span-2"><Button type="submit">Log it</Button>{p?.upload_url && <a href={p.upload_url} target="_blank" rel="noreferrer" className="text-sea-dark underline">Open {p.label}</a>}</div>
    </form>
  );
}
