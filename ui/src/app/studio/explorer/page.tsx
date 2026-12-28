"use client";

// Studio > Files: the workspace as an editor. Explorer and search on the left, tabs and the editor in the middle,
// the reading preview or the file's details on the right, a status bar along the bottom.
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { EditorState } from "@codemirror/state";
import { api, fileRawUrl, FileEntry, FileProject, FileRead } from "@/studio/api";
import { STAGES } from "@/studio/Stage";
import type { Cursor } from "@/studio/files/CodeEditor";
import Preview, { splitFrontMatter } from "@/studio/files/Preview";
import Tree, { useTree } from "@/studio/files/Tree";
import RemoteBar, { useStorage } from "@/studio/files/RemoteBar";

const CodeEditor = dynamic(() => import("@/studio/files/CodeEditor"), { ssr: false,
  loading: () => <div className="p-6 text-sm text-ink-muted">Opening the editor</div> });

type Tab = {
  path: string; name: string; kind: FileRead["kind"] | "loading" | "error"; text: string; saved: string;
  sha?: string; size?: number; modified?: string; version: number; conflict?: boolean; error?: string; limit?: number;
};
type Panel = "preview" | "details" | null;
type Dialog =
  | { kind: "prompt"; title: string; label: string; value: string; action: string; submit: (v: string) => Promise<void> }
  | { kind: "confirm"; title: string; body: string; action: string; submit: () => Promise<void> };

const LS = { tabs: "cf.files.tabs", active: "cf.files.active", panel: "cf.files.panel", width: "cf.files.width",
  wrap: "cf.files.wrap", recent: "cf.files.recent" };
