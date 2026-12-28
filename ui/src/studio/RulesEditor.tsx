"use client";

import { useEffect, useState } from "react";
import { api, RuleFile } from "@/studio/api";
import { Button, fmtDate, Notice, platformName, useApi } from "@/studio/ui";

type Rules = { folder: string; files: RuleFile[]; lint: { path: string; text: string } };

const NEW_RULE = `---
title: New rule set
applies_to: [all]
used_by: [derive, review]
---
- `;

const JOBS: Record<string, string> = { ideas: "brainstorm", derive: "writing posts", review: "check before posting" };

/** The writing rules the agents follow: read, change, add, rename and remove rule files. Shown in Settings. */
export default function RulesEditor() {
  const { data, error, reload } = useApi<Rules>("/api/rules");
  const [sel, setSel] = useState<string>("voice.md");
  const [text, setText] = useState("");
  const [newName, setNewName] = useState("");
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);

  const current = data?.files.find((f) => f.name === sel);
  const original = sel === "lint.yaml" ? data?.lint.text : current?.text ?? (sel === newName ? NEW_RULE : "");
  const dirty = text !== (original ?? "");

  useEffect(() => { setText(original ?? ""); setMsg(null); }, [sel, original]);

  const save = async () => {
    setSaving(true);
    try {
      await api(`/api/rules/${encodeURIComponent(sel)}`, { method: "PUT", body: JSON.stringify({ text }) });
      setMsg({ kind: "ok", text: "Saved. The agents use it from their next task; the old version was kept as a backup." });
      await reload();
      return true;
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); return false; }
    finally { setSaving(false); }
  };

  const [leaving, setLeaving] = useState<string | null>(null); // a rule file picked while this one has unsaved changes
  const pick = (name: string) => {
    if (dirty && name !== sel) { setLeaving(name); return; }
    setSel(name);
  };

  // rename and remove, each confirmed inside the page
  const [renaming, setRenaming] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const slug = (v: string) => v.trim().toLowerCase().replace(/\.md$/, "").replace(/[^a-z0-9-]+/g, "-").replace(/^-|-$/g, "");
  const rename = async () => {
    const to = `${slug(renaming || "")}.md`;
    if (!renaming || to === ".md" || to === sel) { setRenaming(null); return; }
    try {
      await api(`/api/rules/${encodeURIComponent(sel)}/rename`, { method: "POST", body: JSON.stringify({ name: to }) });
      setRenaming(null); await reload(); setSel(to);
      setMsg({ kind: "ok", text: `Renamed to ${to}.` });
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  };
  const remove = async () => {
    try {
      const r = await api<{ kept_at: string }>(`/api/rules/${encodeURIComponent(sel)}`, { method: "DELETE" });
      setRemoving(false); await reload(); setSel(data?.files.find((f) => f.name !== sel)?.name || "lint.yaml");
      setMsg({ kind: "ok", text: `Removed. The agents no longer read it; a copy is kept at ${r.kept_at}.` });
    } catch (e) { setRemoving(false); setMsg({ kind: "error", text: (e as Error).message }); }
  };

  // the platform starter pack from examples/rules/platforms: copied in only when asked, never over your own files
  const [packing, setPacking] = useState(false);
  const installPack = async () => {
    setPacking(true);
    try {
      const r = await api<{ copied: string[]; skipped: string[] }>("/api/rules/install-pack", { method: "POST", body: JSON.stringify({ pack: "platforms" }) });
      await reload();
      const kept = r.skipped.length ? ` Kept your own ${r.skipped.join(", ")} as they were.` : "";
      setMsg({ kind: "ok", text: r.copied.length ? `Added ${r.copied.length} rule files: ${r.copied.join(", ")}.${kept}` : `Nothing to add; you already have every file in the pack.${kept}` });
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
    finally { setPacking(false); }
  };

  const create = () => {
    const n = newName.trim().toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-|-$/g, "");
    if (!n) return;
    const name = `${n}.md`;
    setNewName(name);
    setSel(name);
    setText(NEW_RULE);
  };

  return (
    <>
      {error && <Notice kind="error">{error}</Notice>}
      {leaving && (
        <div role="alertdialog" aria-label="Unsaved changes" className="mb-4 flex flex-wrap items-center gap-3 rounded-md border border-signal-wait/50 bg-signal-wait-tint px-3 py-2 text-sm">
          <span className="text-signal-wait-ink">{sel} has unsaved changes.</span>
          <Button onClick={async () => { const to = leaving; setLeaving(null); if (await save()) setSel(to); }}>Save and open {leaving}</Button>
          <Button variant="quiet" onClick={() => { const to = leaving; setLeaving(null); setSel(to); }}>Discard them</Button>
          <Button variant="quiet" onClick={() => setLeaving(null)}>Stay here</Button>
        </div>
      )}
      <div className="grid gap-6 lg:grid-cols-[17rem_1fr]">
        <nav aria-label="Rule files" className="space-y-4">
          <ul className="divide-y divide-line rounded-lg border border-line bg-white">
            {data?.files.map((f) => (
              <li key={f.name}>
                <button onClick={() => pick(f.name)} aria-current={sel === f.name ? "true" : undefined}
                  className={`block w-full px-3 py-2.5 text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-sea ${sel === f.name ? "bg-sea-tint" : "hover:bg-paper"}`}>
                  <span className="block text-sm font-medium">{f.title}</span>
                  <span className="block text-xs text-ink-muted">
                    {f.applies_to.length ? (f.applies_to.includes("all") ? "All platforms" : f.applies_to.map(platformName).join(", ")) : "Not applied"}
                    {f.used_by.length ? `; ${f.used_by.map((j) => JOBS[j] || j).join(", ")}` : ""}
                  </span>
                </button>
              </li>
            ))}
            <li>
              <button onClick={() => pick("lint.yaml")} aria-current={sel === "lint.yaml" ? "true" : undefined}
                className={`block w-full px-3 py-2.5 text-left ${sel === "lint.yaml" ? "bg-sea-tint" : "hover:bg-paper"}`}>
                <span className="block text-sm font-medium">Automatic checks</span>
                <span className="block text-xs text-ink-muted">{data?.lint.path}; blocks or warns before approval</span>
              </button>
            </li>
          </ul>
          <form onSubmit={(e) => { e.preventDefault(); create(); }} className="space-y-2">
            <label htmlFor="newrule" className="block text-sm font-medium">Add a rule file</label>
            <div className="flex gap-2">
              <input id="newrule" value={newName.replace(/\.md$/, "")} onChange={(e) => setNewName(e.target.value)}
                placeholder="for example, tiktok" className="min-w-0 flex-1 rounded-md border border-line bg-white px-2 py-1.5 text-sm" />
              <Button type="submit" variant="quiet">Add</Button>
            </div>
          </form>
          <div className="space-y-1.5 rounded-lg border border-line bg-white p-3">
            <p className="text-sm font-medium">Platform starter pack</p>
            <p className="text-xs text-ink-muted">Rule files for Substack, Medium, LinkedIn, X, Bluesky, Mastodon, Instagram and Facebook, plus image sizes per platform. Files you already have are left as they are.</p>
            <Button variant="quiet" onClick={installPack} disabled={packing}>{packing ? "Adding..." : "Add the platform rules"}</Button>
          </div>
          <p className="text-xs text-ink-muted">How the agents write and what they check. Files live in {data?.folder}. They stay in your content folder and never go into Farocast&apos;s own code.</p>
        </nav>

        <section aria-label="Editor" className="min-w-0">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold">{sel === "lint.yaml" ? "Automatic checks" : current?.title || sel}</h2>
              <p className="text-xs text-ink-muted">{sel}{current ? `, changed ${fmtDate(current.updated, true)}` : ""}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              {current && !renaming && !removing && <>
                <Button variant="quiet" onClick={() => setRenaming(sel.replace(/\.md$/, ""))}>Rename</Button>
                <Button variant="danger" onClick={() => setRemoving(true)}>Remove</Button>
              </>}
              <Button variant="quiet" disabled={!dirty || saving} onClick={() => setText(original ?? "")}>Undo changes</Button>
              <Button disabled={!dirty || saving} onClick={save}>{saving ? "Saving..." : "Save"}</Button>
            </div>
          </div>
          {renaming !== null && (
            <form onSubmit={(e) => { e.preventDefault(); rename(); }} className="mb-3 flex flex-wrap items-center gap-2 rounded-md border border-line bg-white px-3 py-2 text-sm">
              <label htmlFor="rename-rule">New name</label>
              <input id="rename-rule" autoFocus value={renaming} onChange={(e) => setRenaming(e.target.value)}
                className="rounded-md border border-line px-2 py-1 font-mono text-sm" />
              <span className="text-ink-muted">.md</span>
              <Button type="submit">Rename</Button>
              <Button type="button" variant="quiet" onClick={() => setRenaming(null)}>Cancel</Button>
            </form>
          )}
          {removing && (
            <div role="alertdialog" aria-label="Remove rule file" className="mb-3 flex flex-wrap items-center gap-3 rounded-md border border-signal-fail/30 bg-signal-fail/5 px-3 py-2 text-sm">
              <span>Remove {current?.title || sel}? The agents stop using it; a copy is kept in the backups folder.</span>
              <Button variant="danger" onClick={remove}>Remove it</Button>
              <Button variant="quiet" onClick={() => setRemoving(false)}>Keep it</Button>
            </div>
          )}
          {sel !== "lint.yaml" && (
            <p className="mb-2 text-xs text-ink-muted">
              The top block says where the file applies: <code>applies_to</code> lists platforms (or <code>all</code>), <code>used_by</code> lists
              the jobs that read it (ideas, derive, review).
            </p>
          )}
          <textarea value={text} onChange={(e) => setText(e.target.value)} spellCheck={sel !== "lint.yaml"}
            aria-label={`Contents of ${sel}`}
            className="h-[62vh] w-full resize-y rounded-lg border border-line bg-white p-4 font-mono text-[13px] leading-relaxed focus:border-sea focus:outline-none" />
          {msg && <div className="mt-3"><Notice kind={msg.kind}>{msg.text}</Notice></div>}
        </section>
      </div>
    </>
  );
}
