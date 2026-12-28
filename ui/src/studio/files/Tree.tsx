"use client";

// The explorer tree of the Files view. Folders load one level at a time; the rows are drawn as one flat list so the
// keyboard (arrows, Enter, F2, Delete) moves through exactly what is visible.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, FileEntry, FileProject } from "@/studio/api";
import { STAGES } from "@/studio/Stage";

const STAGE_DOT: Record<string, string> = {
  idea: "bg-ink-muted/40", research: "bg-signal-research", drafting: "bg-signal-wait", "partly live": "bg-sea",
  live: "bg-signal-live/60", complete: "bg-signal-live",
};

const KIND: [RegExp, string][] = [
  [/\.(md|markdown|txt)$/i, "text-ink-soft"],
  [/\.(png|jpe?g|gif|webp|svg)$/i, "text-sea"],
  [/\.pdf$/i, "text-signal-fail"],
  [/\.(ya?ml|json|toml|ini|cfg|csv|tsv)$/i, "text-filetype-data"],
  [/\.(py|m?js|ts|tsx|jsx|sh|css|html)$/i, "text-filetype-code"],
];
const kindCls = (name: string) => (KIND.find(([re]) => re.test(name)) || [null, "text-ink-muted"])[1];

function Glyph({ dir, open, project, name }: { dir: boolean; open: boolean; project: boolean; name: string }) {
  if (dir) {
    return (
      <svg viewBox="0 0 16 16" className={`h-4 w-4 shrink-0 ${project ? "text-sea" : "text-ink-muted"}`} aria-hidden>
        {open
          ? <path fill="currentColor" d="M1.5 3.5A1 1 0 0 1 2.5 2.5h3.6l1.4 1.5h5.9a1 1 0 0 1 1 1v1H4.2a1 1 0 0 0-.95.68L1.5 12.3V3.5Zm2.7 3.5h11l-1.8 5.9a1 1 0 0 1-.96.7H1.9l2.3-6.6Z" opacity=".9" />
          : <path fill="currentColor" d="M1.5 3.5a1 1 0 0 1 1-1h3.6l1.4 1.5h5.9a1 1 0 0 1 1 1v7.5a1 1 0 0 1-1 1H2.5a1 1 0 0 1-1-1v-9Z" opacity=".85" />}
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 16 16" className={`h-4 w-4 shrink-0 ${kindCls(name)}`} aria-hidden>
      <path fill="none" stroke="currentColor" strokeWidth="1.2" d="M4 1.75h5.2L12.5 5v9.25H4z" />
      <path fill="none" stroke="currentColor" strokeWidth="1.2" d="M9 1.75V5.3h3.5" />
    </svg>
  );
}

export type TreeApi = {
  children: Map<string, FileEntry[]>;
  expanded: Set<string>;
  toggle: (path: string, open?: boolean) => void;
  refresh: (dir: string) => Promise<void>;
  reveal: (path: string) => Promise<void>;
  collapseAll: () => void;
  error: string | null;
};

const EXP_KEY = "cf.files.expanded";

export function useTree(): TreeApi {
  const [children, setChildren] = useState<Map<string, FileEntry[]>>(new Map());
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const loading = useRef(new Set<string>());

  const load = useCallback(async (dir: string) => {
    if (loading.current.has(dir)) return;
    loading.current.add(dir);
    try {
      const r = await api<{ entries: FileEntry[] }>(`/api/files/tree?path=${encodeURIComponent(dir)}`);
      setChildren((m) => new Map(m).set(dir, r.entries));
      setError(null);
    } catch (e) {
      if (!dir) setError((e as Error).message);
      setExpanded((s) => { const n = new Set(s); n.delete(dir); return n; });
    } finally { loading.current.delete(dir); }
  }, []);

  useEffect(() => {
    const saved: string[] = JSON.parse(localStorage.getItem(EXP_KEY) || "[]");
    setExpanded(new Set(saved));
    load("");
    saved.forEach((d) => load(d));
  }, [load]);

  useEffect(() => { localStorage.setItem(EXP_KEY, JSON.stringify(Array.from(expanded))); }, [expanded]);

  const toggle = useCallback((path: string, open?: boolean) => {
    setExpanded((s) => {
      const n = new Set(s);
      const want = open ?? !n.has(path);
      if (want) { n.add(path); if (!children.has(path)) load(path); } else n.delete(path);
      return n;
    });
  }, [children, load]);

  const reveal = useCallback(async (path: string) => {
    const parts = path.split("/").slice(0, -1);
    const dirs = parts.map((_, i) => parts.slice(0, i + 1).join("/"));
    setExpanded((s) => { const n = new Set(s); dirs.forEach((d) => n.add(d)); return n; });
    await Promise.all(dirs.filter((d) => !children.has(d)).map(load));
  }, [children, load]);

  return {
    children, expanded, toggle, error, reveal,
    refresh: load,
    collapseAll: () => setExpanded(new Set()),
  };
}

type Row = { e: FileEntry; depth: number } | { loading: string; depth: number };

const DRAG = "text/x-cf-path";
const parent = (p: string) => (p.includes("/") ? p.slice(0, p.lastIndexOf("/")) : "");

export default function Tree({ t, projects, active, focus, setFocus, onOpen, onContext, onRename, onTrash, onMove, filter }: {
  t: TreeApi; projects: Record<string, FileProject>; active: string | null;
  focus: string | null; setFocus: (p: string | null) => void;
  onOpen: (e: FileEntry) => void; onContext: (e: FileEntry | null, x: number, y: number) => void;
  onRename: (e: FileEntry) => void; onTrash: (e: FileEntry) => void;
  /** a row dragged onto a folder (or onto a file, meaning that file's folder; "" is the top) */
  onMove: (src: string, destDir: string) => void; filter: string;
}) {
  const [dropAt, setDropAt] = useState<string | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  // a folder cannot go into itself or one of its own folders, and dropping where it already is does nothing
  const canDrop = (src: string | null, dir: string) => !!src && dir !== parent(src) && dir !== src && !dir.startsWith(`${src}/`);
  const rows = useMemo(() => {
    const out: Row[] = [];
    const f = filter.trim().toLowerCase();
    const walk = (dir: string, depth: number) => {
      const list = t.children.get(dir);
      if (!list) { out.push({ loading: dir, depth }); return; }
      for (const e of list) {
        if (f && depth === 0 && !e.name.toLowerCase().includes(f) && !(projects[e.name]?.title || "").toLowerCase().includes(f)) continue;
        out.push({ e, depth });
        if (e.dir && t.expanded.has(e.path)) walk(e.path, depth + 1);
      }
    };
    walk("", 0);
    return out;
  }, [t.children, t.expanded, filter, projects]);

  const entries = rows.filter((r): r is { e: FileEntry; depth: number } => "e" in r);
  const idx = entries.findIndex((r) => r.e.path === focus);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!focus) return;
    box.current?.querySelector(`[data-path="${CSS.escape(focus)}"]`)?.scrollIntoView({ block: "nearest" });
  // rows: the focused file may appear only once its folder has loaded
  }, [focus, rows.length]);

  const key = (ev: React.KeyboardEvent) => {
    const cur = entries[idx]?.e;
    const go = (i: number) => { const r = entries[Math.max(0, Math.min(entries.length - 1, i))]; if (r) setFocus(r.e.path); };
    if (ev.key === "ArrowDown") { ev.preventDefault(); go(idx < 0 ? 0 : idx + 1); }
    else if (ev.key === "ArrowUp") { ev.preventDefault(); go(idx - 1); }
    else if (ev.key === "Home") { ev.preventDefault(); go(0); }
    else if (ev.key === "End") { ev.preventDefault(); go(entries.length - 1); }
    else if (!cur) return;
    else if (ev.key === "ArrowRight") {
      ev.preventDefault();
      if (cur.dir && !t.expanded.has(cur.path)) t.toggle(cur.path, true); else if (cur.dir) go(idx + 1);
    } else if (ev.key === "ArrowLeft") {
      ev.preventDefault();
      if (cur.dir && t.expanded.has(cur.path)) t.toggle(cur.path, false);
      else { const parent = cur.path.split("/").slice(0, -1).join("/"); if (parent) setFocus(parent); }
    } else if (ev.key === "Enter") { ev.preventDefault(); if (cur.dir) t.toggle(cur.path); else onOpen(cur); }
    else if (ev.key === "F2") { ev.preventDefault(); onRename(cur); }
    else if (ev.key === "Delete") { ev.preventDefault(); onTrash(cur); }
  };

  return (
    <div ref={box} role="tree" aria-label="Workspace files" tabIndex={0} onKeyDown={key}
      aria-activedescendant={focus ? `row-${focus}` : undefined}
      onContextMenu={(ev) => { if (ev.target === ev.currentTarget) { ev.preventDefault(); onContext(null, ev.clientX, ev.clientY); } }}
      onDragOver={(ev) => { if (canDrop(dragging, "")) { ev.preventDefault(); if (dropAt !== "") setDropAt(""); } }}
      onDragLeave={(ev) => { if (ev.target === ev.currentTarget) setDropAt(null); }}
      onDrop={(ev) => { const src = ev.dataTransfer.getData(DRAG); ev.preventDefault(); setDropAt(null); setDragging(null); if (canDrop(src, "")) onMove(src, ""); }}
      className="min-h-0 flex-1 overflow-auto py-1 text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-sea/40">
      {t.error && <p className="px-3 py-2 text-xs text-signal-fail">{t.error}</p>}
      {rows.map((r) => {
        const pad = 8 + r.depth * 14;
        const guides = Array.from({ length: r.depth }, (_, i) => (
          <span key={i} aria-hidden className="absolute bottom-0 top-0 w-px bg-line/80" style={{ left: 15 + i * 14 }} />
        ));
        if (!("e" in r)) {
          return <div key={`l-${r.loading}`} className="relative h-[26px] text-xs leading-[26px] text-ink-muted" style={{ paddingLeft: pad + 18 }}>{guides}Loading</div>;
        }
        const e = r.e;
        const open = t.expanded.has(e.path);
        const proj = r.depth === 0 && e.dir ? projects[e.name] : undefined;
        const isActive = e.path === active;
        const isFocus = e.path === focus;
        return (
          <div key={e.path} id={`row-${e.path}`} data-path={e.path} role="treeitem" aria-selected={isActive}
            aria-expanded={e.dir ? open : undefined} aria-level={r.depth + 1}
            onClick={() => { setFocus(e.path); if (e.dir) t.toggle(e.path); else onOpen(e); }}
            onContextMenu={(ev) => { ev.preventDefault(); setFocus(e.path); onContext(e, ev.clientX, ev.clientY); }}
            draggable
            onDragStart={(ev) => { ev.dataTransfer.setData(DRAG, e.path); ev.dataTransfer.effectAllowed = "move"; setDragging(e.path); }}
            onDragEnd={() => { setDragging(null); setDropAt(null); }}
            onDragOver={(ev) => {
              const dir = e.dir ? e.path : parent(e.path);
              if (!canDrop(dragging, dir)) return;
              ev.preventDefault(); ev.stopPropagation(); ev.dataTransfer.dropEffect = "move";
              if (dropAt !== dir) setDropAt(dir);
            }}
            onDrop={(ev) => {
              const src = ev.dataTransfer.getData(DRAG); const dir = e.dir ? e.path : parent(e.path);
              ev.preventDefault(); ev.stopPropagation(); setDropAt(null); setDragging(null);
              if (canDrop(src, dir)) onMove(src, dir);
            }}
            title={proj ? `${proj.title || e.name}\n${STAGES[proj.stage || ""]?.label || ""}, ${proj.live} of ${proj.posts} posts live` : e.path}
            className={`group relative flex h-[26px] cursor-default select-none items-center gap-1.5 pr-2 ${
              isActive ? "bg-sea-tint text-ink" : "text-ink-soft hover:bg-paper"} ${isFocus ? "shadow-[inset_2px_0_0_#0E7470]" : ""} ${
              dropAt && (e.path === dropAt || e.path.startsWith(`${dropAt}/`)) ? "!bg-sea/10" : ""} ${dragging === e.path ? "opacity-50" : ""}`}
            style={{ paddingLeft: pad }}>
            {guides}
            <span className="flex w-3.5 shrink-0 justify-center text-ink-muted" aria-hidden>
              {e.dir && <svg viewBox="0 0 10 10" className={`h-2.5 w-2.5 transition-transform ${open ? "rotate-90" : ""}`}><path d="M3 1.5 7 5 3 8.5" fill="none" stroke="currentColor" strokeWidth="1.4" /></svg>}
            </span>
            <Glyph dir={e.dir} open={open} project={!!proj} name={e.name} />
            <span className={`min-w-0 flex-1 truncate ${isActive ? "font-medium" : ""} ${e.git ? "text-signal-wait-ink" : ""}`}>{e.name}</span>
            {proj?.stage && <span title={STAGES[proj.stage]?.label} className={`h-2 w-2 shrink-0 rounded-full ${STAGE_DOT[proj.stage] || "bg-line"}`} />}
            {e.dir && !!e.changed && <span className="shrink-0 text-[10.5px] tabular-nums text-signal-wait-ink" title={`${e.changed} changed files`}>{e.changed}</span>}
            {e.git && <span className="w-3 shrink-0 text-center text-[11px] font-semibold text-signal-wait-ink" title={e.git === "A" ? "New, not yet committed" : "Changed since the last commit"}>{e.git}</span>}
          </div>
        );
      })}
    </div>
  );
}