const isMd = (p: string) => /\.(md|markdown)$/i.test(p);
const baseName = (p: string) => p.split("/").pop() || p;
const parentOf = (p: string) => p.split("/").slice(0, -1).join("/");
const words = (s: string) => (s.match(/\S+/g) || []).length;
const fmtBytes = (n = 0) => n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`;
const LANG: Record<string, string> = { md: "Markdown", markdown: "Markdown", yaml: "YAML", yml: "YAML", json: "JSON", py: "Python",
  js: "JavaScript", mjs: "JavaScript", ts: "TypeScript", tsx: "TypeScript", css: "CSS", html: "HTML", svg: "SVG", csv: "CSV", txt: "Plain text", sh: "Shell" };
const langOf = (p: string) => LANG[(p.match(/\.([a-z0-9]+)$/i) || [])[1]?.toLowerCase() || ""] || "Plain text";

function Icon({ d, label }: { d: string; label: string }) {
  return <svg viewBox="0 0 16 16" className="h-4 w-4" aria-label={label} role="img"><path d={d} fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" /></svg>;
}
const ICON = {
  newFile: "M4 1.75h5.2L12.5 5v9.25H4zM9 1.75V5.3h3.5M8.25 8v4M6.25 10h4",
  newFolder: "M1.5 3.5a1 1 0 0 1 1-1h3.6l1.4 1.5h5.9a1 1 0 0 1 1 1v7.5a1 1 0 0 1-1 1H2.5a1 1 0 0 1-1-1zM8 7.5v4M6 9.5h4",
  refresh: "M13 8a5 5 0 1 1-1.5-3.55M13 2.5v3h-3",
  collapse: "M4 6l4-3.5L12 6M4 13.5 8 10l4 3.5",
  close: "M4.5 4.5l7 7M11.5 4.5l-7 7",
};

function IconButton({ icon, label, onClick, active }: { icon: string; label: string; onClick: () => void; active?: boolean }) {
  return (
    <button type="button" onClick={onClick} title={label} aria-pressed={active}
      className={`grid h-7 w-7 place-items-center rounded text-ink-muted hover:bg-paper hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-sea ${active ? "bg-paper text-ink" : ""}`}>
      <Icon d={icon} label={label} />
    </button>
  );
}

/** true when the window is at least `px` wide; follows resizing */
function useWide(px: number) {
  const [wide, setWide] = useState(true);
  useEffect(() => {
    const m = window.matchMedia(`(min-width: ${px}px)`);
    const on = () => setWide(m.matches);
    on();
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, [px]);
  return wide;
}

function Workbench() {
  const router = useRouter();
  // On a narrow window the explorer slides over the editor and the preview takes the whole width.
  const wide = useWide(768);
  const [treeOpen, setTreeOpen] = useState(false);
  const params = useSearchParams();
  const t = useTree();
  const [projects, setProjects] = useState<Record<string, FileProject>>({});
  const [tabs, setTabs] = useState<Tab[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [focus, setFocus] = useState<string | null>(null);
  const [side, setSide] = useState<"files" | "search">("files");
  const [filter, setFilter] = useState("");
  const [panel, setPanel] = useState<Panel>(null);
  const [width, setWidth] = useState(300);
  const [wrap, setWrap] = useState(true);
  const [cursor, setCursor] = useState<Cursor | null>(null);
  const [quick, setQuick] = useState(false);
  const [menu, setMenu] = useState<{ e: FileEntry | null; x: number; y: number } | null>(null);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [toast, setToast] = useState<{ text: string; kind: "ok" | "error" } | null>(null);
  const [jump, setJump] = useState<{ path: string; line: number; n: number } | null>(null);
  const [recent, setRecent] = useState<string[]>([]);
  const states = useRef(new Map<string, EditorState>());
  const tabsRef = useRef(tabs);
  tabsRef.current = tabs;
  const restored = useRef(false);
  const remote = useStorage();  // a bucket or another folder behind the workspace: Save locally and Update live

  const say = useCallback((text: string, kind: "ok" | "error" = "ok") => {
    setToast({ text, kind });
    window.setTimeout(() => setToast((x) => (x?.text === text ? null : x)), kind === "error" ? 7000 : 3000);
  }, []);

  const patch = (path: string, f: (x: Tab) => Partial<Tab>) =>
    setTabs((ts) => ts.map((x) => (x.path === path ? { ...x, ...f(x) } : x)));

  const open = useCallback(async (path: string, opts: { line?: number; reveal?: boolean } = {}) => {
    setActive(path);
    setFocus(path);
    setTreeOpen(false);
    if (opts.reveal !== false) t.reveal(path);
    if (opts.line) setJump({ path, line: opts.line, n: Date.now() });
    if (tabsRef.current.some((x) => x.path === path)) return;
    setTabs((ts) => [...ts, { path, name: baseName(path), kind: "loading", text: "", saved: "", version: 0 }]);
    try {
      const r = await api<FileRead>(`/api/files/read?path=${encodeURIComponent(path)}`);
      patch(path, () => ({ kind: r.kind, text: r.text || "", saved: r.text || "", sha: r.sha, size: r.size, modified: r.modified, limit: r.limit }));
      setRecent((rs) => [path, ...rs.filter((x) => x !== path)].slice(0, 12));
    } catch (e) {
      const msg = (e as Error).message;
      if (/is a folder/.test(msg)) {  // a folder link (from the Library): show it open in the tree instead of a tab
        setTabs((ts) => ts.filter((x) => x.path !== path));
        setActive((a) => (a === path ? tabsRef.current.find((x) => x.path !== path)?.path || null : a));
        t.reveal(`${path}/x`);
        setFocus(path);
        return;
      }
      patch(path, () => ({ kind: "error", error: msg }));
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [t.reveal]);

  const close = (path: string) => {
    const x = tabsRef.current.find((y) => y.path === path);
    const go = () => {
      states.current.delete(path);
      setTabs((ts) => {
        const i = ts.findIndex((y) => y.path === path);
        const next = ts.filter((y) => y.path !== path);
        if (active === path) setActive(next[Math.min(i, next.length - 1)]?.path || null);
        return next;
      });
    };
    if (x && x.text !== x.saved) {
      setDialog({ kind: "confirm", title: `Close ${x.name} without saving?`, body: "Your changes since the last save will be lost.",
        action: "Close without saving", submit: async () => go() });
    } else go();
  };

  const save = useCallback(async (path?: string | null) => {
    const x = tabsRef.current.find((y) => y.path === (path ?? active));
    if (!x || x.kind !== "text" || x.text === x.saved) return;
    try {
      const r = await api<{ sha: string; modified: string; saved: boolean }>("/api/files/write",
        { method: "PUT", body: JSON.stringify({ path: x.path, text: x.text, base_sha: x.sha }) });
      patch(x.path, () => ({ saved: x.text, sha: r.sha, modified: r.modified, conflict: false }));
      say(`Saved ${x.name}`);
      t.refresh(parentOf(x.path));
    } catch (e) {
      const msg = (e as Error).message;
      if (/changed on disk/.test(msg)) patch(x.path, () => ({ conflict: true }));
      else say(msg, "error");
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, say]);

  const reloadFromDisk = async (path: string) => {
    const r = await api<FileRead>(`/api/files/read?path=${encodeURIComponent(path)}`);
    states.current.delete(path);
    patch(path, (x) => ({ text: r.text || "", saved: r.text || "", sha: r.sha, size: r.size, modified: r.modified, conflict: false, version: x.version + 1 }));
  };

  const keepMine = async (path: string) => {
    const r = await api<FileRead>(`/api/files/read?path=${encodeURIComponent(path)}`);
    patch(path, () => ({ sha: r.sha, conflict: false }));
    tabsRef.current = tabsRef.current.map((x) => (x.path === path ? { ...x, sha: r.sha } : x));
    await save(path);
  };

  // ---- restore and persist the layout ----
  useEffect(() => {
    const w = Number(localStorage.getItem(LS.width));
    if (w) setWidth(w);
    setWrap(localStorage.getItem(LS.wrap) !== "false");
    const p = localStorage.getItem(LS.panel);
    // On a narrow window the panel covers the editor, so it starts closed there.
    setPanel((p === "preview" || p === "details") && window.matchMedia("(min-width: 768px)").matches ? p : null);
    setRecent(JSON.parse(localStorage.getItem(LS.recent) || "[]"));
    const saved: string[] = JSON.parse(localStorage.getItem(LS.tabs) || "[]");
    const act = localStorage.getItem(LS.active);
    const wanted = params.get("open");
    (async () => {
      for (const p of saved) await open(p, { reveal: false });
      if (wanted) await open(wanted, { line: Number(params.get("line")) || undefined });
      else if (act && saved.includes(act)) setActive(act);
      restored.current = true;
    })();
    api<Record<string, FileProject>>("/api/files/projects").then(setProjects).catch(() => {});
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => { if (restored.current) localStorage.setItem(LS.tabs, JSON.stringify(tabs.filter((x) => x.kind !== "error").map((x) => x.path))); }, [tabs]);
  useEffect(() => { if (restored.current && active) localStorage.setItem(LS.active, active); }, [active]);
  useEffect(() => { if (wide) localStorage.setItem(LS.panel, panel || ""); }, [panel, wide]);
  useEffect(() => { localStorage.setItem(LS.width, String(width)); }, [width]);
  useEffect(() => { localStorage.setItem(LS.wrap, String(wrap)); }, [wrap]);
  useEffect(() => { localStorage.setItem(LS.recent, JSON.stringify(recent)); }, [recent]);

  // a deep link (?open=...) arriving while the page is already open
  useEffect(() => {
    const wanted = params.get("open");
    if (wanted && restored.current) open(wanted, { line: Number(params.get("line")) || undefined });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);

  // files changed by someone else (an agent, git, another editor): clean tabs follow, edited tabs get a choice
  useEffect(() => {
    const check = async () => {
      for (const x of tabsRef.current.filter((y) => y.kind === "text")) {
        try {
          const r = await api<FileRead>(`/api/files/read?path=${encodeURIComponent(x.path)}`);
          if (r.sha && r.sha !== x.sha) {
            if (x.text === x.saved) {
              states.current.delete(x.path);
              patch(x.path, (y) => ({ text: r.text || "", saved: r.text || "", sha: r.sha, modified: r.modified, version: y.version + 1 }));
            } else patch(x.path, () => ({ conflict: true }));
          }
        } catch { patch(x.path, () => ({ kind: "error", error: "This file is no longer in the workspace." })); }
      }
    };
    window.addEventListener("focus", check);
    return () => window.removeEventListener("focus", check);
  }, []);

  // unsaved work is not lost to a closed browser tab
  useEffect(() => {
    const guard = (ev: BeforeUnloadEvent) => {
      if (tabsRef.current.some((x) => x.text !== x.saved)) { ev.preventDefault(); ev.returnValue = ""; }
    };
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, []);

  // keys that work anywhere on the page
  useEffect(() => {
    const k = (ev: KeyboardEvent) => {
      const mod = ev.ctrlKey || ev.metaKey;
      if (mod && !ev.shiftKey && ev.key.toLowerCase() === "p") { ev.preventDefault(); setQuick(true); }
      else if (mod && !ev.shiftKey && ev.key.toLowerCase() === "s") { ev.preventDefault(); save(); }
      else if (mod && ev.shiftKey && ev.key.toLowerCase() === "f") { ev.preventDefault(); setSide("search"); }
      else if (mod && ev.shiftKey && ev.key.toLowerCase() === "e") { ev.preventDefault(); setSide("files"); }
      else if (ev.key === "Escape") { setMenu(null); }
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [save]);

  // ---- file operations from the tree ----
  const dirOf = (e: FileEntry | null) => (!e ? "" : e.dir ? e.path : parentOf(e.path));
  const newEntry = (e: FileEntry | null, dir: boolean) => {
    const at = dirOf(e);
    setDialog({ kind: "prompt", title: dir ? "New folder" : "New file", label: at ? `Inside ${at}/` : "At the top of the workspace",
      value: dir ? "" : ".md", action: dir ? "Create folder" : "Create file",
      submit: async (name) => {
        const path = [at, name.trim()].filter(Boolean).join("/");
        await api("/api/files/new", { method: "POST", body: JSON.stringify({ path, dir }) });
        await t.refresh(at);
        if (at) t.toggle(at, true);
        if (!dir) await open(path); else setFocus(path);
      } });
  };
  // Moves or renames a file or folder, and keeps open tabs, the active file and recent files pointing at it.
  const relocate = async (src: string, dest: string) => {
    await api("/api/files/move", { method: "POST", body: JSON.stringify({ src, dest }) });
    const moved = (p: string) => (p === src || p.startsWith(`${src}/`) ? dest + p.slice(src.length) : p);
    setTabs((ts) => ts.map((x) => (moved(x.path) !== x.path ? { ...x, path: moved(x.path), name: baseName(moved(x.path)) } : x)));
    if (active) setActive(moved(active));
    setRecent((r) => r.map(moved));
    await t.refresh(parentOf(src));
    if (parentOf(dest) !== parentOf(src)) await t.refresh(parentOf(dest));
    setFocus(dest);
  };
  const rename = (e: FileEntry) => {
    setDialog({ kind: "prompt", title: `Rename ${e.name}`, label: `In ${parentOf(e.path) || "the top folder"}`, value: e.name, action: "Rename",
      submit: async (name) => {
        const dest = [parentOf(e.path), name.trim()].filter(Boolean).join("/");
        if (dest === e.path) return;
        await relocate(e.path, dest);
        say(`Renamed to ${name.trim()}`);
      } });
  };
  const moveInto = (src: string, dir: string) => {
    const name = baseName(src);
    const dest = [dir, name].filter(Boolean).join("/");
    setDialog({ kind: "confirm", title: `Move ${name}?`, action: "Move",
      body: `From ${parentOf(src) || "the top folder"} into ${dir || "the top folder"}. Open tabs follow it.`,
      submit: async () => {
        await relocate(src, dest);
        if (dir) t.toggle(dir, true);
        say(`Moved ${name} into ${dir || "the top folder"}`);
      } });
  };
  const trash = (e: FileEntry) => {
    setDialog({ kind: "confirm", title: `Move ${e.name} to the trash?`, action: "Move to trash",
      body: `${e.dir ? "The folder and everything in it" : "The file"} leaves the workspace and is kept in Farocast's trash folder, from where it can be put back.`,
      submit: async () => {
        const r = await api<{ kept_at: string }>("/api/files/trash", { method: "POST", body: JSON.stringify({ path: e.path }) });
        const gone = (p: string) => p === e.path || p.startsWith(`${e.path}/`);
        const left = tabsRef.current.filter((x) => !gone(x.path));
        setTabs(left);
        if (active && gone(active)) setActive(left[left.length - 1]?.path || null);
        setRecent((r) => r.filter((p) => !gone(p)));
        await t.refresh(parentOf(e.path));
        say(`Moved to the trash, kept at ${r.kept_at}`);
      } });
  };

  const cur = tabs.find((x) => x.path === active) || null;
  const dirty = (x: Tab) => x.kind === "text" && x.text !== x.saved;
  const project = cur ? projects[cur.path.split("/")[0]] : undefined;
  const stats = useMemo(() => {
    if (!cur || cur.kind !== "text") return null;
    const { fields, body } = splitFrontMatter(cur.text);
    return { fields, words: words(body) };
  }, [cur]);
  const showPreview = panel === "preview" && cur?.kind === "text" && isMd(cur.path);

  const drag = (ev: React.PointerEvent) => {
    const start = ev.clientX, w0 = width;
    const move = (m: PointerEvent) => setWidth(Math.max(220, Math.min(560, w0 + m.clientX - start)));
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };

  return (
    <div className="flex h-full min-h-0 flex-col bg-white">
      <div className="relative flex min-h-0 flex-1">
        {/* ---------- explorer ---------- */}
        {!wide && treeOpen && <button aria-label="Close the explorer" onClick={() => setTreeOpen(false)} className="absolute inset-0 z-20 bg-ink/30" />}
        <aside style={wide ? { width } : undefined} aria-label="Explorer"
          className={wide ? "flex min-h-0 shrink-0 flex-col border-r border-line bg-white"
            : `absolute inset-y-0 left-0 z-30 w-[86%] max-w-sm flex-col border-r border-line bg-white shadow-xl ${treeOpen || !tabs.length ? "flex" : "hidden"}`}>
          <div className="flex items-center gap-1 border-b border-line px-2 py-1.5">
            <div role="tablist" className="mr-auto flex gap-0.5 text-[13px]">
              {(["files", "search"] as const).map((s) => (
                <button key={s} role="tab" aria-selected={side === s} onClick={() => setSide(s)}
                  title={s === "files" ? "Files (Ctrl Shift E)" : "Search in files (Ctrl Shift F)"}
                  className={`rounded px-2 py-1 font-medium ${side === s ? "bg-paper text-ink" : "text-ink-muted hover:text-ink"}`}>
                  {s === "files" ? "Files" : "Search"}
                </button>
              ))}
            </div>
            {side === "files" && <>
              <IconButton icon={ICON.newFile} label="New file" onClick={() => newEntry(focusEntry(), false)} />
              <IconButton icon={ICON.newFolder} label="New folder" onClick={() => newEntry(focusEntry(), true)} />
              <IconButton icon={ICON.refresh} label="Refresh" onClick={() => { t.refresh(""); Array.from(t.expanded).forEach((d) => t.refresh(d)); api<Record<string, FileProject>>("/api/files/projects").then(setProjects).catch(() => {}); }} />
              <IconButton icon={ICON.collapse} label="Collapse all folders" onClick={t.collapseAll} />
            </>}
          </div>
          {side === "files" ? <>
            <div className="px-2 py-2">
              <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter projects"
                aria-label="Filter the top-level folders"
                className="w-full rounded-md border border-line bg-paper/60 px-2.5 py-1 text-[13px] placeholder:text-ink-muted focus:border-sea focus:bg-white focus:outline-none" />
            </div>
            <Tree t={t} projects={projects} active={active} focus={focus} setFocus={setFocus} filter={filter}
              onOpen={(e) => open(e.path, { reveal: false })} onContext={(e, x, y) => setMenu({ e, x, y })}
              onRename={rename} onTrash={trash} onMove={moveInto} />
          </> : <SearchPanel onOpen={(p, line) => open(p, { line })} />}
        </aside>
        {wide && <div role="separator" aria-orientation="vertical" aria-label="Resize the explorer" onPointerDown={drag}
          className="w-1 shrink-0 cursor-col-resize bg-transparent hover:bg-sea/30 active:bg-sea/50" />}

        {/* ---------- editor ---------- */}
        <section className="flex min-w-0 flex-1 flex-col" aria-label="Editor">
          {tabs.length > 0 && (
            <div className="flex min-h-[38px] items-stretch border-b border-line bg-paper">
              {!wide && (
                <button onClick={() => setTreeOpen(true)} aria-expanded={treeOpen}
                  className="shrink-0 border-r border-line px-3 text-[13px] font-medium text-ink">Files</button>
              )}
              <div className="cf-noscroll flex min-w-0 flex-1 items-stretch overflow-x-auto" role="tablist" aria-label="Open files">
              {tabs.map((x) => (
                <div key={x.path} role="tab" aria-selected={x.path === active} title={x.path}
                  onMouseDown={(ev) => { if (ev.button === 1) { ev.preventDefault(); close(x.path); } }}
                  className={`group flex max-w-[240px] shrink-0 items-center gap-1 border-r border-line pl-3 pr-1 text-[13px] ${
                    x.path === active ? "bg-white text-ink shadow-[inset_0_2px_0_#0E7470]" : "text-ink-muted hover:text-ink"}`}>
                  <button onClick={() => { setActive(x.path); setFocus(x.path); }} className={`min-w-0 truncate py-2 ${x.conflict ? "text-signal-fail" : ""}`}>{x.name}</button>
                  <button onClick={() => close(x.path)} aria-label={`Close ${x.name}${dirty(x) ? ", has unsaved changes" : ""}`}
                    className="grid h-5 w-5 shrink-0 place-items-center rounded hover:bg-line/60">
                    {dirty(x)
                      ? <span className="h-2 w-2 rounded-full bg-ink group-hover:hidden" aria-hidden />
                      : null}
                    <span className={dirty(x) ? "hidden group-hover:block" : "opacity-0 group-hover:opacity-100 focus:opacity-100"}><Icon d={ICON.close} label="" /></span>
                  </button>
                </div>
              ))}
              </div>
              <div className="flex shrink-0 items-center gap-1 border-l border-line px-1.5 md:border-l-0 md:px-2">
                <button onClick={() => setPanel(panel === "preview" ? null : "preview")} disabled={!cur || !isMd(cur.path)} aria-pressed={panel === "preview"}
                  className={`rounded px-2 py-1 text-[12.5px] font-medium disabled:opacity-40 ${panel === "preview" ? "bg-white text-sea-dark ring-1 ring-line" : "text-ink-muted hover:text-ink"}`}>Preview</button>
                <button onClick={() => setPanel(panel === "details" ? null : "details")} disabled={!cur} aria-pressed={panel === "details"}
                  className={`rounded px-2 py-1 text-[12.5px] font-medium disabled:opacity-40 ${panel === "details" ? "bg-white text-sea-dark ring-1 ring-line" : "text-ink-muted hover:text-ink"}`}>Details</button>
              </div>
            </div>
          )}
          {cur && (
            <nav aria-label="Path" className="cf-noscroll flex items-center gap-1 overflow-x-auto border-b border-line/70 px-4 py-1.5 text-[12.5px] text-ink-muted">
              {cur.path.split("/").map((seg, i, all) => {
                const p = all.slice(0, i + 1).join("/");
                const last = i === all.length - 1;
                return (
                  <span key={p} className="flex shrink-0 items-center gap-1">
                    {i > 0 && <span aria-hidden className="text-line">/</span>}
                    <button onClick={() => { t.reveal(last ? p : `${p}/x`); setFocus(p); setSide("files"); }}
                      className={`${last ? "font-medium text-ink" : "hover:text-ink"} ${i === 0 && project ? "text-sea-dark" : ""}`}>{i === 0 && project?.title ? project.title : seg}</button>
                  </span>
                );
              })}
              {project?.stage && cur.path.includes("/") && (
                <Link href={`/studio/project?slug=${encodeURIComponent(cur.path.split("/")[0])}`} className="ml-auto shrink-0 rounded bg-paper px-1.5 py-0.5 text-[11.5px] text-ink-soft hover:text-sea">
                  {STAGES[project.stage]?.label}, open in Projects
                </Link>
              )}
            </nav>
          )}
          {cur?.conflict && (
            <div role="alert" className="flex flex-wrap items-center gap-3 border-b border-signal-fail/30 bg-signal-fail/5 px-4 py-2 text-[13px] text-ink">
              <span className="font-medium text-signal-fail">{cur.name} changed on disk while you were editing it.</span>
              <button onClick={() => reloadFromDisk(cur.path)} className="rounded border border-line bg-white px-2 py-0.5 hover:border-ink-muted">Load the disk version</button>
              <button onClick={() => keepMine(cur.path)} className="rounded bg-sea px-2 py-0.5 font-medium text-white hover:bg-sea-dark">Keep mine and save</button>
              <span className="text-ink-muted">The disk version is backed up either way.</span>
            </div>
          )}
          {cur && remote?.active && (cur.kind === "text" || cur.kind === "image" || cur.kind === "pdf") && (
            <RemoteBar path={cur.path} dirty={dirty(cur)} saveLocal={() => save(cur.path)} status={remote} say={say} />
          )}
          <div className="relative flex min-h-0 flex-1">
            <div className="min-h-0 min-w-0 flex-1">
              {!cur ? <Welcome recent={recent} onOpen={(p) => open(p)} onQuick={() => setQuick(true)} />
                : cur.kind === "loading" ? <p className="p-6 text-sm text-ink-muted">Opening {cur.name}</p>
                : cur.kind === "error" ? <p role="alert" className="p-6 text-sm text-signal-fail">{cur.error}</p>
                : cur.kind === "text" ? (
                  <CodeEditor path={cur.path} version={cur.version} initial={cur.text} wrap={wrap} states={states.current}
                    onChange={(p, text) => patch(p, () => ({ text }))} onCursor={setCursor} onSave={() => save()} onQuickOpen={() => setQuick(true)}
                    jump={jump && jump.path === cur.path ? jump : null} />
                ) : <FileCard tab={cur} />}
            </div>
            {cur && (showPreview || panel === "details") && (
              <aside aria-label={showPreview ? "Preview" : "Details"}
                className={`min-h-0 overflow-y-auto overflow-x-hidden bg-sheet ${wide ? "w-[44%] min-w-[340px] max-w-[760px] border-l border-line" : "absolute inset-0 z-10"}`}>
                {showPreview ? <Preview path={cur.path} text={cur.text} />
                  : <Details tab={cur} project={project} fields={stats?.fields || []} wordCount={stats?.words} />}
              </aside>
            )}
          </div>
        </section>
      </div>

      {/* ---------- status bar ---------- */}
      <footer className="flex h-7 shrink-0 items-center gap-4 bg-ink px-3 text-[12px] text-white/75">
        <span className="min-w-0 truncate">{cur ? (wide ? cur.path : cur.name) : "No file open"}</span>
        {cur && dirty(cur) && (wide ? <span className="shrink-0 text-signal-wait-line">Unsaved, Ctrl S to save</span>
          : <button onClick={() => save()} className="shrink-0 rounded bg-signal-wait-line px-2 font-medium text-ink">Save</button>)}
        {cur && cur.kind === "text" && !dirty(cur) && <span className="text-white/50">Saved</span>}
        <span className="ml-auto flex shrink-0 items-center gap-3 sm:gap-4">
          {cur?.kind === "text" && cursor && wide && <span className="tabular-nums">Ln {cursor.line}, Col {cursor.col}{cursor.selected ? ` (${cursor.selected} selected)` : ""}</span>}
          {stats && isMd(cur?.path || "") && <span className="tabular-nums">{stats.words.toLocaleString()} words</span>}
          {cur?.kind === "text" && wide && <span>{langOf(cur.path)}</span>}
          {cur?.kind === "text" && (
            <button onClick={() => setWrap(!wrap)} aria-pressed={wrap} className="rounded px-1.5 hover:bg-white/10" title="Wrap long lines">
              {wrap ? "Wrap on" : "Wrap off"}
            </button>
          )}
          <button onClick={() => setQuick(true)} className="rounded px-1.5 hover:bg-white/10">{wide ? "Find a file (Ctrl P)" : "Find"}</button>
        </span>
      </footer>

      {menu && <ContextMenu at={menu} close={() => setMenu(null)} items={menuItems(menu.e)} />}
      {quick && <QuickOpen recent={recent} onClose={() => setQuick(false)} onOpen={(p) => { setQuick(false); open(p); }} />}
      {dialog && <DialogBox d={dialog} close={() => setDialog(null)} onError={(m) => say(m, "error")} />}
      {toast && (
        <div role={toast.kind === "error" ? "alert" : "status"}
          className={`fixed bottom-10 right-4 z-50 max-w-md rounded-md px-3 py-2 text-[13px] shadow-lg ${toast.kind === "error" ? "bg-signal-fail text-white" : "bg-ink text-white"}`}>
          {toast.text}
        </div>
      )}
    </div>
  );

  function focusEntry(): FileEntry | null {
    if (!focus) return null;
    for (const list of Array.from(t.children.values())) {
      const e = list.find((x) => x.path === focus);
      if (e) return e;
    }
    return null;
  }

  function menuItems(e: FileEntry | null): { label: string; hint?: string; danger?: boolean; run: () => void }[] {
    const copy = (s: string) => { navigator.clipboard.writeText(s); say("Path copied"); };
    if (!e) return [
      { label: "New file", run: () => newEntry(null, false) },
      { label: "New folder", run: () => newEntry(null, true) },
      { label: "Refresh", run: () => t.refresh("") },
    ];
    const items: { label: string; hint?: string; danger?: boolean; run: () => void }[] = [];
    if (!e.dir) items.push({ label: "Open", hint: "Enter", run: () => open(e.path, { reveal: false }) });
    if (e.dir) items.push({ label: "New file here", run: () => newEntry(e, false) }, { label: "New folder here", run: () => newEntry(e, true) });
    if (e.dir && projects[e.name] && !e.path.includes("/")) items.push({ label: "Open in Projects", run: () => router.push(`/studio/project?slug=${encodeURIComponent(e.name)}`) });
    items.push({ label: "Rename", hint: "F2", run: () => rename(e) }, { label: "Copy path", run: () => copy(e.path) });
    if (!e.dir) items.push({ label: "Open the raw file", run: () => window.open(fileRawUrl(e.path), "_blank") });
    items.push({ label: "Move to trash", hint: "Delete", danger: true, run: () => trash(e) });
    return items;
  }
}

