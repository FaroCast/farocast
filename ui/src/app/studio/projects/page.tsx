"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { api, LibraryResp, Project } from "@/studio/api";
import { Button, fmtDate, Notice, PageHeader, platformName, useApi } from "@/studio/ui";
import { StagePill, STAGES } from "@/studio/Stage";
import { SyncPanel } from "@/studio/SyncPanel";
import FilterMenu, { FilterValue, passes } from "@/studio/FilterMenu";
import PlatformLogo from "@/studio/PlatformLogo";

// Platform columns: those your projects actually use, in this order (the first five when there are none yet).
const ORDER = ["substack", "medium", "linkedin_newsletter", "linkedin", "linkedin_page", "x", "bluesky", "mastodon", "instagram", "facebook", "youtube", "rumble", "vimeo"];
function Cell({ p }: { p?: { posts: number; live: number; urls: string[] } }) {
  if (!p) return <span className="text-line" aria-label="nothing">-</span>;
  const all = p.live === p.posts;
  const dot = <span className={`inline-block h-2.5 w-2.5 rounded-full ${all ? "bg-signal-live" : p.live ? "bg-sea" : "border-2 border-signal-draft"}`} />;
  const label = `${p.live} of ${p.posts} live`;
  return p.urls[0]
    ? <a href={p.urls[0]} target="_blank" rel="noreferrer" title={`${label}; open the live post`} aria-label={label}>{dot}</a>
    : <span title={label} aria-label={label}>{dot}</span>;
}

