"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { api, Capabilities, Derived, DerivedPost, Topic, TopicFile } from "@/studio/api";
import { Button, Notice, platformName, useApi } from "@/studio/ui";
import WriteTabs from "@/studio/WriteTabs";

type Target = { platform: string; label: string; count: number };
type State = { status: "waiting" | "writing" | "done" | "failed"; data?: Derived; posts: DerivedPost[]; secs?: number };

const LONG = new Set(["substack", "medium", "linkedin_newsletter"]);
// X counts every link as a fixed length (platforms.x.link_length); other platforms count plain characters.
const count = (text: string, linkLength?: number) =>
  linkLength ? text.replace(/https?:\/\/\S+/g, "x".repeat(linkLength)).length : text.length;

function Writer() {
  const params = useSearchParams();
  const router = useRouter();
  const topics = useApi<Topic[]>("/api/topics");
  const targets = useApi<Target[]>("/api/derive/targets");
  const caps = useApi<Capabilities>("/api/capabilities");
  const [topic, setTopic] = useState(params.get("topic") || "");
  const files = useApi<TopicFile[]>(topic ? `/api/topics/${topic}/files` : null, [topic]);
  const [source, setSource] = useState(params.get("source") || "");
  const [chosen, setChosen] = useState<string[]>([]);
  const [runs, setRuns] = useState<Record<string, State>>({});
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: React.ReactNode } | null>(null);

  const articles = useMemo(() => (files.data || []).filter((f) => LONG.has(f.platform)), [files.data]);
  useEffect(() => {
    if (!source && articles.length) setSource((articles.find((a) => a.platform === "substack") || articles[0]).path);
  }, [articles, source]);
  // ?platforms=linkedin,x (from a project's checklist) ticks only those; otherwise every target
  useEffect(() => {
    if (!targets.data || chosen.length) return;
    const want = (params.get("platforms") || "").split(",").filter(Boolean);
    const all = targets.data.map((t) => t.platform);
    setChosen(want.length && want.some((w) => all.includes(w)) ? all.filter((x) => want.includes(x)) : all);
  }, [targets.data, chosen.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const src = articles.find((a) => a.path === source);
  const busy = Object.values(runs).some((r) => r.status === "writing" || r.status === "waiting");

  const write = async () => {
    setMsg(null);
    const start: Record<string, State> = {};
    chosen.forEach((p) => { start[p] = { status: "waiting", posts: [] }; });
    setRuns(start);
    for (const p of chosen) {  // one platform at a time, so each shows up as soon as it is ready
      setRuns((r) => ({ ...r, [p]: { ...r[p], status: "writing" } }));
      const t0 = Date.now();
      try {
        const out = await api<Record<string, Derived>>("/api/derive", { method: "POST", body: JSON.stringify({ source, targets: [p] }) });
        const d = out[p];
        setRuns((r) => ({ ...r, [p]: { status: d.error ? "failed" : "done", data: d, posts: d.posts || [], secs: Math.round((Date.now() - t0) / 1000) } }));
      } catch (e) {
        setRuns((r) => ({ ...r, [p]: { status: "failed", data: { error: (e as Error).message }, posts: [] } }));
      }
    }
  };

  const edit = (p: string, i: number, text: string) =>
    setRuns((r) => ({ ...r, [p]: { ...r[p], posts: r[p].posts.map((x, k) => (k === i ? { ...x, text } : x)) } }));
  const drop = (p: string, i: number) =>
    setRuns((r) => ({ ...r, [p]: { ...r[p], posts: r[p].posts.filter((_, k) => k !== i) } }));

  const keepFiles = async () => {
    try {
      const saved: string[] = [];
      for (const [p, r] of Object.entries(runs)) {
        if (!r.posts.length) continue;
        const x = await api<{ path: string }>("/api/derive/save", { method: "POST",
          body: JSON.stringify({ topic, platform: p, texts: r.posts.map((d) => d.text), source }) });
        saved.push(x.path);
      }
      setMsg({ kind: "ok", text: `Kept in the topic folder: ${saved.join(", ")}` });
      files.reload();
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  };

  const sendAll = async () => {
    const posts = Object.entries(runs).flatMap(([p, r]) => r.posts.map((d) => ({ platform: p, text: d.text })));
    if (!posts.length) return;
    try {
      await api("/api/queue", { method: "POST", body: JSON.stringify({ posts, general: false, topic }) });
      setMsg({ kind: "ok", text: <>Sent {posts.length} posts for approval. <Link href="/studio/approvals" className="underline">Open Approvals</Link></> });
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  };

  const total = Object.values(runs).reduce((n, r) => n + r.posts.length, 0);

  return (
    <>
      <WriteTabs />
      <div className="grid gap-6 lg:grid-cols-[20rem_1fr]">
        <form onSubmit={(e) => { e.preventDefault(); write(); }} className="space-y-5 self-start rounded-lg border border-line bg-white p-4">
          <div>
            <label htmlFor="topic" className="block text-sm font-medium">Topic</label>
            <select id="topic" value={topic} onChange={(e) => { setTopic(e.target.value); setSource(""); setRuns({}); router.replace(`/studio/write?topic=${e.target.value}`); }}
              className="mt-1 w-full rounded-md border border-line bg-white px-2 py-1.5 text-sm">
              <option value="">Choose a topic</option>
              {topics.data?.map((t) => <option key={t.slug} value={t.slug}>{(t.title || t.slug).replace(/-/g, " ")}</option>)}
            </select>
          </div>
          {topic && (
            <fieldset>
              <legend className="text-sm font-medium">Main article</legend>
              {files.loading && <p className="text-xs text-ink-muted">Reading the folder...</p>}
              {!files.loading && articles.length === 0 && (
                <p className="mt-1 text-xs text-ink-muted">No Substack or Medium file in this topic&apos;s folder yet. Write it first (for example with Claude Code from an idea brief).</p>
              )}
              <div className="mt-1 space-y-1.5">
                {articles.map((a) => (
                  <label key={a.path} className="flex gap-2 text-sm">
                    <input type="radio" name="src" checked={source === a.path} onChange={() => setSource(a.path)} className="mt-1 accent-sea" />
                    <span><span className="font-medium">{platformName(a.platform)}</span>, {a.words.toLocaleString()} words
                      <span className="block break-all text-xs text-ink-muted">{a.path.split("/").pop()}</span></span>
                  </label>
                ))}
              </div>
              {src && !Object.keys(src.links).length && (
                <p className="mt-2 text-xs text-signal-wait-ink">This article has no live link in its file yet, so the posts will hold a placeholder for it.</p>
              )}
            </fieldset>
          )}
          <fieldset>
            <legend className="text-sm font-medium">Write for</legend>
            <div className="mt-1 space-y-1.5">
              {targets.data?.map((t) => (
                <label key={t.platform} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={chosen.includes(t.platform)} className="accent-sea"
                    onChange={(e) => setChosen((c) => (e.target.checked ? [...c, t.platform] : c.filter((x) => x !== t.platform)))} />
                  {t.label}{t.count > 1 ? ` (${t.count})` : ""}
                </label>
              ))}
            </div>
            <p className="mt-2 text-xs text-ink-muted">Platforms and how many posts each gets are set in Settings under derive.</p>
          </fieldset>
          <Button type="submit" disabled={!source || !chosen.length || busy} className="w-full">
            {busy ? "Writing..." : "Write the posts"}
          </Button>
        </form>

        <section aria-label="Drafts" className="min-w-0 space-y-5" aria-live="polite">
          {!Object.keys(runs).length && (
            <div className="rounded-lg border border-dashed border-line p-8 text-sm text-ink-muted">
              Drafts appear here, one platform at a time. Each takes 10 to 30 seconds on the local model.
            </div>
          )}
          {Object.entries(runs).map(([p, r]) => (
            <div key={p} className="rounded-lg border border-line bg-white">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
                <h2 className="text-sm font-semibold">{r.data?.label || platformName(p)}</h2>
                <span className="text-xs text-ink-muted">
                  {r.status === "waiting" && "Waiting its turn"}
                  {r.status === "writing" && "Writing..."}
                  {r.status === "done" && `${r.data?.model}, ${r.secs}s`}
                </span>
              </div>
              {r.status === "failed" && <div className="p-4"><Notice kind="error">{r.data?.error}</Notice></div>}
              {r.data?.warning && <p className="px-4 pt-3 text-xs text-signal-wait-ink">{r.data.warning}</p>}
              {r.data?.image && (
                <div className="mx-4 mt-3 rounded-md border border-line bg-paper px-3 py-2 text-xs leading-relaxed">
                  <p className="text-ink-muted">{r.data.image.needs}</p>
                  {(r.data.image.type || r.data.image.shows) && (
                    <p><span className="font-medium">Suggested image:</span> {[r.data.image.type, r.data.image.shows].filter(Boolean).join(", ")}</p>
                  )}
                  {r.data.image.alt && <p><span className="font-medium">Alt text draft:</span> {r.data.image.alt}</p>}
                  {r.data.image.prompt && <p><span className="font-medium">Prompt:</span> {r.data.image.prompt}</p>}
                </div>
              )}
              <div className="divide-y divide-line">
                {r.posts.map((d, i) => (
                  <div key={i} className="space-y-2 p-4">
                    <textarea value={d.text} onChange={(e) => edit(p, i, e.target.value)} rows={Math.min(14, Math.max(4, Math.ceil(d.text.length / 70)))}
                      aria-label={`${platformName(p)} post ${i + 1}`}
                      className="w-full rounded-md border border-line p-3 text-[14.5px] leading-relaxed focus:border-sea focus:outline-none" />
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="text-ink-muted">
                        {count(d.text, caps.data?.platforms[p]?.link_length).toLocaleString()}
                        {caps.data?.platforms[p]?.char_limit ? ` of ${caps.data.platforms[p].char_limit?.toLocaleString()}` : ""} characters
                        {caps.data?.platforms[p]?.link_length ? " (a link counts as " + caps.data.platforms[p].link_length + ")" : ""}
                        {d.fixed ? ", tidied by the checks" : ""}
                      </span>
                      <button onClick={() => drop(p, i)} className="text-signal-fail hover:underline">Remove</button>
                    </div>
                    {d.findings.length > 0 && (
                      <ul className="space-y-0.5 text-xs text-signal-wait-ink">
                        {d.findings.map((f, k) => <li key={k}>{f.message}</li>)}
                      </ul>
                    )}
                  </div>
                ))}
              </div>
            </div>
          ))}
          {total > 0 && !busy && (
            <div className="sticky bottom-4 flex flex-wrap items-center justify-end gap-2 rounded-lg border border-line bg-white/95 p-3 shadow-sm backdrop-blur">
              <span className="mr-auto text-sm text-ink-muted">{total} drafts. Checks run again when you approve.</span>
              <Button variant="quiet" onClick={keepFiles}>Keep as files in the topic</Button>
              <Button onClick={sendAll}>Send all for approval</Button>
            </div>
          )}
          {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
        </section>
      </div>
    </>
  );
}

export default function WritePage() {
  return <Suspense><Writer /></Suspense>;
}