function Welcome({ recent, onOpen, onQuick }: { recent: string[]; onOpen: (p: string) => void; onQuick: () => void }) {
  const keys: [string, string][] = [["Ctrl P", "Find a file by name"], ["Ctrl S", "Save"], ["Ctrl F", "Find and replace in the file"],
    ["Ctrl Shift F", "Search every file"], ["F2", "Rename in the tree"], ["Delete", "Move to the trash, from the tree"]];
  return (
    <div className="flex h-full items-start justify-center overflow-auto bg-sheet px-8 pt-[12vh]">
      <div className="w-full max-w-xl">
        <h1 className="text-[22px] font-semibold tracking-tight text-ink">Your workspace, as files</h1>
        <p className="mt-1.5 text-[14.5px] leading-relaxed text-ink-muted">
          Every project folder, post, source and image is in the tree on the left. Open a file to edit it here; each save keeps a
          backup of the version before it.
        </p>
        <button onClick={onQuick} className="mt-5 flex w-full items-center justify-between rounded-md border border-line bg-white px-3 py-2 text-left text-[14px] text-ink-muted hover:border-ink-muted">
          Find a file by name <kbd className="rounded border border-line bg-paper px-1.5 font-studio text-[12px] text-ink-soft">Ctrl P</kbd>
        </button>
        {recent.length > 0 && (
          <section className="mt-8">
            <h2 className="text-[13px] font-semibold text-ink">Opened recently</h2>
            <ul className="mt-2 divide-y divide-line/70 rounded-md border border-line bg-white">
              {recent.slice(0, 8).map((p) => (
                <li key={p}><button onClick={() => onOpen(p)} className="flex w-full items-baseline gap-3 px-3 py-1.5 text-left hover:bg-paper">
                  <span className="min-w-0 max-w-[65%] shrink-0 truncate text-[13.5px] font-medium text-ink">{baseName(p)}</span>
                  <span className="min-w-0 truncate text-[12px] text-ink-muted">{parentOf(p)}</span>
                </button></li>
              ))}
            </ul>
          </section>
        )}
        <section className="mt-8">
          <h2 className="text-[13px] font-semibold text-ink">Keys</h2>
          <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 text-[13px]">
            {keys.map(([k, v]) => <div key={k} className="contents"><dt><kbd className="rounded border border-line bg-white px-1.5 font-studio text-[12px] text-ink-soft">{k}</kbd></dt><dd className="text-ink-muted">{v}</dd></div>)}
          </dl>
        </section>
      </div>
    </div>
  );
}