export default function Projects() {
  const router = useRouter();
  const { data, error, reload } = useApi<LibraryResp>("/api/library");
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<FilterValue>({});
  const [sort, setSort] = useState<"recent" | "name">("recent");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");

  const projects = useMemo(() => data?.projects || [], [data]);
  const COLS = useMemo(() => {
    const used = ORDER.filter((c) => projects.some((p: Project) => p.platforms[c]));
    return used.length ? used : ORDER.slice(0, 5);
  }, [projects]);
  const counts = useMemo(() => projects.reduce<Record<string, number>>((a, p) => ({ ...a, [p.stage]: (a[p.stage] || 0) + 1 }), {}), [projects]);
  const titleOf = useMemo(() => Object.fromEntries(projects.map((p) => [p.slug, p.title])), [projects]);
  const rows = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const missing = (p: Project) => COLS.filter((c) => !(p.platforms[c]?.live));
    const r = projects.filter((p: Project) =>
      passes(filter, "stage", p.stage) && passes(filter, "missing", missing(p)) && passes(filter, "live", COLS.filter((c) => p.platforms[c]?.live)) &&
      passes(filter, "record", p.issues.length ? "gaps" : "clean") &&
      words.every((w) => `${p.title} ${p.slug}`.toLowerCase().includes(w)));
    return r.sort((a, b) => sort === "name" ? a.title.localeCompare(b.title) : (b.last_date || "").localeCompare(a.last_date || ""));
  }, [projects, q, filter, sort, COLS]);
  const groups = useMemo(() => [
    { id: "stage", label: "Stage", options: Object.keys(STAGES).filter((s) => counts[s]).map((s) => ({ value: s, label: STAGES[s].label, count: counts[s] })) },
    { id: "missing", label: "Not live yet on", chip: "Not live on", options: COLS.map((c) => ({ value: c, label: platformName(c), icon: <PlatformLogo platform={c} size={16} />,
      count: projects.filter((p) => !p.platforms[c]?.live).length })) },
    { id: "live", label: "Live on", chip: "Live on", options: COLS.map((c) => ({ value: c, label: platformName(c), icon: <PlatformLogo platform={c} size={16} />,
      count: projects.filter((p) => p.platforms[c]?.live).length })).filter((o) => o.count) },
    { id: "record", label: "Record", options: [{ value: "gaps", label: "Has gaps in the record", count: projects.filter((p) => p.issues.length).length }] },
  ], [projects, counts, COLS]);

  async function audit() {
    setBusy(true); setMsg(null);
    try {
      const r = await api<{ projects: number; changes: unknown[]; issues: number }>("/api/library/audit", { method: "POST" });
      setMsg({ kind: "ok", text: `Checked ${r.projects} projects: ${r.changes.length} change${r.changes.length === 1 ? "" : "s"} recorded, ${r.issues} gaps in the record.` });
      reload();
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
    finally { setBusy(false); }
  }

  async function create() {
    if (!title.trim()) return;
    try {
      const r = await api<{ slug: string }>("/api/library", { method: "POST", body: JSON.stringify({ title }) });
      router.push(`/studio/project?slug=${encodeURIComponent(r.slug)}`);
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  }

  return (
    <>
      <PageHeader title="Projects"
        lead="Every topic folder is a project: its research, images, videos and a post for each platform. Studio reads the folder as it is and checks each project's record.">
        <Button variant="quiet" onClick={audit} disabled={busy}>{busy ? "Checking..." : "Check all projects now"}</Button>
        <Button onClick={() => setCreating((x) => !x)}>New project</Button>
      </PageHeader>
      <SyncPanel onApplied={reload} />
      {creating && (
        <form onSubmit={(e) => { e.preventDefault(); create(); }} className="mb-5 flex flex-wrap items-end gap-2 rounded-lg border border-sea/40 bg-white p-4">
          <label className="min-w-[20rem] flex-1 text-sm">
            <span className="font-medium">Title</span>
            <input value={title} onChange={(e) => setTitle(e.target.value)} autoFocus placeholder="What is it about?"
              className="mt-1 block w-full rounded-md border border-line px-2 py-1.5" />
          </label>
          <Button type="submit" disabled={!title.trim()}>Create the folder</Button>
          <p className="w-full text-xs text-ink-muted">Creates the folder with posts, images, videos and pdf for each platform, references and an outline.</p>
        </form>
      )}
      {error && <Notice kind="error">{error}</Notice>}
      {msg && <div className="mb-4"><Notice kind={msg.kind}>{msg.text}</Notice></div>}

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <FilterMenu groups={groups} value={filter} onChange={setFilter} results={rows.length} noun="projects" />
        <span className="text-sm text-ink-muted">{rows.length === projects.length ? `${projects.length} projects` : `${rows.length} of ${projects.length} projects`}</span>
        <span className="ml-auto flex items-center gap-2">
          <label htmlFor="q" className="sr-only">Search</label>
          <input id="q" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search titles"
            className="w-56 rounded-md border border-line bg-white px-2 py-1 text-sm" />
          <select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value as "recent" | "name")} className="rounded-md border border-line bg-white px-2 py-1 text-sm">
            <option value="recent">Newest first</option><option value="name">By title</option>
          </select>
        </span>
      </div>

      <p className="mb-2 flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-ink-muted" aria-label="What the dots mean">
        <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-signal-live" aria-hidden />every post for that platform is live (click it to open)</span>
        <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full border border-ink-muted" aria-hidden />drafts only</span>
        <span className="flex items-center gap-1.5"><span className="text-ink-muted/60" aria-hidden>-</span>no post for that platform</span>
      </p>
      <div className="overflow-x-auto rounded-lg border border-line bg-white">
        <table className="w-full text-sm">
          <thead className="border-b border-line text-left text-xs text-ink-muted">
            <tr>
              <th className="px-4 py-2 font-medium">Project</th>
              <th className="px-2 py-2 font-medium">Stage</th>
              {COLS.map((c) => <th key={c} className="px-2 py-2 text-center font-medium" title={platformName(c)}><span className="inline-flex"><PlatformLogo platform={c} size={18} /></span></th>)}
              <th className="px-2 py-2 text-right font-medium">Research</th>
              <th className="px-2 py-2 text-right font-medium">Images</th>
              <th className="px-2 py-2 font-medium">Last</th>
              <th className="px-4 py-2 font-medium">Gaps</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((p) => (
              <tr key={p.slug} className="group hover:bg-paper">
                <td className="max-w-[26rem] px-4 py-2.5">
                  <Link href={`/studio/project?slug=${encodeURIComponent(p.slug)}`} className="font-medium text-ink hover:text-sea">{p.title}</Link>
                  {p.folder !== false && (
                    <Link href={`/studio/explorer?open=${encodeURIComponent(p.dir || p.slug)}`} aria-label={`Open the ${p.title} folder in Files`}
                      className="ml-2 text-xs text-ink-muted opacity-0 hover:text-sea focus:opacity-100 group-hover:opacity-100">Files</Link>
                  )}
                  {p.folder === false && <span className="block text-xs text-ink-muted">Saved idea, no folder yet</span>}
                  {p.parent && <span className="block text-xs text-ink-muted">in {titleOf[p.parent] || p.parent}</span>}
                  {!!p.children?.length && <span className="block text-xs text-ink-muted">holds {p.children.length} projects</span>}
                </td>
                <td className="px-2 py-2.5"><StagePill stage={p.stage} /></td>
                {COLS.map((c) => <td key={c} className="px-2 py-2.5 text-center"><Cell p={p.platforms[c]} /></td>)}
                <td className="px-2 py-2.5 text-right tabular-nums text-ink-soft">{p.counts.research || ""}</td>
                <td className="px-2 py-2.5 text-right tabular-nums text-ink-soft">{p.counts.images || ""}</td>
                <td className="whitespace-nowrap px-2 py-2.5 text-ink-soft">{p.last_date ? fmtDate(p.last_date) : ""}</td>
                <td className="px-4 py-2.5 text-xs">{p.issues.length ? <span className="text-signal-wait-ink">{p.issues.length}</span> : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <p className="p-6 text-sm text-ink-muted">Nothing matches. Clear the search or pick another stage.</p>}
      </div>
      <p className="mt-3 text-xs text-ink-muted">
        {data?.audit ? ` Last check ${fmtDate(data.audit.at, true)}.` : ""} Studio can check every project on its own; turn that on in Settings, Safety and schedule (library audit hours).
      </p>
    </>
  );
}
