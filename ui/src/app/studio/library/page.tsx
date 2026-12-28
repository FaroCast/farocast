"use client";

import { useCallback, useEffect, useState } from "react";
import { api, API_BASE } from "@/studio/api";
import { Button, fmtDate, Notice, PageHeader, useApi } from "@/studio/ui";

type Row = { key: string; kind: string; clip: string | null; title: string; people: string[]; show: string | null; date: string | null; credit: string | null; permission: string; topics: string[];
  private: boolean; files: "here" | "away" | "gone" | "none"; match: string | null; excerpt: string | null };
type List = { total: number; all: number; items: Row[]; kinds: Record<string, string>; permissions: Record<string, string>; counts: Record<string, number>;
  facets: { person: string[]; topic: string[]; permission: string[] }; roots: { name: string; there: boolean }[]; files: string[]; folders: number };
type Place = { id: string; root: string; path: string; role: string; size: number | null; state: string; seen_at: string | null; shows: string };
type Item = Row & { channel: string | null; url: string | null; permission_note: string | null; licence: string | null; licence_proof: string | null; starts: number | null; ends: number | null;
  said: string | null; english: string | null; shows: string | null; language: string | null; notes: string | null; checked: boolean; added_on: string; added_by: string; cannot_show: string | null;
  contains: string[]; in_clips: string[]; places: Place[]; used_in: { where: string; item: string | null; link: string | null; date: string | null }[]; extra: Record<string, unknown> };

