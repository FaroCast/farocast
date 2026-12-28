"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { api, Entry, filesLink, LibPost, projectFileUrl, ProjectDetail } from "@/studio/api";
import { Icon } from "@/studio/icons";
import PlatformLogo from "@/studio/PlatformLogo";
import { StagePill } from "@/studio/Stage";
import { Button, fmtDate, Notice, platformName, StatusPill, useApi } from "@/studio/ui";

type Record_ = { items: { id: string; platform: string; status: string; title: string; source_path: string | null; url: string | null; published_at: string | null }[] };
const TABS = ["Overview", "Posts", "Research", "Images and videos", "Outline", "Record"] as const;
type Tab = typeof TABS[number];
const ORDER = ["substack", "medium", "linkedin_newsletter", "linkedin", "linkedin_page", "x", "instagram", "facebook", "youtube", "rumble", "vimeo", "peertube", "internet_archive", "tiktok"];
const rank = (p: string) => (ORDER.includes(p) ? ORDER.indexOf(p) : ORDER.length);

/** Shows one text file of the project (a post, a source, the outline) beside the list. */
function Viewer({ slug, path, base, onClose }: { slug: string; path: string; base: string; onClose: () => void }) {
  const { data, error } = useApi<{ text: string }>(`/api/library/${slug}/file?path=${encodeURIComponent(path)}`, [path]);
  return (
    <aside aria-label="File" className="sticky top-4 flex max-h-[85vh] flex-col rounded-lg border border-line bg-white">
      <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-2.5">
        <p className="min-w-0 truncate text-xs text-ink-muted">{path}</p>
        <span className="flex shrink-0 gap-3 text-xs">
          <Link href={filesLink(base + path)} className="font-medium text-sea hover:underline">Edit in the project explorer</Link>
          <button onClick={() => navigator.clipboard.writeText(data?.text || "")} className="text-sea hover:underline">Copy text</button>
          <button onClick={onClose} className="text-ink-soft hover:text-ink" aria-label="Close the file">Close</button>
        </span>
      </div>
      {error && <div className="p-4"><Notice kind="error">{error}</Notice></div>}
      <pre className="overflow-auto whitespace-pre-wrap p-4 font-studio text-[14px] leading-relaxed text-ink">{data?.text ?? "Loading..."}</pre>
    </aside>
  );
}

