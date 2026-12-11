"use client";

// One "Filter" button that opens a panel of tick boxes, grouped (platform, stage, ...). Applied filters show as chips
// beside it, each removable, with "Clear all". The way idealista and coches.net do it: the page stays calm until asked.
import { useEffect, useRef, useState } from "react";
import { Icon } from "./icons";

export type FilterGroup = { id: string; label: string; chip?: string; options: { value: string; label: string; count?: number; icon?: React.ReactNode }[] };
export type FilterValue = Record<string, string[]>;

export const countFilters = (v: FilterValue) => Object.values(v).reduce((n, xs) => n + xs.length, 0);
/** true when `value` passes the group's ticks (no ticks means everything passes) */
export const passes = (v: FilterValue, group: string, value: string | string[] | null | undefined) => {
  const want = v[group] || [];
  if (!want.length) return true;
  const have = Array.isArray(value) ? value : value == null ? [] : [value];
  return have.some((x) => want.includes(x));
};

export default function FilterMenu({ groups, value, onChange, results, noun = "results", align = "left" }:
  { groups: FilterGroup[]; value: FilterValue; onChange: (v: FilterValue) => void; results?: number; noun?: string;
    /** "right" when the button sits at the right edge, so the panel opens leftwards */ align?: "left" | "right" }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const n = countFilters(value);

  useEffect(() => {
    if (!open) return;
    const off = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", off);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", off); document.removeEventListener("keydown", esc); };
  }, [open]);

  const toggle = (g: string, x: string) => {
    const cur = value[g] || [];
    onChange({ ...value, [g]: cur.includes(x) ? cur.filter((y) => y !== x) : [...cur, x] });
  };
  const label = (g: string, x: string) => {
    const grp = groups.find((y) => y.id === g);
    const l = grp?.options.find((o) => o.value === x)?.label || x;
    return grp?.chip ? `${grp.chip} ${l}` : l;
  };

  return (
    <div className="flex flex-wrap items-center gap-2">
      <div ref={box} className="relative">
        <button onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="dialog"
          className={`inline-flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-sm font-medium transition-colors ${
            n ? "border-sea bg-sea-tint text-sea-dark" : "border-line bg-white text-ink hover:border-ink-muted"}`}>
          <Icon name="filter" size={16} />
          Filter
          {n > 0 && <span className="grid h-5 min-w-5 place-items-center rounded-full bg-sea px-1 text-xs font-semibold text-white">{n}</span>}
        </button>
        {open && (
          <div role="dialog" aria-label="Filter" className={`absolute ${align === "right" ? "right-0" : "left-0"} top-full z-30 mt-2 w-[min(92vw,22rem)] rounded-xl border border-line bg-white shadow-[0_12px_32px_-12px_rgba(19,36,58,0.35)]`}>
            <div className="max-h-[60vh] overflow-y-auto px-4 py-3">
              {groups.map((g) => (
                <fieldset key={g.id} className="border-b border-line py-3 last:border-0">
                  <legend className="mb-2 text-sm font-semibold text-ink">{g.label}</legend>
                  <div className="space-y-1">
                    {g.options.map((o) => {
                      const on = (value[g.id] || []).includes(o.value);
                      return (
                        <label key={o.value} className="flex cursor-pointer items-center gap-2.5 rounded-md px-1.5 py-1 text-sm hover:bg-paper">
                          <input type="checkbox" checked={on} onChange={() => toggle(g.id, o.value)} className="h-4 w-4 rounded accent-sea" />
                          {o.icon}
                          <span className="flex-1 text-ink">{o.label}</span>
                          {o.count != null && <span className="tabular-nums text-xs text-ink-muted">{o.count}</span>}
                        </label>
                      );
                    })}
                  </div>
                </fieldset>
              ))}
            </div>
            <div className="flex items-center justify-between gap-2 border-t border-line px-4 py-3">
              <button onClick={() => onChange({})} disabled={!n} className="text-sm font-medium text-ink-soft underline-offset-2 hover:underline disabled:text-ink-muted/50 disabled:no-underline">Clear all</button>
              <button onClick={() => setOpen(false)} className="rounded-md bg-sea px-3.5 py-1.5 text-sm font-medium text-white hover:bg-sea-dark">
                {results != null ? `Show ${results.toLocaleString()} ${noun}` : "Done"}
              </button>
            </div>
          </div>
        )}
      </div>
      {Object.entries(value).flatMap(([g, xs]) => xs.map((x) => (
        <span key={g + x} className="inline-flex items-center gap-1 rounded-full bg-ink/[0.06] py-1 pl-3 pr-1.5 text-sm text-ink">
          {label(g, x)}
          <button onClick={() => toggle(g, x)} aria-label={`Remove filter ${label(g, x)}`} className="grid h-5 w-5 place-items-center rounded-full hover:bg-ink/10">
            <Icon name="close" size={12} />
          </button>
        </span>
      )))}
      {n > 1 && <button onClick={() => onChange({})} className="text-sm text-ink-muted underline-offset-2 hover:text-ink hover:underline">Clear all</button>}
    </div>
  );
}
