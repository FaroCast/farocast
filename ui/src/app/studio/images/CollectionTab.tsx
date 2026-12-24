"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, filesLink } from "@/studio/api";
import { Button, fmtDate, Notice } from "@/studio/ui";
import { abs, bytesText, CollectionItem, CollectionResp, Facet, folderName, KIND_LABEL, Provenance } from "./lib";

type Group = "source" | "platform" | "project";
type Filters = Record<Group, string[]>;
const NONE: Filters = { source: [], platform: [], project: [] };
const GROUP_LABEL: Record<Group, string> = { source: "Source", platform: "Folder", project: "Project" };
const KIND_ORDER = ["generated", "found", "uploaded", "other"];
const PAGE = 60;

const facetLabel = (g: Group, key: string, f?: Facet) =>
  g === "source" ? KIND_LABEL[key] || key : g === "platform" ? folderName(key, f?.platform) : f?.label || key;

/** Every image in the projects and in the unfiled collection, newest first, with a filter panel. */
export default function CollectionTab({ version, onFile }: { version: number; onFile: (item: CollectionItem) => void }) {
  const [filters, setFilters] = useState<Filters>(NONE);
  const [q, setQ] = useState("");
  const [data, setData] = useState<CollectionResp | null>(null);
  const [items, setItems] = useState<CollectionItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [panel, setPanel] = useState(false);
  const [open, setOpen] = useState<number | null>(null);

  const query = useCallback((from: number) => {
    const p = new URLSearchParams({ offset: String(from), limit: String(PAGE) });
    (Object.keys(filters) as Group[]).forEach((g) => { if (filters[g].length) p.set(g, filters[g].join(",")); });
    if (q.trim()) p.set("q", q.trim());
    return `/api/images/collection?${p}`;
  }, [filters, q]);

  const load = useCallback(async (from: number) => {
    setBusy(true);
    try {
      const r = await api<CollectionResp>(query(from));
      setData(r); setItems((cur) => (from ? [...cur, ...r.items] : r.items)); setErr(null);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }, [query]);

  useEffect(() => { const h = window.setTimeout(() => load(0), q ? 250 : 0); return () => window.clearTimeout(h); }, [load, version, q]);

  const toggle = (g: Group, key: string) => setFilters((f) => ({ ...f, [g]: f[g].includes(key) ? f[g].filter((x) => x !== key) : [...f[g], key] }));
  const applied = (Object.keys(filters) as Group[]).flatMap((g) => filters[g].map((key) => ({ g, key })));

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={() => setPanel(true)} aria-haspopup="dialog" aria-expanded={panel}
          className="flex items-center gap-2 rounded-md border border-line bg-white px-3 py-1.5 text-sm font-medium text-ink hover:border-ink-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-sea">
          <svg aria-hidden viewBox="0 0 16 16" className="h-4 w-4"><path d="M2 4h12M4.5 8h7M7 12h2" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /></svg>
          Filter
          {applied.length > 0 && <span className="rounded-full bg-sea px-1.5 text-[11px] font-semibold text-white">{applied.length}</span>}
        </button>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by file or folder name" aria-label="Search by file or folder name"
          className="w-64 rounded-md border border-line bg-white px-3 py-1.5 text-sm focus:border-sea focus:outline-none focus:ring-2 focus:ring-sea/20" />
        <p className="ml-auto text-sm text-ink-muted" aria-live="polite">
          {data ? (data.total === data.all ? `${data.total.toLocaleString()} images` : `${data.total.toLocaleString()} of ${data.all.toLocaleString()} images`) : busy ? "Loading" : ""}
        </p>
      </div>

      {applied.length > 0 && (
        <ul className="mt-3 flex flex-wrap items-center gap-2" aria-label="Applied filters">
          {applied.map(({ g, key }) => {
            const text = `${GROUP_LABEL[g]}: ${facetLabel(g, key, data?.facets[g][key])}`;
            return (
              <li key={`${g}:${key}`}>
                <button type="button" onClick={() => toggle(g, key)} aria-label={`Remove filter ${text}`}
                  className="flex items-center gap-1.5 rounded-full border border-sea/40 bg-sea-tint py-0.5 pl-3 pr-2 text-[13px] text-sea-dark hover:border-sea">
                  {text}<span aria-hidden className="text-[15px] leading-none">×</span>
                </button>
              </li>
            );
          })}
          <li><button type="button" onClick={() => setFilters(NONE)} className="text-[13px] text-ink-soft underline underline-offset-2 hover:text-ink">Clear all</button></li>
        </ul>
      )}

      {err && <div className="mt-4"><Notice kind="error">{err}</Notice></div>}
      {data && items.length === 0 && !busy && (
        <p className="mt-6 text-sm text-ink-muted">{data.all ? "No image matches these filters." : "No images yet. Generate one, find one on the web, or drop a file on this page."}</p>
      )}

      <ul className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6">
        {items.map((it, i) => (
          <li key={it.path} className="min-w-0">
            <button type="button" onClick={() => setOpen(i)} aria-label={`Show ${it.name} large`}
              className="block w-full overflow-hidden rounded-md border border-line bg-white hover:border-ink-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sea">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={abs(it.thumb)} alt={it.name} loading="lazy" className="aspect-square w-full object-cover" />
            </button>
            <p className="mt-1 truncate text-xs" title={it.path}>{it.name}</p>
            <p className="truncate text-xs text-ink-muted">
              {it.where === "unfiled" ? "Unfiled" : `${it.project_title || it.project || "Top folder"}, ${folderName(it.folder, it.platform)}`}
            </p>
            {it.kind !== "other" && <p className="text-[11px] text-ink-muted">{KIND_LABEL[it.kind]}</p>}
          </li>
        ))}
      </ul>
      {data && items.length < data.total && (
        <div className="mt-5 text-center">
          <Button variant="quiet" onClick={() => load(items.length)} disabled={busy}>{busy ? "Loading" : `Show ${Math.min(PAGE, data.total - items.length)} more`}</Button>
        </div>
      )}

      {panel && data && <FilterPanel data={data} busy={busy} filters={filters} toggle={toggle} clear={() => setFilters(NONE)} close={() => setPanel(false)} />}
      {open !== null && items[open] && (
        <Viewer item={items[open]} pos={open} count={items.length} go={(k) => setOpen(k)} close={() => setOpen(null)}
          onFile={(it) => { setOpen(null); onFile(it); }} />
      )}
    </div>
  );
}