function PostRow({ p, slug, picked, onPick, onView, viewing }:
  { p: LibPost; slug: string; picked: boolean; onPick: (v: boolean) => void; onView: () => void; viewing: boolean }) {
  return (
    <li className={`grid grid-cols-[1.25rem_1fr_auto] items-start gap-3 px-4 py-3 ${viewing ? "bg-sea-tint/50" : ""}`}>
      <input type="checkbox" disabled={p.live} checked={picked} onChange={(e) => onPick(e.target.checked)} className="mt-1 accent-sea"
        aria-label={p.live ? "Already live" : `Send ${p.file} for approval`} />
      <div className="min-w-0">
        <button onClick={onView} className="block max-w-full truncate text-left text-sm font-medium hover:text-sea">{p.title}</button>
        <p className="truncate text-xs text-ink-muted">
          {p.file}, {p.words.toLocaleString()} words{p.date ? `, ${fmtDate(p.date)}` : ""}{p.pdfs.length ? ", PDF kept" : ""}{p.images ? `, ${p.images} images` : ""}
        </p>
        {Object.keys(p.links).length > 0 && (
          <p className="truncate text-xs text-ink-muted">Points to {Object.values(p.links).map((u, i) => (
            <a key={i} href={u} target="_blank" rel="noreferrer" className="mr-2 text-sea hover:underline">{u.replace(/^https?:\/\//, "").slice(0, 48)}</a>))}</p>
        )}
        {p.issues.map((i) => <p key={i} className="text-xs text-signal-wait-ink">{i}</p>)}
        {p.notes.map((i) => <p key={i} className="text-xs text-ink-muted">{i}</p>)}
      </div>
      <div className="flex flex-col items-end gap-1.5">
        <StatusPill status={p.live ? "published" : p.status === "ready" ? "approved" : "draft"} />
        {p.url && <a href={p.url} target="_blank" rel="noreferrer" className="text-xs text-sea hover:underline">Open live</a>}
        <Link href={filesLink(p.path)} className="text-xs text-ink-muted hover:text-sea hover:underline">Edit</Link>
        {p.pdfs[0] && <a href={projectFileUrl(slug, p.pdfs[0], true)} target="_blank" rel="noreferrer" className="text-xs text-sea hover:underline">PDF</a>}
      </div>
    </li>
  );
}


const LONG_FORM = ["substack", "medium"];
const DERIVED = ["linkedin", "linkedin_page", "x", "instagram", "facebook"];

/** One row per platform the project should reach: what is there, what is not, and the next thing to do. */
function Overview({ data, slug, entries, base, onView, onSend }:
  { data: ProjectDetail; slug: string; entries: Entry[]; base: string; onView: (p: string) => void; onSend: (paths: string[]) => void }) {
  const rel = (p: string) => (p.startsWith(base) ? p.slice(base.length) : p);
  const plats = Array.from(new Set([...(data.want || []), ...data.posts.map((p) => p.platform)]))
    .sort((a, b) => rank(a) - rank(b));
  const live = plats.filter((pl) => data.posts.some((p) => p.platform === pl && p.live) || (data.platforms[pl]?.live || 0) > 0);
  const want = data.want || [];
  const done = want.filter((w) => live.includes(w)).length;
  const article = data.posts.find((p) => p.platform === "substack") || data.posts.find((p) => p.platform === "medium");
  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-line bg-white px-5 py-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <p className="text-[15px] font-semibold">{done === want.length ? "Live on all the platforms this project needs" : `Live on ${done} of ${want.length} platforms`}</p>
          <p className="text-xs text-ink-muted">Platforms a project needs are set in Settings, Publishing.</p>
        </div>
        <div className="mt-3 flex gap-1" aria-hidden>
          {want.map((w) => <span key={w} className={`h-1.5 flex-1 rounded-full ${live.includes(w) ? "bg-signal-live" : data.posts.some((p) => p.platform === w) ? "bg-signal-wait" : "bg-line"}`} />)}
        </div>
      </div>
      <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-white">
        {plats.map((pl) => {
          const posts = data.posts.filter((p) => p.platform === pl);
          const isLive = live.includes(pl);
          const urls = Array.from(new Set([...posts.map((p) => p.url).filter(Boolean) as string[], ...(data.platforms[pl]?.urls || [])])).filter((u) => u.startsWith("http"));
          const queued = entries.filter((e) => e.topic === slug && e.platform === pl && ["planned", "queued", "scheduled", "failed"].includes(e.status));
          const waiting = queued.filter((e) => e.status === "planned").length;
          const failed = queued.filter((e) => e.status === "failed").length;
          const next = queued.filter((e) => e.status !== "planned" && e.status !== "failed").sort((a, b) => a.scheduled_for.localeCompare(b.scheduled_for))[0];
          const unsent = posts.filter((p) => !p.live);
          const dirs = Array.from(new Set(posts.map((p) => rel(p.path).split("/posts/")[0])));
          const imgs = data.images.filter((i) => dirs.some((d) => i.path.startsWith(d + "/")));
          const optional = !want.includes(pl);
          const state = isLive ? "live" : posts.length ? "written" : "missing";
          return (
            <li key={pl} className="grid gap-4 px-5 py-4 md:grid-cols-[13rem_1fr_auto]">
              <div className="flex items-start gap-3">
                <PlatformLogo platform={pl} size={28} />
                <div>
                  <p className="text-[14.5px] font-semibold leading-tight">{platformName(pl)}</p>
                  <p className={`mt-1 inline-flex items-center gap-1 text-xs font-medium ${state === "live" ? "text-signal-live" : state === "written" ? "text-signal-wait-ink" : "text-ink-muted"}`}>
                    <Icon name={state === "live" ? "check" : state === "written" ? "write" : "dot"} size={13} />
                    {state === "live" ? "Live" : state === "written" ? "Written, not live" : optional ? "Not planned" : "Not started"}
                  </p>
                </div>
              </div>
              <div className="min-w-0 space-y-1.5 text-sm">
                {posts.map((p) => (
                  <div key={p.path} className="min-w-0">
                    <button onClick={() => onView(rel(p.path))} className="block max-w-full truncate text-left font-medium hover:text-sea-dark">{p.title}</button>
                    <p className="truncate text-xs text-ink-muted">{p.file}, {p.words.toLocaleString()} words{p.date ? `, ${fmtDate(p.date)}` : ""}{p.pdfs.length ? ", PDF kept" : ""}</p>
                  </div>
                ))}
                {urls.map((u) => (
                  <a key={u} href={u} target="_blank" rel="noreferrer" className="flex min-w-0 items-center gap-1 text-xs text-sea-dark hover:underline">
                    <Icon name="link" size={12} /><span className="truncate">{u.replace(/^https?:\/\/(www\.)?/, "")}</span>
                  </a>
                ))}
                {imgs.length > 0 && (
                  <div className="flex gap-1.5 pt-1">
                    {imgs.slice(0, 5).map((i) => (
                      // eslint-disable-next-line @next/next/no-img-element
                      <a key={i.path} href={projectFileUrl(slug, i.path, true)} target="_blank" rel="noreferrer"><img src={projectFileUrl(slug, i.path, true)} alt={i.path.split("/").pop()} loading="lazy" className="h-12 w-16 rounded-md border border-line object-cover" /></a>
                    ))}
                    {imgs.length > 5 && <span className="self-center text-xs text-ink-muted">+{imgs.length - 5}</span>}
                  </div>
                )}
                {!posts.length && !urls.length && <p className="text-xs text-ink-muted">Nothing written for {platformName(pl)} yet.</p>}
                {(waiting > 0 || failed > 0 || next) && (
                  <p className="text-xs">
                    {waiting > 0 && <Link href="/studio/approvals" className="mr-3 font-medium text-signal-wait-ink hover:underline">{waiting} waiting for your approval</Link>}
                    {failed > 0 && <Link href="/studio/approvals" className="mr-3 font-medium text-signal-fail hover:underline">{failed} failed to go out</Link>}
                    {next && <span className="text-ink-soft">Approved, goes out {fmtDate(next.scheduled_for, true)}</span>}
                  </p>
                )}
              </div>
              <div className="flex flex-wrap items-start gap-2 md:flex-col md:items-end">
                {state === "missing" && (DERIVED.includes(pl)
                  ? <Link href={`/studio/write?topic=${slug}&platforms=${pl}${article ? `&source=${encodeURIComponent(article.path)}` : ""}`} className="rounded-md bg-sea px-3 py-1.5 text-sm font-medium text-white hover:bg-sea-dark">Write it with AI</Link>
                  : <Link href={filesLink(data.dir || slug)} className="rounded-md bg-sea px-3 py-1.5 text-sm font-medium text-white hover:bg-sea-dark">{LONG_FORM.includes(pl) ? "Write the article" : "Start it"}</Link>)}
                {state === "written" && unsent.length > 0 && !waiting && !next &&
                  <button onClick={() => onSend(unsent.map((p) => p.path))} className="rounded-md bg-sea px-3 py-1.5 text-sm font-medium text-white hover:bg-sea-dark">Send for approval</button>}
                {posts[0] && <Link href={filesLink(posts[0].path)} className="rounded-md border border-line px-3 py-1.5 text-sm font-medium hover:border-ink-muted">Edit</Link>}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export default function ProjectPage() {
  const slug = useSearchParams().get("slug") || "";
  const { data, error, reload } = useApi<ProjectDetail>(`/api/library/${slug}`, [slug]);
  const record = useApi<Record_>(`/api/topics/${slug}`, [slug]);
  const [tab, setTab] = useState<Tab>("Overview");
  const schedule = useApi<Entry[]>("/api/schedule");
  const [view, setView] = useState<string | null>(null);
  const [pick, setPick] = useState<string[]>([]);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: React.ReactNode } | null>(null);

  const byPlatform = useMemo(() => {
    const g: Record<string, LibPost[]> = {};
    (data?.posts || []).forEach((p) => { (g[p.platform] ||= []).push(p); });
    return Object.entries(g).sort(([a], [b]) => rank(a) - rank(b));
  }, [data]);
  const research = useMemo(() => {
    const g: Record<string, ProjectDetail["research"]> = {};
    (data?.research || []).forEach((r) => { (g[r.kind] ||= []).push(r); });
    return Object.entries(g);
  }, [data]);
  const articles = (data?.posts || []).filter((p) => p.platform === "substack" || p.platform === "medium");

  const send = async (paths: string[] = pick) => {
    try {
      const r = await api<{ entries: string[] }>(`/api/topics/${slug}/queue`, { method: "POST", body: JSON.stringify({ paths }) });
      schedule.reload();
      setMsg({ kind: "ok", text: <>Sent {r.entries.length} posts for approval. <Link href="/studio/approvals" className="underline">Review them</Link></> });
      setPick([]);
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  };
  const base = data?.parent ? `${data.parent}/${slug}/` : `${slug}/`;
  const fileUrl = (p: string) => (p.startsWith(base) ? p.slice(base.length) : p);

  return (
    <>
      <p className="mb-2 text-sm"><Link href="/studio/projects" className="text-sea hover:underline">Projects</Link>
        {data?.parent && <> / <Link href={`/studio/project?slug=${encodeURIComponent(data.parent)}`} className="text-sea hover:underline">{data.parent.replace(/-/g, " ")}</Link></>}</p>
      <header className="mb-5 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-[28px] font-semibold leading-tight tracking-tight">{data?.title || slug}</h1>
          {data && (
            <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-ink-muted">
              <StagePill stage={data.stage} />
              {!!data.children?.length && <span>{data.children.length} projects inside, listed below the tabs;</span>}
              <span>{data.counts.live} of {data.counts.posts} posts live, {data.counts.research} research files, {data.counts.images} images{data.counts.videos ? `, ${data.counts.videos} videos` : ""}</span>
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {data?.dir && <Link href={filesLink(data.dir)} className="rounded-md border border-line bg-white px-3 py-1.5 text-sm font-medium hover:border-ink-muted">Open in the project explorer</Link>}
          <Link href={`/studio/write?topic=${slug}${articles[0] ? `&source=${encodeURIComponent(articles[0].path)}` : ""}`}
            className="rounded-md border border-line bg-white px-3 py-1.5 text-sm font-medium hover:border-ink-muted">Write the other posts</Link>
          <Link href={`/studio/compose?topic=${slug}`} className="rounded-md border border-line bg-white px-3 py-1.5 text-sm font-medium hover:border-ink-muted">Write one post</Link>
        </div>
      </header>
      {error && <Notice kind="error">{error}</Notice>}
      {data && data.issues.length > 0 && (
        <div className="mb-4 rounded-md border border-signal-wait/40 bg-signal-wait/5 px-4 py-2.5 text-sm">
          <p className="font-medium text-signal-wait-ink">Gaps in the record</p>
          <ul className="mt-1 list-disc pl-5 text-ink-soft">{data.issues.map((i) => {
            const m = /^([a-z_]+): (.*)$/.exec(i);
            return <li key={i}>{m ? <><span className="font-medium text-ink">{platformName(m[1])}</span>, {m[2]}</> : i}</li>;
          })}</ul>
        </div>
      )}

      <div role="tablist" aria-label="Project" className="mb-4 flex gap-1 border-b border-line cf-noscroll overflow-x-auto sm:overflow-visible">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => { setTab(t); setView(null); }}
            className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-sm ${tab === t ? "border-sea font-medium" : "border-transparent text-ink-soft hover:text-ink"}`}>
            {t}{t === "Research" && data ? ` ${data.counts.research}` : t === "Images and videos" && data ? ` ${data.counts.images + data.counts.videos}` : ""}
          </button>
        ))}
      </div>

      <div className={view ? "grid gap-5 xl:grid-cols-[1fr_1fr]" : ""}>
        <div className="min-w-0">
          {tab === "Overview" && data && (
            <>
              <Overview data={data} slug={slug} entries={schedule.data || []} base={base} onView={(p) => setView(p)} onSend={(ps) => send(ps)} />
              {msg && <div className="mt-3"><Notice kind={msg.kind}>{msg.text}</Notice></div>}
            </>
          )}
          {tab === "Posts" && (
            <>
              {!data?.posts.length && <p className="rounded-lg border border-dashed border-line p-6 text-sm text-ink-muted">No posts yet. Write the main article (for example with Claude Code from the research brief), then the other posts from it.</p>}
              <div className="space-y-4">
                {byPlatform.map(([plat, posts]) => (
                  <section key={plat} className="rounded-lg border border-line bg-white">
                    <h2 className="border-b border-line px-4 py-2 text-sm font-semibold">{platformName(plat)} <span className="font-normal text-ink-muted">{posts.filter((p) => p.live).length} of {posts.length} live</span></h2>
                    <ul className="divide-y divide-line">
                      {posts.map((p) => (
                        <PostRow key={p.path} p={p} slug={slug} picked={pick.includes(p.path)} viewing={view === fileUrl(p.path)}
                          onPick={(v) => setPick((x) => (v ? [...x, p.path] : x.filter((y) => y !== p.path)))} onView={() => setView(fileUrl(p.path))} />
                      ))}
                    </ul>
                  </section>
                ))}
              </div>
              {pick.length > 0 && (
                <div className="sticky bottom-4 mt-4 flex items-center justify-end gap-3 rounded-lg border border-line bg-white/95 p-3 shadow-sm">
                  <span className="mr-auto text-sm text-ink-muted">{pick.length} chosen. An X file with numbered parts becomes one post per part.</span>
                  <Button onClick={() => send()}>Send {pick.length} for approval</Button>
                </div>
              )}
              {msg && <div className="mt-3"><Notice kind={msg.kind}>{msg.text}</Notice></div>}
            </>
          )}

          {tab === "Research" && (
            <div className="space-y-4">
              {!research.length && <p className="rounded-lg border border-dashed border-line p-6 text-sm text-ink-muted">No research files yet. Sources, notes and briefs go in this project&apos;s references folder.</p>}
              {research.map(([kind, files]) => (
                <section key={kind} className="rounded-lg border border-line bg-white">
                  <h2 className="border-b border-line px-4 py-2 text-sm font-semibold">{kind.replace(/-/g, " ")} <span className="font-normal text-ink-muted">{files.length}</span></h2>
                  <ul className="divide-y divide-line">
                    {files.map((f) => (
                      <li key={f.path} className="flex items-center justify-between gap-3 px-4 py-2 text-sm">
                        {f.text
                          ? <button onClick={() => setView(f.path)} className="min-w-0 truncate text-left hover:text-sea">{f.path.split("/").pop()}</button>
                          : <a href={projectFileUrl(slug, f.path, true)} target="_blank" rel="noreferrer" className="min-w-0 truncate hover:text-sea">{f.path.split("/").pop()}</a>}
                        <span className="flex shrink-0 items-center gap-3 text-xs tabular-nums text-ink-muted">
                          {f.text && <Link href={filesLink(base + f.path)} className="hover:text-sea hover:underline">Edit</Link>}
                          {(f.size / 1024).toFixed(0)} KB
                        </span>
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          )}

          {tab === "Images and videos" && (
            <>
              {!data?.images.length && !data?.videos.length && <p className="rounded-lg border border-dashed border-line p-6 text-sm text-ink-muted">No images or videos in this project yet.</p>}
              <div className="grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-3">
                {data?.images.map((i) => (
                  <a key={i.path} href={projectFileUrl(slug, i.path, true)} target="_blank" rel="noreferrer" className="group overflow-hidden rounded-lg border border-line bg-white">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={projectFileUrl(slug, i.path, true)} alt={i.path.split("/").pop()} loading="lazy" className="aspect-[4/3] w-full object-cover" />
                    <span className="block truncate px-2 py-1.5 text-xs text-ink-muted group-hover:text-ink">{i.where}/{i.path.split("/").pop()}</span>
                  </a>
                ))}
              </div>
              {(data?.videos.length || 0) > 0 && (
                <div className="mt-5 grid gap-4 lg:grid-cols-2">
                  {data?.videos.map((v) => (
                    <figure key={v.path} className="rounded-lg border border-line bg-white p-2">
                      <video src={projectFileUrl(slug, v.path, true)} controls preload="metadata" className="w-full rounded" />
                      <figcaption className="truncate px-1 pt-1.5 text-xs text-ink-muted">{v.path}</figcaption>
                    </figure>
                  ))}
                </div>
              )}
            </>
          )}

          {tab === "Outline" && (
            data?.outline ? <Viewer slug={slug} path={data.outline} base={base} onClose={() => setTab("Posts")} />
              : <p className="rounded-lg border border-dashed border-line p-6 text-sm text-ink-muted">No outline file in this project.{data?.notes ? ` Notes: ${data.notes}` : ""}</p>
          )}

          {tab === "Record" && (
            <>
              <p className="mb-3 text-sm text-ink-muted">What the ledger holds for this project, kept in line with the folder by the checks. <button onClick={reload} className="text-sea hover:underline">Refresh</button></p>
              <ul className="divide-y divide-line rounded-lg border border-line bg-white">
                {(record.data?.items || []).map((i) => (
                  <li key={i.id} className="grid grid-cols-[9rem_1fr_auto] items-center gap-4 px-4 py-3">
                    <span className="text-sm font-medium">{platformName(i.platform)}</span>
                    <span className="min-w-0">
                      <span className="block truncate text-sm">{i.title}</span>
                      <span className="block truncate text-xs text-ink-muted">{i.source_path || "No file in the folder"}{i.published_at ? `, live since ${fmtDate(i.published_at)}` : ""}</span>
                    </span>
                    <span className="flex items-center gap-3">
                      <StatusPill status={i.url ? "published" : i.status} />
                      {i.url && <a href={i.url} target="_blank" rel="noreferrer" className="text-sm text-sea hover:underline">Open</a>}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
        {view && tab !== "Outline" && <Viewer slug={slug} path={view} base={base} onClose={() => setView(null)} />}
      </div>
      {!!data?.children?.length && (
        <section className="mt-8">
          <h2 className="mb-2 text-sm font-semibold">Projects in this folder</h2>
          <ul className="grid gap-1 sm:grid-cols-2 lg:grid-cols-3">
            {data.children.map((k) => <li key={k}><Link href={`/studio/project?slug=${encodeURIComponent(k)}`} className="text-sm text-sea hover:underline">{k.replace(/-/g, " ")}</Link></li>)}
          </ul>
        </section>
      )}
    </>
  );
}
