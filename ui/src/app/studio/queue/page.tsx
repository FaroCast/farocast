"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { api } from "@/studio/api";
import PlatformLogo from "@/studio/PlatformLogo";
import { Button, Notice, PageHeader, useApi } from "@/studio/ui";

// Home > Queue: the posting work that is left (core/workqueue), grouped by kind of work or by project, with who
// can do it and one link to the place where it is done. Finishing, snoozing and skipping are recorded as you ("studio").

type Item = {
  id: string; kind: string; group: string; project: string | null; title: string; why: string; next: string;
  owner: "agent" | "agent_then_you" | "you"; priority: number; age_days: number | null; href: string | null;
  platform: string | null; count: number; manual: boolean; status: string; claimed_by: string | null; note: string | null;
};
type Summary = { open: number; seconds: number; at: string; errors: { detector: string; error: string }[];
  by_owner: Record<string, number> };

const GROUPS: Record<string, string> = {
  project: "Writing", idea: "Ideas", sync: "Live links", post: "Posts", run: "Posts", video: "Video", clip: "Clips",
  comment: "Comments", insights: "Numbers", checks: "Numbers", team: "Agents", chief: "Agents",
  account: "Accounts", todo: "To-do file", manual: "Added by hand",
};
const KINDS: Record<string, string> = {
  "project.no_outline": "No outline yet", "project.no_main": "Main article not written",
  "project.article_not_live": "Articles written, not live", "project.derivative_missing": "Platform versions not written",
  "project.derivative_unsent": "Platform versions not sent for approval", "project.live_issues": "Proof of publishing missing",
  "project.paid_pair": "Paid copies missing", "video.mirror_missing": "Video copies missing on mirrors",
  "idea.no_brief": "Ideas without a brief", "idea.researched": "Researched ideas to decide on",
  "sync.links": "Live links to write into files", "sync.unmatched": "Live posts without a file",
  "post.approval": "Waiting for your approval", "post.approved_unscheduled": "Approved, no time set", "post.overdue": "Approved, did not go out",
  "post.failed": "Failed posts", "run.stuck": "Publish runs that never ended",
  "video.no_plan": "Videos without a plan", "video.plan_unapproved": "Video plans to approve", "video.not_built": "Videos to build",
  "video.build_problems": "Videos with build problems", "video.build_error": "Video steps that stopped",
  "clip.permission": "Clips to decide on", "clip.held": "Held clips", "clip.not_cut": "Clips to cut", "clip.film_missing": "Clip films not found",
  "clip.no_cover": "Clips without a cover", "clip.no_subtitles": "Clips without English subtitles", "clip.to_check": "Clips with notes to check",
  "clip.unposted": "Clips ready, not posted", "clip.readings_due": "Clip numbers due",
  "comment.unanswered": "Comments not answered", "comment.reply_ready": "Replies drafted, not posted", "comment.flagged": "Flagged comments",
  "insights.numbers_stale": "Numbers not read lately", "checks.stale": "Checks not run lately", "insights.advice_stale": "Advice to renew",
  "team.needs_you": "Agent jobs to read", "team.qa_stop": "Agent texts QA stopped", "team.failed": "Agent jobs that failed", "team.stuck": "Agent jobs stuck",
  "chief.asking": "The chief asks you", "chief.needs_you": "Chief runs waiting for you", "chief.fix_first": "Chief runs to fix first",
  "chief.failed": "Chief runs that failed", "account.expiry": "Sign-ins ending",
  "todo.open": "Open requests", manual: "Added by hand",
};
const OWNER: Record<Item["owner"], { label: string; cls: string }> = {
  you: { label: "Only you", cls: "bg-signal-wait/15 text-signal-wait-ink" },
  agent_then_you: { label: "Agent, then you", cls: "bg-sea-tint text-sea-dark" },
  agent: { label: "An agent", cls: "bg-line/60 text-ink-soft" },
};
const WHO = [{ v: "", label: "Everyone" }, { v: "you", label: "Only you" }, { v: "agent_then_you", label: "Agent, then you" }, { v: "agent", label: "An agent" }];
const SHOWN = 6;

const days = (d: number | null) => d === null ? "" : d < 1 ? "today" : d < 2 ? "1 day" : d < 60 ? `${Math.floor(d)} days` : `${Math.round(d / 30)} months`;