function FilterPanel({ data, busy, filters, toggle, clear, close }: {
  data: CollectionResp; busy: boolean; filters: Filters; toggle: (g: Group, key: string) => void; clear: () => void; close: () => void;
}) {
  const [find, setFind] = useState("");
  const closeBtn = useRef<HTMLButtonElement>(null);
  useEffect(() => { closeBtn.current?.focus(); }, []);
  const sorted = (g: Group) => {
    const e = Object.entries(data.facets[g]);
    if (g === "source") return e.sort((a, b) => KIND_ORDER.indexOf(a[0]) - KIND_ORDER.indexOf(b[0]));
    if (g === "platform") return e.sort((a, b) => b[1].count - a[1].count);
    const w = find.trim().toLowerCase();
    return e.filter(([k, f]) => !w || `${k} ${f.label}`.toLowerCase().includes(w)).sort((a, b) => a[1].label.localeCompare(b[1].label));
  };
  const group = (g: Group) => (
    <fieldset key={g} className="min-w-0 border-b border-line px-5 py-4">
      <legend className="sr-only">{GROUP_LABEL[g]}</legend>
      <h3 className="mb-2 text-[14px] font-semibold text-ink" aria-hidden>{GROUP_LABEL[g]}</h3>
      {g === "project" && (
        <input type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find a project" aria-label="Find a project"
          className="mb-2 w-full rounded-md border border-line px-2.5 py-1.5 text-sm focus:border-sea focus:outline-none focus:ring-2 focus:ring-sea/20" />
      )}
      <ul className={g === "project" ? "max-h-72 overflow-y-auto pr-1" : ""}>
        {sorted(g).map(([key, f]) => (
          <li key={key}>
            <label className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-paper">
              <input type="checkbox" checked={filters[g].includes(key)} onChange={() => toggle(g, key)} className="accent-sea" />
              <span className="min-w-0 flex-1 truncate">{facetLabel(g, key, f)}</span>
              <span className="text-[12px] tabular-nums text-ink-muted">{f.count.toLocaleString()}</span>
            </label>
          </li>
        ))}
      </ul>
    </fieldset>
  );
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-ink/25" onMouseDown={close}>
      <div role="dialog" aria-modal="true" aria-labelledby="filter-title" onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => { if (e.key === "Escape") close(); }}
        className="flex h-full w-[min(380px,100vw)] flex-col bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-line px-5 py-3">
          <h2 id="filter-title" className="text-[17px] font-semibold">Filter images</h2>
          <button ref={closeBtn} type="button" onClick={close} aria-label="Close filters" className="rounded p-1 text-[20px] leading-none text-ink-soft hover:text-ink">×</button>
        </div>
        <div className="flex-1 overflow-y-auto">{(["source", "platform", "project"] as Group[]).map(group)}</div>
        <div className="flex items-center justify-between gap-3 border-t border-line px-5 py-3">
          <button type="button" onClick={clear} className="text-sm text-ink-soft underline underline-offset-2 hover:text-ink">Clear all</button>
          <Button onClick={close} aria-live="polite">{busy ? "Counting" : `Show ${data.total.toLocaleString()} images`}</Button>
        </div>
      </div>
    </div>
  );
}

const PROV_ROWS: [string, string][] = [
  ["prompt", "Prompt"], ["provider_label", "Made by"], ["model", "Model"], ["size", "Shape"], ["created", "Created"],
  ["source_label", "Found on"], ["title", "Title"], ["page_url", "Source page"], ["image_url", "Image address"],
  ["licence", "Licence"], ["author", "Author"], ["attribution", "Attribution"], ["retrieved", "Retrieved"],
  ["original_name", "Original file name"], ["filed_from", "Filed from"], ["chat_url", "Chat in the browser"], ["note", "Note"],
];