function FileCard({ tab }: { tab: Tab }) {
  if (tab.kind === "image") {
    return (
      <div className="flex h-full items-center justify-center overflow-auto bg-[repeating-conic-gradient(#F3F5F7_0_25%,#fff_0_50%)] bg-[length:20px_20px] p-6">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={fileRawUrl(tab.path)} alt={tab.name} className="max-h-full max-w-full shadow-sm ring-1 ring-line" />
      </div>
    );
  }
  if (tab.kind === "pdf") return <iframe src={fileRawUrl(tab.path)} title={tab.name} className="h-full w-full border-0" />;
  return (
    <div className="p-8">
      <div className="max-w-md rounded-md border border-line bg-white p-4 text-[14px]">
        <p className="font-medium text-ink">{tab.name}</p>
        <p className="mt-1 text-ink-muted">
          {tab.kind === "too_large" ? `${fmtBytes(tab.size)}, larger than the ${fmtBytes(tab.limit)} the editor opens (Settings, files).`
            : `${fmtBytes(tab.size)}. This kind of file does not open as text.`}
        </p>
        <a href={fileRawUrl(tab.path)} target="_blank" rel="noreferrer" className="mt-3 inline-block text-sea hover:underline">Open the raw file</a>
      </div>
    </div>
  );
}