function Row({ it, onChange }: { it: Item; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const act = async (what: "done" | "snooze" | "skip") => {
    const body: Record<string, string> = { by: "you" };
    if (what === "skip") {
      const r = window.prompt("Why is it not to be done?");
      if (!r?.trim()) return;
      body.reason = r;
    }
    if (what === "snooze") body.until = new Date(Date.now() + 86400000).toISOString();
    setBusy(true); setErr(null);
    try { await api(`/api/queue/items/${encodeURIComponent(it.id)}/${what}`, { method: "POST", body: JSON.stringify(body) }); onChange(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const o = OWNER[it.owner];
  return (
    <li className="px-5 py-3">
      <div className="flex items-start gap-3">
        {it.platform && <PlatformLogo platform={it.platform} size={18} className="mt-0.5 shrink-0" />}
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-ink">
            {it.priority === 1 && <span className="mr-1.5 rounded bg-signal-fail/10 px-1.5 py-0.5 text-[11px] font-semibold text-signal-fail">Now</span>}
            {it.title}
          </p>
          <p className="mt-0.5 text-[13px] text-ink-soft">{it.why}</p>
          <p className="mt-0.5 text-[13px] text-ink-muted">Next: {it.next}</p>
          {(it.note || it.claimed_by) && (
            <p className="mt-0.5 text-xs text-ink-muted">{it.claimed_by ? `${it.claimed_by} is working on it. ` : ""}{it.note || ""}</p>
          )}
          {err && <p className="mt-1 text-xs text-signal-fail">{err}</p>}
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <span className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${o.cls}`}>{o.label}</span>
          <span className="text-xs tabular-nums text-ink-muted">{days(it.age_days)}</span>
        </div>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2 pl-0">
        {it.href && <Link href={it.href} className="rounded-md bg-sea px-2.5 py-1 text-[13px] font-medium text-white hover:bg-sea-dark">Open</Link>}
        {it.status !== "done" && <>
          <button disabled={busy} onClick={() => act("done")} className="rounded-md border border-line px-2.5 py-1 text-[13px] hover:border-ink-muted">Done</button>
          <button disabled={busy} onClick={() => act("snooze")} className="rounded-md border border-line px-2.5 py-1 text-[13px] hover:border-ink-muted">Tomorrow</button>
          <button disabled={busy} onClick={() => act("skip")} className="rounded-md px-2 py-1 text-[13px] text-ink-muted hover:text-ink">Skip</button>
        </>}
      </div>
    </li>
  );
}

function Group({ title, items, onChange }: { title: string; items: Item[]; onChange: () => void }) {
  const [all, setAll] = useState(false);
  const things = items.reduce((n, x) => n + (x.count || 1), 0);
  return (
    <section className="rounded-xl border border-line bg-white">
      <div className="flex items-center justify-between border-b border-line px-5 py-3">
        <h2 className="text-[16px] font-semibold">{title}</h2>
        <span className="text-[13px] tabular-nums text-ink-muted">{items.length}{things > items.length ? ` items, ${things} things` : ""}</span>
      </div>
      <ul className="divide-y divide-line">{(all ? items : items.slice(0, SHOWN)).map((it) => <Row key={it.id} it={it} onChange={onChange} />)}</ul>
      {items.length > SHOWN && (
        <button onClick={() => setAll(!all)} className="w-full border-t border-line px-5 py-2 text-left text-[13px] text-sea-dark hover:underline">
          {all ? "Show fewer" : `Show all ${items.length}`}
        </button>
      )}
    </section>
  );
}

function NewItem({ onDone }: { onDone: () => void }) {
  const [f, setF] = useState({ title: "", next: "", owner: "agent", project: "" });
  const [err, setErr] = useState<string | null>(null);
  const save = async () => {
    try {
      await api("/api/queue/items", { method: "POST", body: JSON.stringify({ ...f, project: f.project || null, by: "you" }) });
      setF({ title: "", next: "", owner: "agent", project: "" }); onDone();
    } catch (e) { setErr((e as Error).message); }
  };
  const input = "rounded-md border border-line px-2.5 py-1.5 text-sm";
  return (
    <section aria-label="Add an item" className="rounded-xl border border-line bg-white p-4">
      <div className="grid gap-2 md:grid-cols-[2fr_2fr_1fr_1fr_auto]">
        <input aria-label="What is to be done" placeholder="What is to be done" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} className={input} />
        <input aria-label="Next step" placeholder="Next step" value={f.next} onChange={(e) => setF({ ...f, next: e.target.value })} className={input} />
        <input aria-label="Project" placeholder="Project (folder)" value={f.project} onChange={(e) => setF({ ...f, project: e.target.value })} className={input} />
        <select aria-label="Who" value={f.owner} onChange={(e) => setF({ ...f, owner: e.target.value })} className={input}>
          {WHO.slice(1).map((w) => <option key={w.v} value={w.v}>{w.label}</option>)}
        </select>
        <Button onClick={save} disabled={!f.title.trim()}>Add</Button>
      </div>
      {err && <p className="mt-2 text-xs text-signal-fail">{err}</p>}
    </section>
  );
}

export default function Queue() {
  const [by, setBy] = useState<"kind" | "project">("kind");
  const [who, setWho] = useState("");
  const [group, setGroup] = useState("");
  const [fresh, setFresh] = useState(0);
  const [adding, setAdding] = useState(false);
  const q = `/api/queue/items?limit=2000${who ? `&owner=${who}` : ""}${fresh ? "&fresh=true" : ""}`;
  const list = useApi<{ items: Item[] }>(q, [fresh]);
  const sum = useApi<Summary>("/api/queue/summary", [fresh]);
  const items = useMemo(() => (list.data?.items || []).filter((x) => !group || (GROUPS[x.group] || x.group) === group), [list.data, group]);
  const groups = useMemo(() => Array.from(new Set((list.data?.items || []).map((x) => GROUPS[x.group] || x.group))).sort(), [list.data]);
  const sections = useMemo(() => {
    const out = new Map<string, Item[]>();
    for (const it of items) {
      const k = by === "kind" ? (KINDS[it.kind] || it.kind) : (it.project || "No project");
      out.set(k, [...(out.get(k) || []), it]);
    }
    const best = (xs: Item[]) => Math.min(...xs.map((x) => x.priority));
    return Array.from(out.entries()).sort((a, b) => best(a[1]) - best(b[1]) || b[1].length - a[1].length);
  }, [items, by]);
  const reload = () => { list.reload(); sum.reload(); };
  const s = sum.data;
  const select = "rounded-md border border-line bg-white px-2.5 py-1.5 text-sm";

  return (
    <>
      <PageHeader title="Queue" lead="Posting work that is left, who can do it, and where it is done. Agents claim an item before they work on it.">
        <Button variant="quiet" onClick={() => setAdding(!adding)}>{adding ? "Close" : "Add an item"}</Button>
        <Button variant="quiet" onClick={() => setFresh((n) => n + 1)}>Look again</Button>
      </PageHeader>
      {adding && <div className="mb-4"><NewItem onDone={() => { setAdding(false); reload(); }} /></div>}
      {list.error && <div className="mb-4"><Notice kind="error">{list.error}</Notice></div>}
      {s && s.errors.length > 0 && (
        <div className="mb-4"><Notice kind="error">Some checks could not run: {s.errors.map((e) => `${e.detector} (${e.error})`).join("; ")}</Notice></div>
      )}
      {s && (
        <p className="mb-4 text-sm text-ink-soft">
          {s.open} open: {s.by_owner.you || 0} only you can do, {s.by_owner.agent_then_you || 0} an agent prepares for you, {s.by_owner.agent || 0} an
          agent can finish alone. Looked at {new Date(s.at).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}.
        </p>
      )}
      <div className="mb-5 flex flex-wrap items-center gap-2">
        <div role="group" aria-label="Group by" className="inline-flex rounded-md border border-line bg-white p-0.5">
          {(["kind", "project"] as const).map((v) => (
            <button key={v} onClick={() => setBy(v)} aria-pressed={by === v}
              className={`rounded px-2.5 py-1 text-sm ${by === v ? "bg-sea-tint font-medium text-sea-dark" : "text-ink-soft hover:text-ink"}`}>
              {v === "kind" ? "By kind" : "By project"}
            </button>
          ))}
        </div>
        <select aria-label="Who can do it" value={who} onChange={(e) => setWho(e.target.value)} className={select}>
          {WHO.map((w) => <option key={w.v} value={w.v}>{w.label}</option>)}
        </select>
        <select aria-label="Area" value={group} onChange={(e) => setGroup(e.target.value)} className={select}>
          <option value="">Every area</option>
          {groups.map((g) => <option key={g} value={g}>{g}</option>)}
        </select>
      </div>
      {list.loading && !list.data && <p className="text-sm text-ink-muted">Looking at the projects, posts, clips and agents</p>}
      {list.data && !items.length && <Notice>Nothing is left here.</Notice>}
      <div className="grid gap-5 xl:grid-cols-2">
        {sections.map(([title, xs]) => <Group key={title} title={title} items={xs} onChange={reload} />)}
      </div>
    </>
  );
}
