"use client";

import { useEffect, useMemo, useState } from "react";
import { api } from "@/studio/api";
import { WeeklyLine } from "@/studio/charts";
import { Icon } from "@/studio/icons";
import { PlatformTag } from "@/studio/PlatformLogo";
import { ago } from "@/studio/TopBar";
import { Button, fmtDate, Notice, PageHeader, platformName, useApi } from "@/studio/ui";

type Band = { median: number | null; low: number | null; high: number | null; n: number };
type Metric = { key: string; label: string; unit: string };
type Style = { at: string; posts: number; metrics: Metric[]; overall: Record<string, Band>;
  by_platform: Record<string, Record<string, Band> & { posts: number; words: number }>;
  connectors: { word: string; count: number }[]; watch_words: { word: string; count: number }[];
  phrases: { phrase: string; posts: number }[];
  trend: ({ quarter: string; posts: number } & Record<string, number>)[] };
type State = { running: boolean; started: string | null; ended: string | null; done: number; total: number; current: string | null;
  error: string | null; result: { posts: number; kept: Record<string, number>; dropped: Record<string, number> } | null };
type Profile = { style: Style | null; tone: { tone: string; posts: number }[]; analysed: number;
  counts: { type: string; status: string; n: number }[];
  themes: { id: string; label: string; posts: number; status: string }[];
  entities: { id: string; label: string; posts: number; status: string; kind?: string }[];
  stories: { id: string; label: string; summary?: string; visibility: string }[]; state: State };
type Seen = { post: string; platform?: string; url?: string; path?: string; date?: string; quote: string | null };
type Node = { id: string; type: string; label: string; attrs: Record<string, unknown> | null; status: string; visibility: string;
  decided_at: string | null; seen_in: Seen[]; sources: string[] };
type Hit = { id: string; type: string; label: string; status: string; visibility: string;
  posts: { title: string; platform?: string; url?: string; quote: string | null }[] };
type CheckRow = { key: string; label: string; unit: string; draft: number | null; median: number | null; low: number | null; high: number | null; state: string };
type CheckOut = { platform: string | null; words: number; rows: CheckRow[]; watch_words: Record<string, number>; outside: number };

const TABS = ["Style", "Publishing", "Review", "Graph", "Check a draft"] as const;
const KINDS: { type: string; label: string; help: string }[] = [
  { type: "story", label: "Stories", help: "Things that happened to you, as told in a post. Private until you make one public; only confirmed public stories are offered when drafting." },
  { type: "theme", label: "Themes", help: "What a post is about, in a few words." },
  { type: "entity", label: "People and organisations", help: "People, organisations, tools, places and works a post depends on." },
  { type: "claim", label: "Claims", help: "What a post asserts, and the source it cites for it." },
];
const ONE: Record<string, string> = { story: "story", theme: "theme", entity: "person or organisation", claim: "claim" };
const MANY: Record<string, string> = { story: "stories", theme: "themes", entity: "people and organisations", claim: "claims" };
const short = (t: string, n = 90) => (t.length <= n ? t : `${t.slice(0, t.lastIndexOf(" ", n))} ...`);
const fmt = (v: number | null | undefined, unit: string) =>
  v == null ? "" : unit === "share" ? `${Math.round(v * 100)}%` : v.toLocaleString(undefined, { maximumFractionDigits: unit === "0 to 1" ? 2 : 1 });

