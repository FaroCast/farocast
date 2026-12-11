"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Dest, DestKind, Destinations, destLabel, folderName, previewPath } from "./lib";

/** Asks where an image goes before anything is written: a project's platform folder, its shared assets, or the
 * unfiled collection. Starts on the last destination used and shows the exact path the file will get. */
export default function DestinationPicker({ title, what, dests, initial, hint, ext, onSave, onCancel, allowUnfiled = true }: {
  title: string; what: string; dests: Destinations | null; initial: Dest | null; hint?: string; ext?: string;
  onSave: (d: Dest) => Promise<void>; onCancel: () => void; allowUnfiled?: boolean;
}) {
  const projects = useMemo(() => dests?.projects || [], [dests]);
  const start = initial && (initial.kind !== "unfiled" || allowUnfiled) && (initial.kind === "unfiled" || projects.some((p) => p.slug === initial.project))
    ? initial : null;
  const [where, setWhere] = useState<"project" | "unfiled">(start?.kind === "unfiled" ? "unfiled" : "project");
  const [project, setProject] = useState(start && start.kind !== "unfiled" ? start.project || "" : "");
  const [folder, setFolder] = useState(start?.kind === "shared" ? "@shared" : start?.platform || "");
  const [find, setFind] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const first = useRef<HTMLInputElement>(null);
  const opener = useRef<Element | null>(null);

  useEffect(() => {
    opener.current = document.activeElement;
    first.current?.focus();
    return () => { (opener.current as HTMLElement | null)?.focus?.(); };
  }, []);

  const proj = projects.find((p) => p.slug === project);
  useEffect(() => {  // a folder the chosen project does not offer falls back to its first platform folder
    if (!proj) return;
    if (folder !== "@shared" && !proj.platforms.some((f) => f.folder === folder)) setFolder(proj.platforms[0]?.folder || "@shared");
  }, [proj, folder]);

  const shown = useMemo(() => {
    const w = find.trim().toLowerCase();
    return w ? projects.filter((p) => `${p.title} ${p.slug}`.toLowerCase().includes(w)) : projects;
  }, [find, projects]);

  const dest: Dest | null = where === "unfiled" ? { kind: "unfiled" }
    : proj ? (folder === "@shared" ? { kind: "shared", project: proj.slug } : folder ? { kind: "project" as DestKind, project: proj.slug, platform: folder } : null)
    : null;
  const path = dest ? previewPath(dest, dests, ext || "png", hint || "image") : "";

  const go = async () => {
    if (!dest) return;
    setBusy(true); setErr(null);
    try { await onSave(dest); } catch (e) { setErr((e as Error).message); setBusy(false); }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-ink/25 px-3 pt-[10vh]" onMouseDown={onCancel}>
      <form role="dialog" aria-modal="true" aria-labelledby="dest-title" aria-describedby="dest-what"
        onMouseDown={(e) => e.stopPropagation()} onSubmit={(e) => { e.preventDefault(); go(); }}
        onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }}
        className="mb-10 w-[min(560px,96vw)] rounded-lg border border-line bg-white p-5 shadow-xl">
        <h2 id="dest-title" className="text-[17px] font-semibold text-ink">{title}</h2>
        <p id="dest-what" className="mt-1 text-[13px] text-ink-muted">{what}</p>

        <fieldset className="mt-4 min-w-0">
          <legend className="text-[13px] font-medium text-ink-soft">Where should it go?</legend>
          <div className="mt-2 flex flex-wrap gap-2">
            <label className={`flex cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm ${where === "project" ? "border-sea bg-sea-tint" : "border-line"}`}>
              <input ref={first} type="radio" name="where" value="project" checked={where === "project"} onChange={() => setWhere("project")} className="accent-sea" />
              A project folder
            </label>
            {allowUnfiled && (
              <label className={`flex cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm ${where === "unfiled" ? "border-sea bg-sea-tint" : "border-line"}`}>
                <input type="radio" name="where" value="unfiled" checked={where === "unfiled"} onChange={() => setWhere("unfiled")} className="accent-sea" />
                Unfiled collection
              </label>
            )}
          </div>
        </fieldset>

        {where === "project" && (
          <div className="mt-4 grid gap-3">
            <div>
              <label htmlFor="dest-project" className="block text-[13px] font-medium text-ink-soft">Project</label>
              {projects.length > 12 && (
                <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Type to narrow the list" aria-label="Narrow the project list"
                  className="mt-1 w-full rounded-md border border-line px-2.5 py-1.5 text-sm focus:border-sea focus:outline-none focus:ring-2 focus:ring-sea/20" />
              )}
              <select id="dest-project" value={project} onChange={(e) => setProject(e.target.value)} size={Math.min(8, Math.max(3, shown.length))}
                className="mt-1 w-full rounded-md border border-line bg-white px-1 py-1 text-sm focus:border-sea focus:outline-none focus:ring-2 focus:ring-sea/20">
                {shown.map((p) => <option key={p.slug} value={p.slug}>{p.parent ? `  ${p.title} (in ${p.parent})` : p.title}</option>)}
              </select>
              {!projects.length && <p className="mt-1 text-[13px] text-ink-muted">No project folders found in the workspace.</p>}
            </div>
            {proj && (
              <div>
                <label htmlFor="dest-folder" className="block text-[13px] font-medium text-ink-soft">Folder</label>
                <select id="dest-folder" value={folder} onChange={(e) => setFolder(e.target.value)}
                  className="mt-1 w-full rounded-md border border-line bg-white px-2 py-1.5 text-sm focus:border-sea focus:outline-none focus:ring-2 focus:ring-sea/20">
                  {proj.platforms.map((f) => (
                    <option key={f.folder} value={f.folder}>{folderName(f.folder, f.platform)} images{f.exists ? "" : " (new folder)"}</option>
                  ))}
                  <option value="@shared">Shared assets, for every platform</option>
                </select>
              </div>
            )}
          </div>
        )}
        {where === "unfiled" && (
          <p className="mt-4 text-[13px] leading-relaxed text-ink-soft">
            Kept in Farocast&apos;s data folder, outside your projects. You can file it into a project later from the collection.
          </p>
        )}

        <div className="mt-4 rounded-md bg-paper px-3 py-2 text-[13px] text-ink-soft" aria-live="polite">
          {dest ? <>Saves as <code className="break-all font-mono text-[12px] text-ink">{path}</code>, with the next free number, and a provenance file next to it.</>
            : "Choose a project and a folder."}
        </div>
        {err && <p role="alert" className="mt-3 text-[13px] text-signal-fail">{err}</p>}

        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded-md border border-line px-3 py-1.5 text-sm text-ink hover:border-ink-muted">Cancel</button>
          <button type="submit" disabled={!dest || busy}
            className="rounded-md bg-sea px-3 py-1.5 text-sm font-medium text-white hover:bg-sea-dark disabled:opacity-50">
            {busy ? "Saving" : dest ? (dest.kind === "unfiled" ? "Save to collection" : "Save to project") : "Save"}
          </button>
        </div>
        {dest && <p className="sr-only" aria-live="polite">Destination: {destLabel(dest, dests)}</p>}
      </form>
    </div>
  );
}