function Details({ tab, project, fields, wordCount }: { tab: Tab; project?: FileProject; fields: [string, string][]; wordCount?: number }) {
  const links = fields.filter(([, v]) => /^https?:\/\//.test(v));
  const slug = tab.path.split("/")[0];
  const row = (k: string, v: React.ReactNode) => <div className="contents"><dt className="text-ink-muted">{k}</dt><dd className="min-w-0 break-words text-ink">{v}</dd></div>;
  return (
    <div className="px-6 py-6 text-[13px]">
      <h2 className="text-[15px] font-semibold text-ink">{tab.name}</h2>
      <dl className="mt-3 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5">
        {row("Folder", parentOf(tab.path) || "Top of the workspace")}
        {row("Size", fmtBytes(tab.size))}
        {tab.modified && row("Changed", new Date(tab.modified).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }))}
        {tab.kind === "text" && row("Lines", tab.text.split("\n").length.toLocaleString())}
        {wordCount !== undefined && row("Words", wordCount.toLocaleString())}
      </dl>
      {project && tab.path.includes("/") && (
        <section className="mt-6">
          <h3 className="text-[13px] font-semibold text-ink">Project</h3>
          <p className="mt-1 text-ink-soft">{project.title}</p>
          <p className="text-ink-muted">{STAGES[project.stage || ""]?.label}, {project.live} of {project.posts} posts live</p>
          <Link href={`/studio/project?slug=${encodeURIComponent(slug)}`} className="mt-1 inline-block text-sea hover:underline">Open in Projects</Link>
        </section>
      )}
      {links.length > 0 && (
        <section className="mt-6">
          <h3 className="text-[13px] font-semibold text-ink">Live links</h3>
          <ul className="mt-1 space-y-1">{links.map(([k, v]) => (
            <li key={k}><span className="text-ink-muted">{k}</span><br /><a href={v} target="_blank" rel="noreferrer" className="break-all text-sea hover:underline">{v.replace(/^https?:\/\//, "")}</a></li>
          ))}</ul>
        </section>
      )}
      {fields.length > 0 && (
        <section className="mt-6">
          <h3 className="text-[13px] font-semibold text-ink">Front matter</h3>
          <dl className="mt-1 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">{fields.map(([k, v]) => row(k, v || "empty"))}</dl>
        </section>
      )}
    </div>
  );
}

function SearchPanel({ onOpen }: { onOpen: (path: string, line?: number) => void }) {
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<{ path: string; line: number; text: string }[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { input.current?.focus(); }, []);
  const run = async () => {
    if (!q.trim()) return;
    setBusy(true); setErr(null);
    try { setRes((await api<{ lines: { path: string; line: number; text: string }[] }>(`/api/files/search?content=true&q=${encodeURIComponent(q)}`)).lines); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const groups = useMemo(() => {
    const m = new Map<string, { line: number; text: string }[]>();
    (res || []).forEach((r) => m.set(r.path, [...(m.get(r.path) || []), r]));
    return Array.from(m.entries());
  }, [res]);
  const mark = (text: string) => {
    const i = text.toLowerCase().indexOf(q.toLowerCase());
    if (i < 0 || !q) return text;
    return <>{text.slice(0, i)}<mark className="rounded-sm bg-signal-wait-mark text-ink">{text.slice(i, i + q.length)}</mark>{text.slice(i + q.length)}</>;
  };
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <form className="px-2 py-2" onSubmit={(e) => { e.preventDefault(); run(); }}>
        <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search every file, then Enter" aria-label="Search every file"
          className="w-full rounded-md border border-line bg-paper/60 px-2.5 py-1 text-[13px] placeholder:text-ink-muted focus:border-sea focus:bg-white focus:outline-none" />
      </form>
      <div className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden pb-3 text-[12.5px]">
        {busy && <p className="px-3 text-ink-muted">Searching</p>}
        {err && <p className="px-3 text-signal-fail">{err}</p>}
        {res && !busy && <p className="px-3 pb-1 text-ink-muted">{res.length ? `${res.length} lines in ${groups.length} files` : "No line contains that text."}</p>}
        {groups.map(([path, lines]) => (
          <div key={path} className="mt-1">
            <button onClick={() => onOpen(path, lines[0].line)} className="flex w-full items-baseline gap-2 px-3 py-0.5 text-left hover:bg-paper" title={path}>
              <span className="min-w-0 max-w-[70%] shrink-0 truncate font-medium text-ink">{baseName(path)}</span>
              <span className="min-w-0 truncate text-[11.5px] text-ink-muted">{parentOf(path)}</span>
            </button>
            {lines.map((l) => (
              <button key={l.line} onClick={() => onOpen(path, l.line)} className="flex w-full gap-2 py-0.5 pl-6 pr-3 text-left hover:bg-paper">
                <span className="w-8 shrink-0 text-right tabular-nums text-ink-muted">{l.line}</span>
                <span className="min-w-0 truncate text-ink-soft">{mark(l.text)}</span>
              </button>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

function QuickOpen({ recent, onClose, onOpen }: { recent: string[]; onClose: () => void; onOpen: (p: string) => void }) {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<string[]>(recent);
  const [i, setI] = useState(0);
  useEffect(() => {
    if (!q.trim()) { setItems(recent); setI(0); return; }
    const h = window.setTimeout(() => {
      api<{ files: { path: string }[] }>(`/api/files/search?q=${encodeURIComponent(q)}`)
        .then((r) => { setItems(r.files.map((f) => f.path)); setI(0); }).catch(() => setItems([]));
    }, 140);
    return () => window.clearTimeout(h);
  }, [q, recent]);
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-ink/20 pt-[12vh]" onMouseDown={onClose}>
      <div role="dialog" aria-modal="true" aria-label="Find a file" onMouseDown={(e) => e.stopPropagation()}
        className="w-[min(640px,92vw)] overflow-hidden rounded-lg border border-line bg-white shadow-xl">
        <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="File name or part of its path"
          aria-label="File name" role="combobox" aria-expanded="true" aria-controls="quick-list" aria-activedescendant={items[i] ? `q-${i}` : undefined}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setI(Math.min(items.length - 1, i + 1)); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setI(Math.max(0, i - 1)); }
            else if (e.key === "Enter" && items[i]) { e.preventDefault(); onOpen(items[i]); }
            else if (e.key === "Escape") onClose();
          }}
          className="w-full border-b border-line px-4 py-3 text-[15px] outline-none placeholder:text-ink-muted" />
        <ul id="quick-list" role="listbox" className="max-h-[50vh] overflow-auto py-1">
          {!q && items.length > 0 && <li className="px-4 py-1 text-[12px] text-ink-muted">Opened recently</li>}
          {items.length === 0 && <li className="px-4 py-3 text-[13px] text-ink-muted">{q ? "No file matches." : "Type part of a file name."}</li>}
          {items.slice(0, 80).map((p, k) => (
            <li key={p} id={`q-${k}`} role="option" aria-selected={k === i}>
              <button onMouseEnter={() => setI(k)} onClick={() => onOpen(p)}
                className={`flex w-full items-baseline gap-3 px-4 py-1.5 text-left ${k === i ? "bg-sea-tint" : ""}`}>
                <span className="min-w-0 max-w-[65%] shrink-0 truncate text-[14px] font-medium text-ink">{baseName(p)}</span>
                <span className="min-w-0 truncate text-[12px] text-ink-muted">{parentOf(p)}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function ContextMenu({ at, close, items }: { at: { x: number; y: number }; close: () => void;
  items: { label: string; hint?: string; danger?: boolean; run: () => void }[] }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const off = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) close(); };
    window.addEventListener("mousedown", off);
    return () => window.removeEventListener("mousedown", off);
  }, [close]);
  const top = Math.min(at.y, window.innerHeight - items.length * 32 - 16);
  return (
    <div ref={ref} role="menu" style={{ left: Math.min(at.x, window.innerWidth - 230), top }}
      onKeyDown={(e) => {
        const bs = Array.from(ref.current?.querySelectorAll<HTMLButtonElement>("button") || []);
        const k = bs.indexOf(document.activeElement as HTMLButtonElement);
        if (e.key === "ArrowDown") { e.preventDefault(); bs[(k + 1) % bs.length]?.focus(); }
        if (e.key === "ArrowUp") { e.preventDefault(); bs[(k - 1 + bs.length) % bs.length]?.focus(); }
        if (e.key === "Escape") close();
      }}
      className="fixed z-50 w-[220px] rounded-md border border-line bg-white py-1 text-[13px] shadow-lg">
      {items.map((it) => (
        <button key={it.label} role="menuitem" onClick={() => { close(); it.run(); }}
          className={`flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-paper focus:bg-paper focus:outline-none ${it.danger ? "text-signal-fail" : "text-ink"}`}>
          {it.label}{it.hint && <span className="text-[11.5px] text-ink-muted">{it.hint}</span>}
        </button>
      ))}
    </div>
  );
}

function DialogBox({ d, close, onError }: { d: Dialog; close: () => void; onError: (m: string) => void }) {
  const [v, setV] = useState(d.kind === "prompt" ? d.value : "");
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const el = input.current;
    if (el) { el.focus(); const dot = el.value.lastIndexOf("."); el.setSelectionRange(0, dot > 0 ? dot : el.value.length); }
  }, []);
  const go = async () => {
    setBusy(true);
    try { if (d.kind === "prompt") await d.submit(v); else await d.submit(); close(); }
    catch (e) { onError((e as Error).message); setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-ink/20 pt-[18vh]" onMouseDown={close}>
      <form role="dialog" aria-modal="true" aria-labelledby="dlg-title" onMouseDown={(e) => e.stopPropagation()}
        onSubmit={(e) => { e.preventDefault(); go(); }} onKeyDown={(e) => { if (e.key === "Escape") close(); }}
        className="w-[min(460px,92vw)] rounded-lg border border-line bg-white p-5 shadow-xl">
        <h2 id="dlg-title" className="text-[16px] font-semibold text-ink">{d.title}</h2>
        {d.kind === "prompt" ? <>
          <label className="mt-3 block text-[13px] text-ink-muted" htmlFor="dlg-input">{d.label}</label>
          <input id="dlg-input" ref={input} value={v} onChange={(e) => setV(e.target.value)}
            className="mt-1 w-full rounded-md border border-line px-2.5 py-1.5 text-[14px] focus:border-sea focus:outline-none focus:ring-2 focus:ring-sea/20" />
        </> : <p className="mt-2 text-[14px] leading-relaxed text-ink-soft">{d.body}</p>}
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={close} className="rounded-md border border-line px-3 py-1.5 text-[14px] text-ink hover:border-ink-muted">Cancel</button>
          <button type="submit" autoFocus={d.kind === "confirm"} disabled={busy || (d.kind === "prompt" && !v.trim())}
            className={`rounded-md px-3 py-1.5 text-[14px] font-medium text-white disabled:opacity-50 ${/trash|without saving/i.test(d.action) ? "bg-signal-fail hover:bg-signal-fail-dark" : "bg-sea hover:bg-sea-dark"}`}>
            {busy ? "Working" : d.action}
          </button>
        </div>
      </form>
    </div>
  );
}

export default function FilesPage() {
  return <Suspense fallback={<p className="p-6 text-sm text-ink-muted">Opening Files</p>}><Workbench /></Suspense>;
}
