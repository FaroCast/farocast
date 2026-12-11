"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { api, Capabilities } from "@/studio/api";
import { Button, Notice, platformName, useApi } from "@/studio/ui";
import WriteTabs from "@/studio/WriteTabs";

type Finding = { rule: string; severity: string; message: string; line: number; excerpt: string };
type Check = { findings: Finding[]; review?: { ok: boolean | null; issues?: string[]; corrected?: string; _model?: string; error?: string } };
const REMEMBER = "farocast.compose.platforms";

function how(c?: Capabilities["platforms"][string]) {
  if (c?.post) return "Studio posts it";
  if (c?.dry_run) return "Studio types a test; you post it";
  return "You post it; Studio keeps the record";
}

function Composer() {
  const router = useRouter();
  const params = useSearchParams();
  const caps = useApi<Capabilities>("/api/capabilities");
  const all = Object.keys(caps.data?.platforms || {});
  const [chosen, setChosen] = useState<string[]>([]);
  const [base, setBase] = useState("");
  const [own, setOwn] = useState<Record<string, string>>({}); // per-platform text, where it differs
  const [tab, setTab] = useState<string>("all");
  const [general, setGeneral] = useState(!params.get("topic"));
  const [topic, setTopic] = useState(params.get("topic") || "general-posts");
  const [when, setWhen] = useState("");
  const [checks, setChecks] = useState<Record<string, Check> | null>(null);
  const [busy, setBusy] = useState<"check" | "queue" | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    const saved = JSON.parse(localStorage.getItem(REMEMBER) || "null");
    setChosen(Array.isArray(saved) ? saved : ["x"]);
  }, []);
  const pick = (next: string[]) => { setChosen(next); localStorage.setItem(REMEMBER, JSON.stringify(next)); setChecks(null); if (!next.includes(tab)) setTab("all"); };
  const textFor = (p: string) => own[p] ?? base;
  const shown = tab === "all" ? base : textFor(tab);
  const setShown = (v: string) => {
    setChecks(null);
    if (tab === "all") setBase(v); else setOwn((o) => ({ ...o, [tab]: v }));
  };

  const counts = useMemo(() => Object.fromEntries(chosen.map((p) => {
    const c = caps.data?.platforms[p];
    const t = c?.link_length ? textFor(p).replace(/https?:\/\/\S+/g, "x".repeat(c.link_length)) : textFor(p);
    return [p, { n: Array.from(t).length, limit: c?.char_limit }];
  // eslint-disable-next-line react-hooks/exhaustive-deps
  })), [chosen, base, own, caps.data]);
  const over = chosen.filter((p) => counts[p]?.limit && counts[p].n > counts[p].limit!);
  const ready = !!checks && chosen.length > 0 && chosen.every((p) => {
    const c = checks[p];
    return c && !c.findings.some((f) => f.severity === "error") && c.review?.ok !== false;
  });

  async function runCheck() {
    setBusy("check"); setErr(null);
    try {
      const res = await Promise.all(chosen.map((p) =>
        api<Check>("/api/compose/check", { method: "POST", body: JSON.stringify({ text: textFor(p), platform: p, general }) })));
      setChecks(Object.fromEntries(chosen.map((p, i) => [p, res[i]])));
    } catch (e) { setErr((e as Error).message); } finally { setBusy(null); }
  }
  async function queue() {
    setBusy("queue"); setErr(null);
    try {
      await api("/api/queue", { method: "POST", body: JSON.stringify({
        posts: chosen.map((p) => ({ platform: p, text: textFor(p) })), general, topic,
        scheduled_for: when ? new Date(when).toISOString() : null }) });
      router.push("/studio/approvals");
    } catch (e) { setErr((e as Error).message); setBusy(null); }
  }

  return (
    <>
      <WriteTabs />
      <div className="grid gap-8 lg:grid-cols-[1fr_22rem]">
        <div>
          <fieldset className="mb-5">
            <legend className="mb-2 flex w-full items-center gap-3 text-[15px] font-semibold">
              Where it goes
              <span className="ml-auto flex gap-3 text-sm font-normal">
                <button type="button" className="text-sea hover:underline" onClick={() => pick(all.filter((p) => caps.data?.platforms[p].post))}>Only what Studio posts</button>
                <button type="button" className="text-sea hover:underline" onClick={() => pick(all)}>All</button>
                <button type="button" className="text-ink-muted hover:underline" onClick={() => pick([])}>None</button>
              </span>
            </legend>
            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {all.map((p) => {
                const on = chosen.includes(p);
                return (
                  <label key={p} className={`flex cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 transition-colors ${on ? "border-sea bg-sea-tint/60" : "border-line bg-white hover:border-ink-muted"}`}>
                    <input type="checkbox" checked={on} onChange={() => pick(on ? chosen.filter((x) => x !== p) : [...chosen, p])} className="mt-1 accent-sea" />
                    <span>
                      <span className="block font-medium">{platformName(p)}</span>
                      <span className="block text-xs text-ink-soft">{caps.data?.platforms[p].destination.label}</span>
                      <span className="block text-xs text-ink-muted">{how(caps.data?.platforms[p])}</span>
                    </span>
                  </label>
                );
              })}
            </div>
            {caps.data && !caps.data.worker_running && <p className="mt-2 text-sm text-signal-fail">The browser worker is not running; Studio cannot post until it is.</p>}
          </fieldset>

          {chosen.length > 1 && (
            <div className="mb-2 flex flex-wrap gap-1 text-sm" role="tablist" aria-label="Text for">
              {["all", ...chosen].map((p) => (
                <button key={p} role="tab" aria-selected={tab === p} onClick={() => setTab(p)}
                  className={`rounded-md px-2.5 py-1 ${tab === p ? "bg-ink text-white" : "text-ink-soft hover:bg-line/50"}`}>
                  {p === "all" ? "Same text everywhere" : platformName(p)}{p !== "all" && own[p] !== undefined ? " (own text)" : ""}
                </button>
              ))}
            </div>
          )}
          <label htmlFor="body" className="sr-only">Post text</label>
          <textarea id="body" value={shown} onChange={(e) => setShown(e.target.value)} rows={8}
            placeholder={tab === "all" ? "Write the post the way you would say it." : `Text for ${platformName(tab)} only`}
            className="w-full rounded-lg border border-line bg-white p-4 text-[16px] leading-relaxed focus:border-sea focus:outline-none" />
          <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
            {tab !== "all" && own[tab] !== undefined && (
              <button className="text-sea hover:underline" onClick={() => { const o = { ...own }; delete o[tab]; setOwn(o); setChecks(null); }}>Use the shared text again</button>
            )}
            <span className="ml-auto flex flex-wrap gap-x-4">
              {chosen.map((p) => counts[p]?.limit ? (
                <span key={p} className={`tabular-nums ${counts[p].n > counts[p].limit! ? "font-semibold text-signal-fail" : "text-ink-muted"}`}>
                  {platformName(p)} {counts[p].n}/{counts[p].limit}
                </span>) : null)}
            </span>
          </div>

          {/* kept in view while the text is long: the options and the two actions stay at the bottom of the window */}
          <div className="sticky bottom-0 z-10 -mx-2 mt-4 border-t border-line bg-paper/95 px-2 pb-4 pt-3 backdrop-blur">
          <div className="flex flex-wrap items-center gap-4 text-sm">
            <label className="flex items-center gap-2"><input type="checkbox" checked={general} onChange={(e) => { setGeneral(e.target.checked); setChecks(null); }} className="accent-sea" />Standalone post (no article link needed)</label>
            <label className="flex items-center gap-2">Topic
              <input value={topic} onChange={(e) => setTopic(e.target.value)} className="w-56 rounded-md border border-line bg-white px-2 py-1 focus:border-sea focus:outline-none" /></label>
            <label className="flex items-center gap-2">Post at
              <input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} className="rounded-md border border-line bg-white px-2 py-1 focus:border-sea focus:outline-none" /></label>
            {!when && <span className="text-ink-muted">Empty means right after you approve.</span>}
          </div>
          <div className="mt-3 flex gap-2">
            <Button variant="quiet" onClick={runCheck} disabled={!base.trim() || !chosen.length || over.length > 0 || !!busy}>{busy === "check" ? "Checking..." : `Check for ${chosen.length} platform${chosen.length === 1 ? "" : "s"}`}</Button>
            <Button onClick={queue} disabled={!ready || !!busy}>{busy === "queue" ? "Sending..." : "Send for approval"}</Button>
          </div>
          {over.length > 0 && <p className="mt-2 text-sm text-signal-fail">Too long for {over.map(platformName).join(" and ")}. Shorten it, or give that platform its own text.</p>}
          {err && <div className="mt-3"><Notice kind="error">{err}</Notice></div>}
          </div>
        </div>

        <aside aria-live="polite">
          <h2 className="mb-2 text-[15px] font-semibold">Check</h2>
          {!checks && <p className="text-sm text-ink-muted">Your writing rules run first, then your local model reads each text once for typos and stray characters.</p>}
          {checks && (
            <div className="space-y-5 text-sm">
              {chosen.map((p) => {
                const c = checks[p];
                if (!c) return null;
                const errs = c.findings.filter((f) => f.severity === "error");
                return (
                  <div key={p}>
                    <h3 className="mb-1.5 font-medium">{platformName(p)}</h3>
                    {c.findings.length === 0 ? <Notice kind="ok">Your writing rules pass.</Notice> : (
                      <ul className="space-y-2">
                        {c.findings.map((f, i) => (
                          <li key={i} className={`rounded-md border px-3 py-2 ${f.severity === "error" ? "border-signal-fail/30 bg-signal-fail/5" : "border-signal-wait/40 bg-signal-wait/5"}`}>
                            <p className="font-medium">{f.message}</p>
                            {f.excerpt && <p className="mt-0.5 text-xs text-ink-muted">{f.excerpt}</p>}
                          </li>
                        ))}
                      </ul>
                    )}
                    {c.review && errs.length === 0 && (
                      <div className="mt-2">
                        {c.review.error ? <Notice kind="error">Model review failed: {c.review.error}</Notice>
                          : c.review.ok ? <Notice kind="ok">{c.review._model} found no typos or stray characters.</Notice> : (
                            <div className="rounded-md border border-signal-fail/30 bg-signal-fail/5 px-3 py-2">
                              <p className="font-medium">{c.review._model} found:</p>
                              <ul className="ml-4 list-disc">{(c.review.issues || []).map((x, i) => <li key={i}>{x}</li>)}</ul>
                              {c.review.corrected && c.review.corrected !== textFor(p) && (
                                <Button variant="quiet" className="mt-2" onClick={() => {
                                  if (own[p] !== undefined) setOwn((o) => ({ ...o, [p]: c.review!.corrected! }));
                                  else setBase(c.review!.corrected!);
                                  setChecks(null);
                                }}>Use the corrected text</Button>
                              )}
                            </div>
                          )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </aside>
      </div>
    </>
  );
}

export default function ComposePage() {
  return <Suspense><Composer /></Suspense>;
}