const input = "rounded-md border border-line bg-white px-2.5 py-1.5 text-sm";
const link = "text-sea-dark underline-offset-2 hover:underline";
const PAGE = 40;
const clock = (s: number | null) => (s == null ? "" : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`);
const HOW: Record<string, string> = { spelling: "Spelt differently", part: "Inside a word", some: "Only some of the words" };
const FILES: Record<string, string> = { here: "File is here", away: "Drive not plugged in", gone: "File is missing", none: "No file" };
const STATE: Record<string, string> = { seen: "here", missing: "missing", not_reachable: "drive not plugged in" };
const TONE: Record<string, string> = { own: "bg-signal-live/10 text-signal-live", free: "bg-signal-live/10 text-signal-live", credit: "bg-signal-live/10 text-signal-live", granted: "bg-signal-live/10 text-signal-live",
  excerpt: "bg-signal-wait/15 text-signal-wait-ink", held: "bg-signal-wait/15 text-signal-wait-ink", no: "bg-signal-fail/10 text-signal-fail", unknown: "bg-line/60 text-ink-soft" };
const list = (t: string) => t.split("|").map((x) => x.trim()).filter(Boolean);

function Permission({ p, names }: { p: string; names: Record<string, string> }) {
  return <span className={`inline-flex items-center whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium ${TONE[p] || TONE.unknown}`}>{names[p] || p}</span>;
}

export default function LibraryPage() {
  const [q, setQ] = useState("");
  const [ask, setAsk] = useState("");
  const [f, setF] = useState<Record<string, string>>({});
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  useEffect(() => { const t = setTimeout(() => { setAsk(q); setPage(0); }, 250); return () => clearTimeout(t); }, [q]);
  useEffect(() => { const k = new URLSearchParams(window.location.search).get("item"); if (k) setOpen(k); }, []);
  const query = new URLSearchParams({ ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)), ...(ask ? { q: ask } : {}), limit: String(PAGE), offset: String(page * PAGE) }).toString();
  const { data, error, reload } = useApi<List>(`/api/materials?${query}`);
  const set = (k: string, v: string) => { setF({ ...f, [k]: v }); setPage(0); };
  const run = async (path: string, done: (r: Record<string, number> & { look_alike?: string[]; not_there?: string[] }) => string) => {
    setBusy(true); setMsg(null);
    try { setMsg({ kind: "ok", text: done(await api(path, { method: "POST" })) }); reload(); } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); } finally { setBusy(false); }
  };
  const away = data?.roots.filter((r) => !r.there).map((r) => r.name) || [];
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Library" lead="Film clips, songs, photos, recordings, sources and notes that were found once, so that nobody has to search for them again. Agents look here before they look on the web.">
        {!!data?.files.length && <Button variant="quiet" disabled={busy} onClick={() => run("/api/materials/import", (r) => `${r.rows} items read: ${r.new} new, ${r.changed} changed, ${r.kept_yours} of your own changes kept.${r.look_alike?.length ? ` Look alike: ${r.look_alike.slice(0, 4).join("; ")}.` : ""}`)}>Read my list</Button>}
        {!!data?.folders && <Button variant="quiet" disabled={busy} onClick={() => run("/api/materials/scan", (r) => `${r.files} files seen: ${r.new} new items, ${r.places} new places, ${r.moved} moved.${r.not_there?.length ? ` Not there now: ${r.not_there.join(", ")}.` : ""}`)}>Scan my folders</Button>}
        <Button onClick={() => setAdding(!adding)} aria-expanded={adding}>{adding ? "Close the form" : "Add an item"}</Button>
      </PageHeader>
      <div className="space-y-4">
        {error && <Notice kind="error">{error}</Notice>}
        {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
        {!!away.length && <Notice>Not plugged in: {away.join(", ")}. Its items can be found, but their files cannot be opened now.</Notice>}
        {adding && data && <AddForm kinds={data.kinds} permissions={data.permissions} onDone={(k, alike) => { setAdding(false); setMsg({ kind: "ok", text: `Added.${alike.length ? ` ${alike.join("; ")}.` : ""}` }); reload(); setOpen(k); }} />}
        <input aria-label="Search the library" placeholder="Search titles, people, words that are said, topics and notes. Spelling may vary." value={q} onChange={(e) => setQ(e.target.value)} className={`w-full !py-2.5 !text-[15px] ${input}`} />
        <div className="flex flex-wrap gap-2">
          {[["", "Everything", data?.all] as const, ...Object.entries(data?.kinds || {}).filter(([k]) => data!.counts[k] || f.kind === k).map(([k, l]) => [k, l, data!.counts[k] || 0] as const)].map(([v, l, n]) => (
            <button key={v || "all"} aria-pressed={(f.kind || "") === v} onClick={() => set("kind", v)} className={`rounded-full border px-3 py-1 text-sm ${(f.kind || "") === v ? "border-sea bg-sea-tint font-semibold text-sea-dark" : "border-line bg-white text-ink-soft hover:border-ink-muted"}`}>{l} <span className="tabular-nums">{n ?? ""}</span></button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {([["person", "People"], ["topic", "Topic"]] as const).map(([k, l]) => <select key={k} aria-label={l} value={f[k] || ""} onChange={(e) => set(k, e.target.value)} className={`max-w-52 ${input}`}><option value="">{l}: all</option>
            {Array.from(new Set([...(f[k] ? [f[k]] : []), ...(data?.facets[k] || [])])).map((v) => <option key={v}>{v}</option>)}</select>)}
          <select aria-label="Permission" value={f.permission || ""} onChange={(e) => set("permission", e.target.value)} className={input}><option value="">Permission: all</option>{Object.entries(data?.permissions || {}).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
          <label className="flex items-center gap-2"><input type="checkbox" checked={!!f.available} onChange={(e) => set("available", e.target.checked ? "true" : "")} />Only files that are here now</label>
          <button className={`ml-auto ${link}`} disabled={busy} onClick={() => run("/api/materials/look", (r) => `${r.seen} files are there, ${r.missing} are missing, ${r.not_reachable} lie on a drive that is not plugged in.`)}>Check the files</button>
        </div>
        <ul className="divide-y divide-line rounded-lg border border-line bg-white">
          {data?.items.map((r) => (
            <li key={r.key} className={`px-4 py-3 text-sm ${open === r.key ? "bg-sea-tint/50" : ""}`}>
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <button onClick={() => setOpen(r.key)} className={`text-left text-[15px] font-medium ${link}`}>{r.title}</button>
                <span className="flex items-center gap-2 text-xs text-ink-muted">{r.match && HOW[r.match]}{r.private && <span className="rounded bg-ink px-1.5 py-0.5 font-medium text-white">Private</span>}<Permission p={r.permission} names={data.permissions} /></span>
              </div>
              <p className="text-ink-muted">{[data.kinds[r.kind], r.people.slice(0, 3).join(", "), r.show, r.date && !r.show?.includes(r.date) ? r.date : "", FILES[r.files]].filter(Boolean).join(", ")}</p>
              {r.excerpt && <p className="mt-1 text-ink-soft">{r.excerpt}</p>}
              {!!r.topics.length && <p className="mt-1.5 flex flex-wrap gap-1.5">{r.topics.slice(0, 8).map((t) => <button key={t} onClick={() => set("topic", t)} className="rounded bg-paper px-1.5 py-0.5 text-xs text-ink-soft hover:bg-line/60">{t}</button>)}</p>}
            </li>
          ))}
          {data && !data.items.length && <li className="px-4 py-5 text-sm text-ink-muted">{ask || Object.values(f).some(Boolean) ? "Nothing fits. Try fewer words or take a filter away." : "The library is empty. Add an item, or name a list under Settings, library, import_files."}</li>}
        </ul>
        {data && data.total > PAGE && <div className="flex items-center gap-3 text-sm"><Button variant="quiet" disabled={!page} onClick={() => setPage(page - 1)}>Back</Button><span className="tabular-nums">{page * PAGE + 1} to {Math.min(data.total, (page + 1) * PAGE)} of {data.total}</span><Button variant="quiet" disabled={(page + 1) * PAGE >= data.total} onClick={() => setPage(page + 1)}>Next</Button></div>}
      </div>
      {open && data && <ItemPanel key={open} id={open} kinds={data.kinds} permissions={data.permissions} onOpen={setOpen} onClose={() => setOpen(null)} onChange={reload} />}
    </div>
  );
}

function Fields({ v, set, permissions, clip }: { v: Record<string, string>; set: (k: string, x: string) => void; permissions: Record<string, string>; clip?: boolean }) {
  const box = (k: string, l: string, hint = "") => <label key={k} className="block">{l}<input value={v[k] || ""} placeholder={hint} onChange={(e) => set(k, e.target.value)} className={`mt-1 w-full ${input}`} /></label>;
  const area = (k: string, l: string) => <label key={k} className="block sm:col-span-2">{l}<textarea value={v[k] || ""} rows={2} onChange={(e) => set(k, e.target.value)} className={`mt-1 w-full ${input}`} /></label>;
  return (
    <>
      {!clip && <>{box("people", "People", "names, separated by |")}{box("show", "Show, film or site")}{box("url", "Link")}{box("date", "Date", "2026-12-19, 2026-12 or 2026")}
        <label className="block">May it be used?<select value={v.permission || "unknown"} onChange={(e) => set("permission", e.target.value)} className={`mt-1 w-full ${input}`}>{Object.entries(permissions).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        {box("permission_note", "Who allowed what, and the limits")}<div className="sm:col-span-2">{box("credit", "Credit line, word for word")}</div>{area("said", "What is said, in its own language")}</>}
      {area("english", "The same in English")}{!clip && area("shows", "What is seen")}
      {box("topics", clip ? "Further topics" : "Topics", "separated by |")}{box("place", "Add a file", "full path, or a path in the content folder")}{area("notes", "Notes")}
      <label className="flex items-center gap-2"><input type="checkbox" checked={v.private === "true"} onChange={(e) => set("private", String(e.target.checked))} />Private: no agent sees it and no export holds it</label>
      <label className="flex items-center gap-2"><input type="checkbox" checked={v.checked === "true"} onChange={(e) => set("checked", String(e.target.checked))} />I have read it, and it may support a claim</label>
    </>
  );
}

const toValues = (v: Record<string, string>) => {
  const { place, ...rest } = v;
  return { ...rest, ...("people" in v ? { people: list(v.people) } : {}), ...("topics" in v ? { topics: list(v.topics) } : {}), ...(place ? { places: [place] } : {}) };
};

function AddForm({ kinds, permissions, onDone }: { kinds: Record<string, string>; permissions: Record<string, string>; onDone: (key: string, alike: string[]) => void }) {
  const [v, setV] = useState<Record<string, string>>({ kind: "film_clip", title: "" });
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string, x: string) => setV({ ...v, [k]: x });
  const save = async () => { setErr(null); try { const r = await api<{ key: string; look_alike: string[] }>("/api/materials", { method: "POST", body: JSON.stringify({ values: toValues(v) }) }); onDone(r.key, r.look_alike); } catch (e) { setErr((e as Error).message); } };
  return (
    <form className="grid gap-3 rounded-lg border border-line bg-white p-4 text-sm sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <label className="block">What is it?<select value={v.kind} onChange={(e) => set("kind", e.target.value)} className={`mt-1 w-full ${input}`}>{Object.entries(kinds).filter(([k]) => k !== "finished_clip").map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
      <label className="block">Title<input required value={v.title} onChange={(e) => set("title", e.target.value)} placeholder="As you would look for it" className={`mt-1 w-full ${input}`} /></label>
      <Fields v={v} set={set} permissions={permissions} />
      {err && <div className="sm:col-span-2"><Notice kind="error">{err}</Notice></div>}
      <div className="sm:col-span-2"><Button type="submit">Add to the library</Button></div>
    </form>
  );
}

function ItemPanel({ id, kinds, permissions, onOpen, onClose, onChange }: { id: string; kinds: Record<string, string>; permissions: Record<string, string>; onOpen: (k: string) => void; onClose: () => void; onChange: () => void }) {
  const { data: x, error, reload } = useApi<Item>(`/api/materials/item/${encodeURIComponent(id)}`);
  const [edit, setEdit] = useState<Record<string, string> | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const close = useCallback((e: KeyboardEvent) => { if (e.key === "Escape") onClose(); }, [onClose]);
  useEffect(() => { window.addEventListener("keydown", close); return () => window.removeEventListener("keydown", close); }, [close]);
  const save = async () => { setErr(null); try { await api(`/api/materials/item/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify({ values: toValues(edit!) }) }); setEdit(null); reload(); onChange(); } catch (e) { setErr((e as Error).message); } };
  const start = () => {
    const keys = x!.clip ? [] : ["title", "show", "url", "date", "permission", "permission_note", "credit", "said", "shows", "notes"];
    setEdit({});
    setShown({ ...Object.fromEntries(keys.map((k) => [k, String((x as unknown as Record<string, unknown>)[k] ?? "")])), english: x!.english || "", private: String(x!.private), checked: String(x!.checked),
      ...(x!.clip ? {} : { people: x!.people.join(" | "), topics: x!.topics.join(" | ") }) });
  };
  const [shown, setShown] = useState<Record<string, string>>({});
  const file = (p: Place) => `${API_BASE}/api/materials/file/${p.id}`;
  const play = x?.places.filter((p) => p.state === "seen" && ["video", "audio", "image"].includes(p.shows)).sort((a, b) => Number(a.role === "cover") - Number(b.role === "cover"))[0];
  const rows: [string, React.ReactNode][] = x ? [["People", x.people.join(", ")], ["From", [x.show, x.channel].filter(Boolean).join(", ")], ["Date", x.date], ["Link", x.url && <a href={x.url} target="_blank" rel="noreferrer" className={`break-all ${link}`}>{x.url}</a>],
    ["Piece", x.starts != null ? `${clock(x.starts)} to ${clock(x.ends)}` : x.ends != null ? clock(x.ends) : ""], ["Language", x.language], ["Licence", [x.licence, x.licence_proof].filter(Boolean).join(", ")], ["Limits", x.permission_note],
    ["Said", x.said], ["In English", x.english], ["Seen", x.shows], ["Topics", x.topics.join(", ")], ["Notes", x.notes], ["Added", `${fmtDate(x.added_on)}, ${x.added_by}`], ...Object.entries(x.extra).map(([k, v]) => [k, typeof v === "string" ? v : JSON.stringify(v)] as [string, string])] : [];
  return (
    <aside role="dialog" aria-label="Library item" className="fixed inset-y-0 right-0 z-30 w-full max-w-2xl overflow-y-auto border-l border-line bg-paper p-5 shadow-xl">
      <div className="mb-4 flex items-start justify-between gap-3"><div className="min-w-0"><h2 className="text-xl font-semibold">{x?.title || id}</h2><p className="break-all text-sm text-ink-muted">{x && kinds[x.kind]}, {id}</p></div><Button variant="quiet" onClick={onClose} autoFocus>Close</Button></div>
      {(error || err) && <Notice kind="error">{error || err}</Notice>}
      {x && !edit && <div className="space-y-5 text-sm">
        {play?.shows === "video" && <video controls preload="metadata" src={file(play)} className="max-h-[24rem] w-full rounded-lg bg-ink" />}
        {play?.shows === "audio" && <audio controls preload="metadata" src={file(play)} className="w-full" />}
        {play?.shows === "image" &&
          // eslint-disable-next-line @next/next/no-img-element
          <img src={file(play)} alt={x.title} className="max-h-80 rounded-lg" />}
        <p className="flex flex-wrap items-center gap-2"><Permission p={x.permission} names={permissions} />{x.private && <span className="rounded bg-ink px-1.5 py-0.5 text-xs font-medium text-white">Private</span>}{x.checked && <span>Read by you, may support a claim</span>}</p>
        {x.cannot_show && <Notice>Agents will not put this in a video: {x.cannot_show}.</Notice>}
        {x.credit && <div className="flex items-start justify-between gap-3 rounded-md border border-line bg-white p-3"><p className="min-w-0 break-words"><span className="block text-xs text-ink-muted">Credit line</span>{x.credit}</p><Button variant="quiet" onClick={async () => { await navigator.clipboard.writeText(x.credit!); setCopied(true); }}>{copied ? "Copied" : "Copy"}</Button></div>}
        <dl className="grid grid-cols-[6rem_1fr] gap-x-3 gap-y-1.5">{rows.filter(([, v]) => v).map(([k, v]) => <div key={k} className="contents"><dt className="text-ink-muted">{k}</dt><dd className="min-w-0 whitespace-pre-line break-words">{v}</dd></div>)}</dl>
        <section><h3 className="mb-1 text-base font-semibold">Files</h3>{!x.places.length && <p className="text-ink-muted">No file is written down.</p>}
          <ul className="space-y-1">{x.places.map((p) => <li key={p.id} className="break-words [overflow-wrap:anywhere]">{p.state === "seen" && p.shows ? <a href={file(p)} target="_blank" rel="noreferrer" className={link}>{p.path}</a> : p.path} <span className="text-ink-muted">{p.root}, {p.role}, {STATE[p.state]}{p.size ? `, ${(p.size / 1e6).toFixed(1)} MB` : ""}</span></li>)}</ul></section>
        {!!(x.used_in.length + x.in_clips.length + x.contains.length) && <section><h3 className="mb-1 text-base font-semibold">Where it was used</h3>
          <ul className="space-y-1">{x.used_in.map((u, i) => <li key={i}>{u.item ? <button className={link} onClick={() => onOpen(u.item!)}>{u.where}</button> : u.link ? <a href={u.link} target="_blank" rel="noreferrer" className={link}>{u.where}</a> : u.where} <span className="text-ink-muted">{u.date}</span></li>)}</ul>
          {!!x.in_clips.length && <details><summary className="cursor-pointer">Music of {x.in_clips.length} finished clip{x.in_clips.length > 1 ? "s" : ""}</summary><ul className="mt-1 space-y-0.5">{x.in_clips.map((c) => <li key={c}><button className={`text-left ${link}`} onClick={() => onOpen(c)}>{c}</button></li>)}</ul></details>}
          {!!x.contains.length && <p>It holds: {x.contains.map((c) => <button key={c} className={`mr-2 ${link}`} onClick={() => onOpen(c)}>{c}</button>)}</p>}</section>}
        <div className="flex items-center gap-3"><Button variant="quiet" onClick={start}>Change or add to it</Button>{x.clip && <span className="text-ink-muted">Title, permission and music come from the clip log (page Clips).</span>}</div>
      </div>}
      {x && edit && <form className="grid gap-3 text-sm sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save(); }}>
        {!x.clip && <label className="block sm:col-span-2">Title<input required value={edit.title ?? shown.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })} className={`mt-1 w-full ${input}`} /></label>}
        <Fields clip={!!x.clip} v={{ ...shown, ...edit }} set={(k, v) => setEdit({ ...edit, [k]: v })} permissions={permissions} />
        <div className="flex gap-2 sm:col-span-2"><Button type="submit" disabled={!Object.keys(edit).length}>Save</Button><Button type="button" variant="quiet" onClick={() => setEdit(null)}>Cancel</Button></div></form>}
    </aside>
  );
}