export default function ProfilePage() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Style");
  const { data, error, reload } = useApi<Profile>("/api/profile");
  const [state, setState] = useState<State | null>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => { if (data) setState(data.state); }, [data]);
  useEffect(() => {
    if (!state?.running) return;
    const t = setInterval(async () => {
      try {
        const s = await api<State>("/api/profile/status");
        setState(s);
        if (!s.running) reload();
      } catch { /* the next tick tries again */ }
    }, 4000);
    return () => clearInterval(t);
  }, [state?.running, reload]);

  const run = async (what: "style" | "analyse") => {
    setBusy(what); setErr(null);
    try {
      if (what === "style") { await api("/api/profile/style", { method: "POST" }); reload(); }
      else { await api("/api/profile/analyse", { method: "POST" }); setState(await api<State>("/api/profile/status")); }
    } catch (e) { setErr((e as Error).message); } finally { setBusy(""); }
  };

  const proposed = (t: string) => data?.counts.filter((c) => c.type === t && c.status === "proposed").reduce((a, c) => a + c.n, 0) || 0;

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Profile" lead="How you write, measured from your published posts, and the stories, themes, people and claims in them. The model proposes; nothing is used for drafting until you confirm it.">
        <Button variant="quiet" onClick={() => run("style")} disabled={!!busy}>{busy === "style" ? "Measuring" : "Measure again"}</Button>
        <Button onClick={() => run("analyse")} disabled={!!busy || !!state?.running}>{state?.running ? "Reading posts" : "Read posts"}</Button>
      </PageHeader>
      {error && <Notice kind="error">{error}</Notice>}
      {err && <Notice kind="error">{err}</Notice>}
      {state?.running && (
        <div className="mb-4"><Notice>
          Reading post {Math.min(state.done + 1, state.total || 1)} of {state.total || "?"} with the local model{state.current ? `: ${short(state.current)}` : ""}. You can leave this page; it keeps going.
        </Notice></div>
      )}
      {!state?.running && state?.result && (
        <div className="mb-4"><Notice kind="ok">
          Read {state.result.posts} posts {ago(state.ended)}. Proposed {Object.entries(state.result.kept).map(([k, v]) => `${v} ${(v === 1 ? ONE : MANY)[k] || k}`).join(", ") || "nothing new"}
          {Object.values(state.result.dropped).some(Boolean) ? `; dropped ${Object.values(state.result.dropped).reduce((a, b) => a + b, 0)} whose quote was not in the post` : ""}.
        </Notice></div>
      )}

      <div role="tablist" aria-label="Writer profile" className="mb-5 flex gap-1 border-b border-line cf-noscroll overflow-x-auto sm:overflow-visible">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3.5 py-2 text-[14px] ${tab === t ? "border-sea font-semibold text-ink" : "border-transparent text-ink-soft hover:text-ink"}`}>
            {t}{t === "Review" && data ? ` ${["story", "theme", "entity", "claim"].reduce((a, k) => a + proposed(k), 0) || ""}` : ""}
          </button>
        ))}
      </div>

      {tab === "Style" && (data?.style ? <StyleView s={data.style} tone={data.tone} analysed={data.analysed} /> :
        <Notice>No measurements yet. Press Measure again; it reads every published post file and takes about twenty seconds.</Notice>)}
      {tab === "Publishing" && <Publishing />}
      {tab === "Review" && <Review proposed={proposed} onChange={reload} />}
      {tab === "Graph" && data && <Graph p={data} />}
      {tab === "Check a draft" && <CheckDraft platforms={Object.keys(data?.style?.by_platform || {})} />}
    </div>
  );
}

function StyleView({ s, tone, analysed }: { s: Style; tone: Profile["tone"]; analysed: number }) {
  const plats = Object.keys(s.by_platform);
  const [plat, setPlat] = useState<string>("all");
  const base = plat === "all" ? s.overall : s.by_platform[plat];
  const [line, setLine] = useState("sentence_mean");
  const lineLabel: Record<string, string> = { sentence_mean: "Words per sentence", first_person: "I, me, my per 1,000 words",
    colons: "Colons per 1,000 words", questions: "Questions per 1,000 words", paragraph_mean: "Words per paragraph" };
  return (
    <div className="space-y-8">
      <section>
        <div className="mb-3 flex flex-wrap items-baseline gap-3">
          <h2 className="text-lg font-semibold">Your numbers</h2>
          <p className="text-sm text-ink-soft">{s.posts} posts, measured {ago(s.at)}. The band is the middle half of your posts; a draft inside it reads like you.</p>
          <label className="ml-auto text-sm">Platform{" "}
            <select value={plat} onChange={(e) => setPlat(e.target.value)} className="ml-1 rounded-md border border-line bg-white px-2 py-1">
              <option value="all">All platforms ({s.posts})</option>
              {plats.map((p) => <option key={p} value={p}>{platformName(p)} ({s.by_platform[p].posts})</option>)}
            </select>
          </label>
        </div>
        <div className="overflow-x-auto rounded-lg border border-line bg-white">
          <table className="w-full text-sm">
            <thead className="bg-paper text-left text-ink-soft"><tr>
              <th className="px-3 py-2 font-medium">Measure</th><th className="px-3 py-2 font-medium">Typical</th>
              <th className="px-3 py-2 font-medium">Your band</th><th className="px-3 py-2 font-medium">Unit</th>
              {plat === "all" && plats.map((p) => <th key={p} className="px-3 py-2 text-right font-medium">{platformName(p)}</th>)}
            </tr></thead>
            <tbody>
              {s.metrics.map((m) => (
                <tr key={m.key} className="border-t border-line">
                  <td className="px-3 py-2">{m.label}</td>
                  <td className="px-3 py-2 font-semibold tabular-nums">{fmt(base[m.key]?.median, m.unit)}</td>
                  <td className="px-3 py-2 tabular-nums text-ink-soft">{fmt(base[m.key]?.low, m.unit)} to {fmt(base[m.key]?.high, m.unit)}</td>
                  <td className="px-3 py-2 text-ink-muted">{m.unit === "share" ? "of sentences" : m.unit}</td>
                  {plat === "all" && plats.map((p) => <td key={p} className="px-3 py-2 text-right tabular-nums">{fmt(s.by_platform[p][m.key]?.median, m.unit)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {s.trend.length > 1 && (
        <section>
          <div className="mb-2 flex flex-wrap items-baseline gap-3">
            <h2 className="text-lg font-semibold">Over time</h2>
            <p className="text-sm text-ink-soft">Long-form posts (Substack, Medium, LinkedIn newsletter), the typical post each quarter.</p>
            <select value={line} onChange={(e) => setLine(e.target.value)} className="ml-auto rounded-md border border-line bg-white px-2 py-1 text-sm" aria-label="Measure over time">
              {Object.entries(lineLabel).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          <div className="rounded-lg border border-line bg-white p-3">
            <WeeklyLine weeks={s.trend.map((t) => ({ week: t.quarter, value: Number(t[line]) || 0 }))} label={lineLabel[line]} xLabel={(q) => q} />
          </div>
        </section>
      )}

      <section className="grid gap-6 md:grid-cols-3">
        <div>
          <h2 className="mb-2 font-semibold">Connecting words you use</h2>
          <ul className="space-y-1 text-sm">{s.connectors.slice(0, 12).map((c) => (
            <li key={c.word} className="flex justify-between border-b border-line/60 py-1"><span>{c.word}</span><span className="tabular-nums text-ink-soft">{c.count}</span></li>))}</ul>
        </div>
        <div>
          <h2 className="mb-2 font-semibold">Phrases you return to</h2>
          <p className="mb-2 text-xs text-ink-muted">Used in three posts or more; text repeated across many posts (profile sidebars, sign-offs) is left out.</p>
          <ul className="space-y-1 text-sm">{s.phrases.slice(0, 15).map((c) => (
            <li key={c.phrase} className="flex justify-between border-b border-line/60 py-1"><span>{c.phrase}</span><span className="tabular-nums text-ink-soft">{c.posts} posts</span></li>))}</ul>
        </div>
        <div>
          <h2 className="mb-2 font-semibold">Words that read as machine-made</h2>
          <p className="mb-2 text-xs text-ink-muted">How often they appear in your published posts, all years. The list is in Settings under profile.watch_words.</p>
          <ul className="space-y-1 text-sm">{s.watch_words.slice(0, 12).map((c) => (
            <li key={c.word} className="flex justify-between border-b border-line/60 py-1"><span>{c.word}</span><span className="tabular-nums text-ink-soft">{c.count}</span></li>))}</ul>
        </div>
      </section>

      {tone.length > 0 && (
        <section>
          <h2 className="mb-2 font-semibold">Tone, as the model reads it</h2>
          <p className="mb-2 text-sm text-ink-soft">Across {analysed} posts read so far, up to three tones each.</p>
          <div className="flex flex-wrap gap-2">{tone.map((t) => (
            <span key={t.tone} className="rounded-full border border-line bg-white px-3 py-1 text-sm">{t.tone} <span className="tabular-nums text-ink-muted">{t.posts}</span></span>))}</div>
        </section>
      )}
    </div>
  );
}

type Group = { themes: { id: string; label: string; status: string; posts: number }[] };

/** Themes close in meaning, found by the local embedding model. You pick the name to keep; the others' posts move to it. */
function SimilarThemes({ onChange }: { onChange: () => void }) {
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [keep, setKeep] = useState<Record<number, string>>({});
  const [skip, setSkip] = useState<Record<string, boolean>>({});

  const find = async () => {
    setBusy(true); setErr(null);
    try { const r = await api<{ groups: Group[] }>("/api/profile/themes/similar"); setGroups(r.groups); setKeep({}); setSkip({}); onChange(); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  const act = async (i: number, g: Group, how: "merge" | "apart") => {
    const k = keep[i] || g.themes[0].id;
    const rest = g.themes.filter((t) => t.id !== k).map((t) => t.id);
    const merge = how === "merge" ? rest.filter((id) => !skip[id]) : [];
    const apart = how === "apart" ? rest : rest.filter((id) => skip[id]);
    setErr(null);
    try {
      await api("/api/profile/themes/merge", { method: "POST", body: JSON.stringify({ keep: k, merge, apart }) });
      setGroups((gs) => (gs || []).filter((_, j) => j !== i));
      onChange();
    } catch (e) { setErr((e as Error).message); }
  };

  return (
    <section className="rounded-lg border border-line bg-paper p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-ink-soft">The model names the same idea in different words across posts. Group them so each idea is counted once.</p>
        <Button variant="quiet" onClick={find} disabled={busy}>{busy ? "Comparing themes ..." : groups ? "Compare again" : "Find similar themes"}</Button>
      </div>
      {err && <div className="mt-3"><Notice kind="error">{err}</Notice></div>}
      {groups?.length === 0 && <p className="mt-3 text-sm text-ink-soft">No themes close enough to suggest.</p>}
      {groups && groups.length > 0 && (
        <ul className="mt-3 space-y-3">
          {groups.map((g, i) => {
            const k = keep[i] || g.themes[0].id;
            return (
              <li key={g.themes.map((t) => t.id).join()} className="rounded-md border border-line bg-white p-3">
                <fieldset>
                  <legend className="text-xs text-ink-soft">Keep this name; untick a theme to leave it apart</legend>
                  <div className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
                    {g.themes.map((t) => (
                      <span key={t.id} className="flex items-center gap-2 text-sm">
                        <input type="radio" name={`keep-${i}`} className="accent-sea" checked={k === t.id} onChange={() => setKeep({ ...keep, [i]: t.id })} aria-label={`Keep ${t.label}`} />
                        {k !== t.id && <input type="checkbox" className="accent-sea" checked={!skip[t.id]} onChange={(e) => setSkip({ ...skip, [t.id]: !e.target.checked })} aria-label={`Merge ${t.label}`} />}
                        <span className={k === t.id ? "font-semibold" : ""}>{t.label}</span>
                        <span className="tabular-nums text-xs text-ink-soft">{t.posts} {t.posts === 1 ? "post" : "posts"}{t.status === "confirmed" ? ", confirmed" : ""}</span>
                      </span>
                    ))}
                  </div>
                </fieldset>
                <div className="mt-3 flex gap-2">
                  <Button onClick={() => act(i, g, "merge")}>Merge</Button>
                  <Button variant="quiet" onClick={() => act(i, g, "apart")}>Different ideas</Button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function Review({ proposed, onChange }: { proposed: (t: string) => number; onChange: () => void }) {
  const [kind, setKind] = useState("story");
  const [status, setStatus] = useState("proposed");
  const { data, error, reload, loading } = useApi<Node[]>(`/api/profile/review?type=${kind}&status=${status}&limit=200`, [kind, status]);
  const [err, setErr] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [label, setLabel] = useState("");

  const decide = async (n: Node, body: Record<string, string>) => {
    setErr(null);
    try { await api(`/api/profile/nodes/${n.id}`, { method: "POST", body: JSON.stringify(body) }); setEditing(null); reload(); onChange(); }
    catch (e) { setErr((e as Error).message); }
  };
  const help = KINDS.find((k) => k.type === kind)?.help;

  return (
    <div className="grid gap-6 md:grid-cols-[13rem_1fr]">
      <nav aria-label="What to review" className="space-y-1">
        {KINDS.map((k) => (
          <button key={k.type} onClick={() => setKind(k.type)} aria-current={kind === k.type}
            className={`flex w-full items-center justify-between rounded-md px-3 py-2 text-left text-sm ${kind === k.type ? "bg-sea-tint font-semibold" : "hover:bg-paper"}`}>
            {k.label}{proposed(k.type) > 0 && <span className="tabular-nums text-xs text-ink-soft">{proposed(k.type)} to review</span>}
          </button>
        ))}
        <label className="block px-3 pt-4 text-sm text-ink-soft">Showing
          <select value={status} onChange={(e) => setStatus(e.target.value)} className="mt-1 block w-full rounded-md border border-line bg-white px-2 py-1 text-ink">
            <option value="proposed">To review</option><option value="confirmed">Confirmed</option>
            <option value="rejected">Rejected</option><option value="retired">Retired</option><option value="all">All</option>
          </select>
        </label>
      </nav>
      <div className="min-w-0 space-y-3">
        {help && <p className="text-sm text-ink-soft">{help}</p>}
        {kind === "theme" && <SimilarThemes onChange={() => { reload(); onChange(); }} />}
        {error && <Notice kind="error">{error}</Notice>}
        {err && <Notice kind="error">{err}</Notice>}
        {!loading && data?.length === 0 && <Notice>{status === "proposed" ? "Nothing waiting. Press Read posts to have the local model go through your posts." : "None here."}</Notice>}
        {data?.map((n) => (
          <article key={n.id} className="rounded-lg border border-line bg-white p-4">
            <div className="flex flex-wrap items-start gap-2">
              {editing === n.id ? (
                <form className="flex flex-1 gap-2" onSubmit={(e) => { e.preventDefault(); decide(n, { label }); }}>
                  <input value={label} onChange={(e) => setLabel(e.target.value)} className="flex-1 rounded-md border border-line px-2 py-1 text-sm" aria-label="Name" autoFocus />
                  <Button type="submit">Save</Button><Button type="button" variant="quiet" onClick={() => setEditing(null)}>Cancel</Button>
                </form>
              ) : (
                <h3 className="flex-1 font-semibold">{n.label}
                  {typeof n.attrs?.kind === "string" && <span className="ml-2 text-xs font-normal text-ink-muted">{n.attrs.kind}</span>}
                </h3>
              )}
              {n.type === "story" && <span className={`rounded-full px-2 py-0.5 text-xs ${n.visibility === "public" ? "bg-sea-tint text-sea-dark" : "bg-paper text-ink-soft"}`}>{n.visibility === "public" ? "Public" : "Private"}</span>}
              {n.status !== "proposed" && <span className="rounded-full bg-paper px-2 py-0.5 text-xs text-ink-soft">{n.status[0].toUpperCase() + n.status.slice(1)} {n.decided_at ? fmtDate(n.decided_at) : ""}</span>}
            </div>
            {typeof n.attrs?.summary === "string" && <p className="mt-1 text-sm text-ink-soft">{n.attrs.summary}</p>}
            {n.sources.length > 0 && <p className="mt-1 text-sm">Source cited: {n.sources.join("; ")}</p>}
            <ul className="mt-2 space-y-2">
              {n.seen_in.slice(0, 4).map((s, i) => (
                <li key={i} className="text-sm">
                  {s.quote && <blockquote className="border-l-2 border-sea/40 pl-3 italic text-ink">“{s.quote}”</blockquote>}
                  <p className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-ink-muted">
                    {s.platform && <PlatformTag platform={s.platform} />}
                    {s.url ? <a href={s.url} target="_blank" rel="noreferrer" className="underline hover:text-ink">{s.post}</a> : <span>{s.post}</span>}
                    {s.date && <span>{fmtDate(s.date)}</span>}
                  </p>
                </li>
              ))}
              {n.seen_in.length > 4 && <li className="text-xs text-ink-muted">and {n.seen_in.length - 4} more posts</li>}
            </ul>
            <div className="mt-3 flex flex-wrap gap-2">
              {n.status !== "confirmed" && <Button onClick={() => decide(n, { status: "confirmed" })}>Confirm</Button>}
              {n.status !== "rejected" && <Button variant="quiet" onClick={() => decide(n, { status: "rejected" })}>Reject</Button>}
              {n.status === "confirmed" && <Button variant="quiet" onClick={() => decide(n, { status: "retired" })}>Retire</Button>}
              {n.type === "story" && <Button variant="quiet" onClick={() => decide(n, { visibility: n.visibility === "public" ? "private" : "public" })}>
                {n.visibility === "public" ? "Make private" : "Make public"}</Button>}
              <Button variant="quiet" onClick={() => { setEditing(n.id); setLabel(n.label); }}>Rename</Button>
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}

function Graph({ p }: { p: Profile }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const search = async (term: string) => {
    setQ(term); setErr(null);
    if (term.trim().length < 2) { setHits(null); return; }
    try { setHits(await api<Hit[]>(`/api/profile/lookup?q=${encodeURIComponent(term.trim())}`)); } catch (e) { setErr((e as Error).message); }
  };
  const total = useMemo(() => {
    const t: Record<string, number> = {};
    p.counts.filter((c) => c.status !== "rejected").forEach((c) => { t[c.type] = (t[c.type] || 0) + c.n; });
    return t;
  }, [p.counts]);
  const name: Record<string, string> = { topic: "projects", post: "posts", story: "stories", theme: "themes", entity: "people and organisations", claim: "claims", source: "sources" };
  return (
    <div className="space-y-6">
      <p className="text-sm text-ink-soft">{Object.entries(total).map(([k, v]) => `${v} ${name[k] || k}`).join(", ")}. Confirmed and proposed together; rejected ones are left out.</p>
      <form onSubmit={(e) => { e.preventDefault(); search(q); }} className="flex gap-2">
        <label className="sr-only" htmlFor="lookup">Look up</label>
        <input id="lookup" value={q} onChange={(e) => setQ(e.target.value)} placeholder="A person, theme, story or claim, for example blockchain"
          className="flex-1 rounded-md border border-line bg-white px-3 py-2 text-sm" />
        <Button type="submit"><span className="inline-flex items-center gap-1"><Icon name="search" size={15} />Look up</span></Button>
      </form>
      {err && <Notice kind="error">{err}</Notice>}
      {hits && hits.length === 0 && <Notice>Nothing matches “{q}”.</Notice>}
      {hits && hits.length > 0 && (
        <ul className="space-y-3">{hits.map((h) => (
          <li key={h.id} className="rounded-lg border border-line bg-white p-3">
            <p className="font-semibold">{h.label} <span className="ml-1 text-xs font-normal text-ink-muted">{name[h.type]?.replace(/s$/, "") || h.type}, {h.status}{h.type === "story" ? `, ${h.visibility}` : ""}</span></p>
            <ul className="mt-1 space-y-1">{h.posts.map((x, i) => (
              <li key={i} className="text-sm"><span className="inline-flex items-center gap-2">{x.platform && <PlatformTag platform={x.platform} />}
                {x.url ? <a className="underline" href={x.url} target="_blank" rel="noreferrer">{x.title}</a> : x.title}</span>
                {x.quote && <span className="block pl-1 text-xs italic text-ink-soft">“{x.quote}”</span>}</li>))}</ul>
          </li>))}</ul>
      )}
      <div className="grid gap-6 md:grid-cols-3">
        <Top title="Themes you write about most" rows={p.themes} onPick={search} />
        <Top title="People and organisations you mention most" rows={p.entities} onPick={search} />
        <div>
          <h2 className="mb-2 font-semibold">Confirmed stories</h2>
          {p.stories.length === 0 && <p className="text-sm text-ink-muted">None confirmed yet. Confirm them under Review.</p>}
          <ul className="space-y-2 text-sm">{p.stories.map((s) => (
            <li key={s.id}><button onClick={() => search(s.label)} className="text-left underline decoration-line hover:decoration-ink">{s.label}</button>
              <span className="ml-2 text-xs text-ink-muted">{s.visibility}</span></li>))}</ul>
        </div>
      </div>
    </div>
  );
}

function Top({ title, rows, onPick }: { title: string; rows: { id: string; label: string; posts: number; status: string }[]; onPick: (q: string) => void }) {
  return (
    <div>
      <h2 className="mb-2 font-semibold">{title}</h2>
      {rows.length === 0 && <p className="text-sm text-ink-muted">Nothing yet. Press Read posts.</p>}
      <ul className="space-y-1 text-sm">{rows.map((r) => (
        <li key={r.id} className="flex justify-between gap-2 border-b border-line/60 py-1">
          <button onClick={() => onPick(r.label)} className="text-left hover:underline">{r.label}{r.status === "proposed" && <span className="ml-1 text-xs text-ink-muted">(to review)</span>}</button>
          <span className="tabular-nums text-ink-soft">{r.posts}</span></li>))}</ul>
    </div>
  );
}

function CheckDraft({ platforms }: { platforms: string[] }) {
  const [text, setText] = useState("");
  const [plat, setPlat] = useState("");
  const [out, setOut] = useState<CheckOut | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const check = async () => {
    setErr(null);
    try { setOut(await api<CheckOut>("/api/profile/check", { method: "POST", body: JSON.stringify({ text, platform: plat || null }) })); }
    catch (e) { setErr((e as Error).message); }
  };
  const words = Object.entries(out?.watch_words || {});
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div>
        <label htmlFor="draft" className="mb-1 block text-sm font-medium">Paste a draft</label>
        <textarea id="draft" value={text} onChange={(e) => setText(e.target.value)} rows={18}
          className="w-full rounded-md border border-line bg-white p-3 text-sm leading-relaxed" placeholder="The draft is measured the same way as your posts and compared with your own band." />
        <div className="mt-2 flex items-center gap-2">
          <select value={plat} onChange={(e) => setPlat(e.target.value)} className="rounded-md border border-line bg-white px-2 py-1.5 text-sm" aria-label="Compare with">
            <option value="">Compare with all platforms</option>
            {platforms.map((p) => <option key={p} value={p}>Compare with {platformName(p)}</option>)}
          </select>
          <Button onClick={check} disabled={text.trim().split(/\s+/).length < 30}>Check</Button>
        </div>
      </div>
      <div>
        {err && <Notice kind="error">{err}</Notice>}
        {!out && <p className="text-sm text-ink-soft">Paste at least thirty words. Each measure is shown against the middle half of your own posts{plat ? ` on ${platformName(plat)}` : ""}.</p>}
        {out && (
          <>
            <p className="mb-2 text-sm">{out.words} words. {out.outside === 0 ? "Every measure is inside your band." : `${out.outside} of ${out.rows.length} measures are outside your band.`}</p>
            <table className="w-full rounded-lg border border-line bg-white text-sm">
              <thead className="bg-paper text-left text-ink-soft"><tr><th className="px-3 py-2 font-medium">Measure</th><th className="px-3 py-2 font-medium">Draft</th><th className="px-3 py-2 font-medium">Your band</th></tr></thead>
              <tbody>{out.rows.map((r) => (
                <tr key={r.key} className="border-t border-line">
                  <td className="px-3 py-1.5">{r.label}</td>
                  <td className={`px-3 py-1.5 tabular-nums ${r.state === "below" || r.state === "above" ? "font-semibold text-signal-fail" : ""}`}>
                    {fmt(r.draft, r.unit)}{r.state !== "inside" && <span className="ml-1 text-xs font-normal">({r.state})</span>}</td>
                  <td className="px-3 py-1.5 tabular-nums text-ink-soft">{r.low == null ? "" : `${fmt(r.low, r.unit)} to ${fmt(r.high, r.unit)}`}</td>
                </tr>))}</tbody>
            </table>
            {words.length > 0 && <p className="mt-3 text-sm">Words that read as machine-made: {words.map(([w, k]) => `${w} (${k})`).join(", ")}.</p>}
          </>
        )}
      </div>
    </div>
  );
}

type Writer = { posts: number; first: string | null; last: string | null; median_days_between: number | null;
  per_platform: Record<string, number>; per_month: Record<string, number>; topics: { topic: string; title: string; posts: number }[];
  best: { title: string; platform: string; url: string; published_at: string | null; engaged: number }[] };

function Publishing() {
  const { data, error } = useApi<Writer>("/api/insights/writer");
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!data) return null;
  if (!data.posts) return <Notice>No posts on record yet. Posts appear here once they are marked as posted.</Notice>;
  const months = Object.entries(data.per_month);
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <section className="rounded-xl border border-line bg-white px-5 py-4 text-sm">
        <h2 className="text-[16px] font-semibold">Where and how often</h2>
        <p className="mt-1 text-ink-soft">{data.posts} posts from {data.first ? fmtDate(data.first) : "?"} to {data.last ? fmtDate(data.last) : "?"}
          {data.median_days_between != null ? `, with a publishing day usually every ${data.median_days_between} days` : ""}.</p>
        <ul className="mt-3 space-y-1">{Object.entries(data.per_platform).map(([pl, n]) => (
          <li key={pl} className="flex justify-between"><span>{platformName(pl)}</span><span className="tabular-nums">{n}</span></li>))}</ul>
        {months.length > 1 && <div className="mt-4"><WeeklyLine weeks={months.map(([m, n]) => ({ week: `${m}-01`, value: n }))} label="Posts per month" xLabel={(w) => w.slice(0, 7)} /></div>}
      </section>
      <section className="rounded-xl border border-line bg-white px-5 py-4 text-sm">
        <h2 className="text-[16px] font-semibold">Topics with the most posts</h2>
        <ul className="mt-2 space-y-1">{data.topics.map((t) => (
          <li key={t.topic} className="flex justify-between gap-3"><span className="min-w-0 truncate">{t.title}</span><span className="tabular-nums">{t.posts}</span></li>))}
          {!data.topics.length && <li className="text-ink-muted">No post belongs to a project yet.</li>}</ul>
        <h2 className="mt-5 text-[16px] font-semibold">Posts readers answered most</h2>
        <ul className="mt-2 space-y-1.5">{data.best.map((b) => (
          <li key={b.url}><a href={b.url} target="_blank" rel="noreferrer" className="font-medium hover:text-sea-dark">{b.title}</a>
            <span className="block text-xs text-ink-muted">{platformName(b.platform)}{b.published_at ? `, ${fmtDate(b.published_at)}` : ""}, {b.engaged} reactions, comments and reposts</span></li>))}
          {!data.best.length && <li className="text-ink-muted">No numbers read yet.</li>}</ul>
      </section>
    </div>
  );
}
