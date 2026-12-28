"use client";

import { useEffect, useState } from "react";
import { api } from "@/studio/api";
import { Button, Notice } from "@/studio/ui";
import { abs, Found, ProvidersResp, SearchResp } from "./lib";

/** Openly licensed images (Openverse, Wikimedia Commons) and, when asked, Google Images through your own Chrome. */
export default function SearchTab({ providers, onSave }: { providers: ProvidersResp | null; onSave: (f: Found) => void }) {
  const sources = providers?.sources || [];
  const [q, setQ] = useState("");
  const [chosen, setChosen] = useState<string[]>([]);
  const [res, setRes] = useState<SearchResp | null>(null);
  const [items, setItems] = useState<Found[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => { if (providers && !chosen.length) setChosen(providers.sources.filter((s) => s.default).map((s) => s.id)); },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [providers]);

  async function run(page: number) {
    if (!q.trim() || !chosen.length) return;
    setBusy(true); setErr(null);
    try {
      const r = await api<SearchResp>(`/api/images/search?q=${encodeURIComponent(q.trim())}&sources=${chosen.join(",")}&page=${page}`);
      const key = (f: Found) => f.image_url || f.thumb_url;
      setRes(r); setItems((cur) => (page > 1 ? [...cur, ...r.items.filter((x) => !cur.some((c) => key(c) === key(x)))] : r.items));
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  const toggle = (id: string) => setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
  const slow = chosen.some((id) => sources.find((s) => s.id === id)?.browser);

  return (
    <div>
      <form onSubmit={(e) => { e.preventDefault(); run(1); }} className="rounded-lg border border-line bg-white p-4" aria-label="Search the web for images">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[240px] flex-1">
            <label htmlFor="search-q" className="block text-[13px] font-medium text-ink-soft">What are you looking for?</label>
            <input id="search-q" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="lighthouse at dusk"
              className="mt-1 w-full rounded-md border border-line px-2.5 py-1.5 text-sm focus:border-sea focus:outline-none focus:ring-2 focus:ring-sea/20" />
          </div>
          <Button type="submit" disabled={busy || !q.trim() || !chosen.length}>{busy ? "Searching" : "Search"}</Button>
        </div>
        <fieldset className="mt-3 min-w-0">
          <legend className="text-[13px] font-medium text-ink-soft">Look in</legend>
          <div className="mt-1 flex flex-wrap gap-x-5 gap-y-2">
            {sources.map((s) => (
              <label key={s.id} className={`flex items-center gap-2 text-sm ${s.ready ? "" : "text-ink-muted"}`}>
                <input type="checkbox" checked={chosen.includes(s.id)} onChange={() => toggle(s.id)} disabled={!s.ready} className="accent-sea" />
                {s.label}
                {!s.ready && <span className="text-[12px]">(start the browser worker first)</span>}
              </label>
            ))}
          </div>
        </fieldset>
        {slow && <p className="mt-2 text-[13px] text-ink-muted">Google opens in the Farocast tab group of your Chrome, so it takes a little longer. It shows thumbnails and the pages they come from; their licence is unknown.</p>}
      </form>

      {err && <div className="mt-4"><Notice kind="error">{err}</Notice></div>}
      {res && Object.entries(res.errors).map(([s, m]) => (
        <div key={s} className="mt-3"><Notice kind="error">{sources.find((x) => x.id === s)?.label || s}: {m}</Notice></div>
      ))}
      {res && (
        <p className="mt-5 text-sm text-ink-muted" aria-live="polite">
          {items.length ? `${items.length} images` : "Nothing found."}
          {Object.keys(res.counts).length > 1 && ` (${Object.entries(res.counts).map(([s, n]) => `${sources.find((x) => x.id === s)?.label || s}: ${n}`).join(", ")})`}
        </p>
      )}
      <ul className="mt-3 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {items.map((f) => (
          <li key={f.id} className="flex flex-col overflow-hidden rounded-md border border-line bg-white">
            <div className="aspect-[4/3] overflow-hidden bg-paper">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={abs(f.thumb_url)} alt={f.title || "Search result"} loading="lazy" referrerPolicy="no-referrer" className="h-full w-full object-contain" />
            </div>
            <div className="flex flex-1 flex-col gap-1 px-3 py-2 text-[13px]">
              <p className="line-clamp-2 font-medium text-ink" title={f.title || undefined}>{f.title || "Untitled"}</p>
              <p className="text-ink-muted">{f.source_label}{f.provider && f.provider !== f.source ? `, ${f.provider}` : ""}{f.width ? `, ${f.width} × ${f.height}` : ""}</p>
              {f.licence_known ? (
                <p className="text-ink-soft">
                  {f.licence_url ? <a href={f.licence_url} target="_blank" rel="noreferrer" className="underline decoration-line underline-offset-2 hover:decoration-current">{f.licence}</a> : f.licence}
                  {f.author && <>, by {f.author_url ? <a href={f.author_url} target="_blank" rel="noreferrer" className="underline decoration-line underline-offset-2 hover:decoration-current">{f.author}</a> : f.author}</>}
                </p>
              ) : (
                <p className="w-fit rounded bg-signal-wait/15 px-1.5 py-0.5 text-[12px] font-medium text-signal-wait-ink">{f.note || "Licence unknown, check before use"}</p>
              )}
              <div className="mt-auto flex items-center justify-between gap-2 pt-2">
                {f.page_url ? <a href={f.page_url} target="_blank" rel="noreferrer" className="text-sea-dark underline decoration-sea/30 underline-offset-2 hover:decoration-current">Source page</a> : <span />}
                <Button onClick={() => onSave(f)}>Save</Button>
              </div>
              {!f.image_url && <p className="text-[12px] text-ink-muted">Saves the thumbnail; open the source page for the full image.</p>}
            </div>
          </li>
        ))}
      </ul>
      {res && res.items.length > 0 && (
        <div className="mt-5 text-center"><Button variant="quiet" onClick={() => run(res.page + 1)} disabled={busy}>{busy ? "Loading" : "Show more"}</Button></div>
      )}
    </div>
  );
}