function ProvValue({ k, p }: { k: string; p: Provenance }) {
  const v = p[k];
  const s = String(v);
  const link = (href: unknown, text: string) => typeof href === "string" && /^https?:/.test(href)
    ? <a href={href} target="_blank" rel="noreferrer" className="break-all text-sea-dark underline decoration-sea/30 underline-offset-2 hover:decoration-current">{text}</a> : <>{text}</>;
  if (k === "licence") return link(p.licence_url, s);
  if (k === "author") return link(p.author_url, s);
  if (k === "page_url" || k === "image_url" || k === "chat_url") return s.startsWith("data:") ? <>Embedded thumbnail</> : link(v, s);
  if (k === "created" || k === "retrieved") return <>{fmtDate(s, true)}</>;
  return <>{s}</>;
}

function Viewer({ item, pos, count, go, close, onFile }: {
  item: CollectionItem; pos: number; count: number; go: (k: number) => void; close: () => void; onFile: (it: CollectionItem) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { box.current?.focus(); }, [item.path]);
  const p = item.provenance || {};
  const rows = PROV_ROWS.filter(([k]) => p[k] !== undefined && p[k] !== null && p[k] !== "");
  const dims = p.width && p.height ? `${p.width} × ${p.height}, ` : "";
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/60 p-3" onMouseDown={close}>
      <div ref={box} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="viewer-title" onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape") close();
          else if (e.key === "ArrowRight" && pos < count - 1) go(pos + 1);
          else if (e.key === "ArrowLeft" && pos > 0) go(pos - 1);
        }}
        className="grid max-h-[94vh] w-[min(1200px,98vw)] grid-rows-[minmax(0,1fr)_auto] overflow-hidden rounded-lg bg-white shadow-2xl outline-none md:grid-cols-[minmax(0,1fr)_340px] md:grid-rows-1">
        <div className="flex min-h-[40vh] items-center justify-center bg-ink/95 p-2">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={abs(item.src)} alt={(typeof p.prompt === "string" && p.prompt) || (typeof p.title === "string" && p.title) || item.name}
            className="max-h-[86vh] max-w-full object-contain" />
        </div>
        <div className="flex max-h-[94vh] flex-col overflow-y-auto">
          <div className="flex items-start justify-between gap-2 border-b border-line px-4 py-3">
            <h2 id="viewer-title" className="min-w-0 break-all text-[15px] font-semibold">{item.name}</h2>
            <button type="button" onClick={close} aria-label="Close" className="rounded p-1 text-[20px] leading-none text-ink-soft hover:text-ink">×</button>
          </div>
          <div className="grid gap-4 px-4 py-3 text-[13px]">
            <section aria-label="Where it is saved">
              <h3 className="font-semibold text-ink">Saved at</h3>
              <code className="mt-1 block break-all rounded bg-paper px-2 py-1 font-mono text-[12px] text-ink">{item.path}</code>
              {item.where === "workspace" ? (
                <Link href={filesLink(item.path)} className="mt-2 inline-block text-sea-dark underline decoration-sea/30 underline-offset-2 hover:decoration-current">Open in Project explorer</Link>
              ) : (
                <div className="mt-2 grid gap-2">
                  <p className="text-ink-muted">In the unfiled collection, outside your projects.</p>
                  <Button className="w-fit" onClick={() => onFile(item)}>File into a project</Button>
                </div>
              )}
            </section>
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
              {item.where === "workspace" && <><dt className="text-ink-muted">Project</dt><dd>{item.project_title || item.project || "Top folder"}</dd></>}
              <dt className="text-ink-muted">Folder</dt><dd>{folderName(item.folder, item.platform)}</dd>
              <dt className="text-ink-muted">Source</dt><dd>{KIND_LABEL[item.kind]}</dd>
              <dt className="text-ink-muted">File</dt><dd>{dims}{bytesText(item.bytes)}, changed {fmtDate(item.modified, true)}</dd>
            </dl>
            <section aria-label="Provenance">
              <h3 className="font-semibold text-ink">Provenance</h3>
              {rows.length ? (
                <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                  {rows.map(([k, label]) => <div key={k} className="contents"><dt className="text-ink-muted">{label}</dt><dd className="min-w-0 break-words"><ProvValue k={k} p={p} /></dd></div>)}
                </dl>
              ) : <p className="mt-1 text-ink-muted">No provenance file next to this image; it was added outside Studio.</p>}
            </section>
          </div>
          <div className="mt-auto flex items-center justify-between border-t border-line px-4 py-2 text-[13px]">
            <Button variant="quiet" onClick={() => go(pos - 1)} disabled={pos === 0}>Previous</Button>
            <span className="text-ink-muted">{pos + 1} of {count}</span>
            <Button variant="quiet" onClick={() => go(pos + 1)} disabled={pos >= count - 1}>Next</Button>
          </div>
        </div>
      </div>
    </div>
  );
}
