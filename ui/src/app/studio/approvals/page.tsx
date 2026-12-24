"use client";

import { useEffect, useState } from "react";
import { api, Capabilities, Entry } from "@/studio/api";
import FilterMenu, { FilterGroup, FilterValue, passes } from "@/studio/FilterMenu";
import { RunTrack } from "@/studio/RunTrack";
import ChecksPanel from "@/studio/ChecksPanel";
import { Button, fmtDate, Notice, PageHeader, platformName, StatusPill, useApi } from "@/studio/ui";

type Settings = { workspace: { owner?: { name?: string } } };
type Msg = { kind: "ok" | "error"; text: string };

const SECTIONS: { key: string; title: string; empty?: string; test: (e: Entry) => boolean }[] = [
  { key: "planned", title: "Needs your approval", empty: "Nothing waiting. Posts you send from Compose land here.", test: (e) => e.status === "planned" },
  { key: "working", title: "Approved and on their way", test: (e) => e.status === "queued" },
  { key: "failed", title: "Stopped", test: (e) => e.status === "failed" },
  { key: "posted", title: "Live in the last day", test: (e) => e.status === "posted" },
];

function groupRows(rows: Entry[]) {
  const groups: Entry[][] = [];
  const at: Record<string, number> = {};
  for (const e of rows) {
    const k = e.group || e.id;
    if (at[k] === undefined) { at[k] = groups.length; groups.push([]); }
    groups[at[k]].push(e);
  }
  return groups;
}

// Where "Copy and open" takes you for a platform you post to yourself. X and Bluesky take the text in the link.
const OPEN: Record<string, (t: string) => string> = {
  x: (t) => `https://x.com/intent/post?text=${encodeURIComponent(t)}`,
  bluesky: (t) => `https://bsky.app/intent/compose?text=${encodeURIComponent(t)}`,
  linkedin: () => "https://www.linkedin.com/feed/?shareActive=true",
  substack: () => "https://substack.com/home",
  medium: () => "https://medium.com/new-story",
  instagram: () => "https://www.instagram.com/",
};

function Card({ e, caps, me, onDone }: { e: Entry; caps: Capabilities | null; me: string; onDone: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<Msg | null>(null);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(e.text || "");
  const [url, setUrl] = useState("");
  const auto = caps?.platforms[e.platform]?.post;
  const canRehearse = caps?.platforms[e.platform]?.dry_run;
  const running = e.run?.status === "running";
  const due = new Date(e.scheduled_for) <= new Date();
  // Which check held the post in its last run: the model review, or the writer's own automatic checks.
  const heldBy = e.status === "failed" ? e.run?.steps?.find((st) => st.status === "failed")?.name : undefined;
  const canOverride = heldBy === "Model review" || heldBy === "Rules check";
  const [anyway, setAnyway] = useState<null | "ask" | "confirm">(null);
  const [reason, setReason] = useState("");
  const [skipReview, setSkipReview] = useState(true);
  const [skipLint, setSkipLint] = useState(false);
  const anywayReady = reason.trim().length > 0 && (skipReview || skipLint) && (heldBy !== "Rules check" || skipLint);

  async function act(what: string, body?: unknown, method = "POST") {
    setBusy(what); setMsg(null);
    try {
      await api(`/api/schedule/${e.id}${what === "save" ? "" : "/" + what}`, { method, body: body ? JSON.stringify(body) : undefined });
      if (what === "save") setEditing(false);
      onDone();
      return true;
    } catch (x) { setMsg({ kind: "error", text: (x as Error).message }); return false; }
    finally { setBusy(null); }
  }

  return (
    <li className="rounded-lg border border-line bg-white">
      <div className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-2.5 text-sm">
        <span className="font-medium">{platformName(e.platform)}</span>
        <span className="text-ink-soft">to {e.destination.url
          ? <a href={e.destination.url} target="_blank" rel="noreferrer" className="text-sea hover:underline">{e.destination.label}</a>
          : e.destination.label}</span>
        <StatusPill status={running ? "working" : e.status} />
        <span className="text-ink-muted">{e.status === "posted" ? "" : due ? "Goes out on approval" : fmtDate(e.scheduled_for, true)}</span>
        {auto && !due && (e.status === "planned" || e.status === "queued") && (
          <span className="text-xs text-ink-muted">Farocast must be running at {fmtDate(e.scheduled_for, true)} for this to go out.</span>
        )}
        {!auto && e.status !== "posted" && <span className="text-xs text-ink-muted">You post this one yourself; Studio checks it and keeps the record.</span>}
        {e.approved_by && <span className="ml-auto text-xs text-ink-muted">Approved by {e.approved_by}</span>}
      </div>

      {editing ? (
        <div className="px-4 py-3">
          <label htmlFor={`t-${e.id}`} className="sr-only">Post text</label>
          <textarea id={`t-${e.id}`} value={text} onChange={(x) => setText(x.target.value)} rows={5}
            className="w-full rounded-md border border-line p-3 text-[15px] leading-relaxed focus:border-sea focus:outline-none" />
          <div className="mt-2 flex gap-2">
            <Button onClick={() => act("save", { text }, "PUT")} disabled={!!busy || !text.trim()}>Save text</Button>
            <Button variant="quiet" onClick={() => { setEditing(false); setText(e.text || ""); }}>Cancel</Button>
          </div>
        </div>
      ) : <p className="whitespace-pre-wrap px-4 py-4 text-[15px] leading-relaxed">{e.text}</p>}
      {e.status === "planned" && e.text && <ChecksPanel text={e.text} />}

      {e.run && <div className="border-t border-line px-4 py-2.5"><RunTrack run={e.run} /></div>}
      {e.status === "posted" && e.live_url && (
        <div className="flex items-center gap-3 border-t border-line px-4 py-2.5 text-sm">
          <a href={e.live_url} target="_blank" rel="noreferrer" className="font-medium text-sea hover:underline">Open on {platformName(e.platform)}</a>
          <button onClick={() => navigator.clipboard.writeText(e.live_url || "")} className="text-ink-muted hover:text-ink">Copy link</button>
        </div>
      )}
      {e.error && e.status !== "posted" && !running && <div className="px-4 pb-3 pt-1"><Notice kind="error">{e.error}</Notice></div>}
      {e.override && e.status !== "posted" && (
        <p className="px-4 pb-3 text-xs text-ink-muted">
          Approved anyway by {e.override.by} ({fmtDate(e.override.at, true)}), overriding {[e.override.review && "the model review", e.override.lint && "your automatic checks"].filter(Boolean).join(" and ")}. Reason: {e.override.reason}
        </p>
      )}
      {anyway && (
        <div className="mx-4 mb-3 rounded-md border border-line bg-paper p-3 text-sm">
          <p className="mb-2">
            {heldBy === "Rules check" ? "Your automatic checks stopped this post." : "The model review held this post."} Approving anyway
            sends it as it is. Your name, the time, your reason and what the check found are kept in the log.
          </p>
          <label className="mb-1 flex items-center gap-2"><input type="checkbox" checked={skipReview} onChange={(x) => setSkipReview(x.target.checked)} /> Skip the model review for this text</label>
          <label className="mb-2 flex items-center gap-2"><input type="checkbox" checked={skipLint} onChange={(x) => setSkipLint(x.target.checked)} /> Also override my automatic checks{heldBy === "Rules check" ? " (needed: they stopped it)" : ""}</label>
          <label htmlFor={`r-${e.id}`} className="mb-1 block text-ink-soft">Why is it fine to send?</label>
          <input id={`r-${e.id}`} value={reason} onChange={(x) => setReason(x.target.value)} maxLength={500}
            className="mb-2 w-full rounded-md border border-line px-2 py-1 focus:border-sea focus:outline-none" />
          <div className="flex flex-wrap gap-2">
            {anyway === "ask"
              ? <Button onClick={() => setAnyway("confirm")} disabled={!anywayReady}>Continue</Button>
              : <Button variant="danger" disabled={!anywayReady || !!busy}
                  onClick={() => act("approve", { by: `${me} (Studio)`, override_review: skipReview, override_lint: skipLint, reason }).then((ok) => { if (ok) setAnyway(null); })}>
                  {busy === "approve" ? "Approving..." : `Yes, approve anyway${due ? " and post now" : ""}`}
                </Button>}
            <Button variant="quiet" onClick={() => { setAnyway(null); setReason(""); }}>Cancel</Button>
          </div>
        </div>
      )}
      {msg && <div className="px-4 pb-3"><Notice kind={msg.kind}>{msg.text}</Notice></div>}

      {e.status !== "posted" && !running && !editing && (
        <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-2.5">
          {e.status === "planned" && (
            <Button onClick={() => act("approve", { by: `${me} (Studio)` })} disabled={!!busy}>
              {busy === "approve" ? "Approving..." : !auto ? "Approve" : due ? `Approve and post to ${e.destination.label} now` : `Approve for ${fmtDate(e.scheduled_for, true)}`}
            </Button>
          )}
          {auto && e.approved_by && (e.status === "failed" || (e.status === "queued" && !due)) && (
            <Button onClick={() => act("publish")} disabled={!!busy}>{e.status === "failed" ? "Try again" : "Post now"}</Button>
          )}
          {canOverride && !anyway && (
            <Button variant="quiet" onClick={() => { setAnyway("ask"); setSkipLint(heldBy === "Rules check"); setSkipReview(heldBy === "Model review"); }}
              title="Send it even though a check held it. You confirm first, and the reason is logged.">Approve anyway</Button>
          )}
          {canRehearse && <Button variant="quiet" onClick={() => act("rehearse")} disabled={!!busy}
            title="Runs every step and types the post in Chrome, then clears it. Nothing is posted.">Rehearse</Button>}
          <Button variant="quiet" onClick={() => setEditing(true)} disabled={!!busy}>Edit</Button>
          {!auto && (OPEN[e.platform] || e.destination.open_url) && (
            <Button variant="quiet" disabled={!!busy} title="Copies the text, then opens the site so you can paste it and press Post"
              onClick={() => { navigator.clipboard.writeText(e.text || "").catch(() => {}); window.open(OPEN[e.platform] ? OPEN[e.platform](e.text || "") : e.destination.open_url || "", "_blank", "noopener"); }}>
              Copy and open {platformName(e.platform)}
            </Button>
          )}
          {(!auto || e.status === "failed") && (
            <span className="flex items-center gap-2">
              <label htmlFor={`u-${e.id}`} className="sr-only">Link of the live post</label>
              <input id={`u-${e.id}`} value={url} onChange={(x) => setUrl(x.target.value)} placeholder="Posted it yourself? Paste the link"
                className="w-64 rounded-md border border-line px-2 py-1 text-sm focus:border-sea focus:outline-none" />
              <Button variant="quiet" onClick={() => act("mark_posted", { url, by: `${me} (Studio)` })} disabled={!url.startsWith("http") || !!busy}>Mark as posted</Button>
            </span>
          )}
          <Button variant="danger" className="ml-auto" onClick={() => act("reject", { by: `${me} (Studio)` })} disabled={!!busy}>
            {e.status === "planned" ? "Reject" : "Cancel"}
          </Button>
        </div>
      )}
    </li>
  );
}

export default function Approvals() {
  const open = useApi<Entry[]>("/api/schedule?status=planned,queued,failed");
  const recent = useApi<Entry[]>("/api/schedule?status=posted&since_hours=24");
  const caps = useApi<Capabilities>("/api/capabilities");
  const settings = useApi<Settings>("/api/settings");
  const me = settings.data?.workspace.owner?.name || "Owner";
  const [msg, setMsg] = useState<Msg | null>(null);
  const reload = () => { open.reload(); recent.reload(); };

  const all = [...(open.data || []), ...(recent.data || [])];
  const [filter, setFilter] = useState<FilterValue>({});
  const project = (e: Entry) => (e.general || !e.topic ? "General posts" : e.topic);
  const count = (key: (e: Entry) => string) => all.reduce<Record<string, number>>((n, e) => { n[key(e)] = (n[key(e)] || 0) + 1; return n; }, {});
  const pc = count((e) => e.platform), jc = count(project);
  const groups: FilterGroup[] = [
    { id: "platform", label: "Platform", options: Object.keys(pc).map((v) => ({ value: v, label: platformName(v), count: pc[v] })) },
    { id: "project", label: "Project", options: Object.keys(jc).sort().map((v) => ({ value: v, label: v, count: jc[v] })) },
  ];
  const rows = all.filter((e) => passes(filter, "platform", e.platform) && passes(filter, "project", project(e)));
  const busy = rows.some((e) => e.run?.status === "running" || (e.status === "queued" && new Date(e.scheduled_for) <= new Date()));
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(() => { open.reload(); recent.reload(); }, 2000);
    return () => clearInterval(t);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy]);

  async function approveAll(g: Entry[]) {
    setMsg(null);
    try {
      for (const e of g) await api(`/api/schedule/${e.id}/approve`, { method: "POST", body: JSON.stringify({ by: `${me} (Studio)` }) });
      reload();
    } catch (x) { setMsg({ kind: "error", text: (x as Error).message }); }
  }

  return (
    <>
      <PageHeader title="Approvals" lead="Nothing goes live until you approve it. An approved post starts at once if its time has come, otherwise at its time. Each post shows where it is; open Details to see every step. Scheduled posts only go out while Farocast is running; one whose time passed while it was closed goes out when it starts again." />
      {(open.error || caps.error) && <Notice kind="error">{open.error || caps.error}</Notice>}
      {caps.data && !caps.data.worker_running && Object.values(caps.data.platforms).some((x) => x.method === "browser" && x.enabled !== false) && <div className="mb-4"><Notice kind="info">The browser worker is not running, so platforms set to browser mode cannot post. Manual and API platforms are not affected. Start it with: ./farocast start --browser</Notice></div>}
      {msg && <div className="mb-4"><Notice kind={msg.kind}>{msg.text}</Notice></div>}
      {all.length > 0 && <div className="mb-5"><FilterMenu groups={groups} value={filter} onChange={setFilter} results={rows.length} noun="posts" /></div>}
      {SECTIONS.map((sec) => {
        const groups = groupRows(rows.filter(sec.test));
        if (!groups.length && !sec.empty) return null;
        return (
          <section key={sec.key} className="mb-8">
            <h2 className="mb-3 text-[15px] font-semibold">{sec.title}</h2>
            {!groups.length && open.data && <p className="text-sm text-ink-muted">{sec.empty}</p>}
            <div className="space-y-4">
              {groups.map((g) => g.length === 1
                ? <ul key={g[0].id}><Card e={g[0]} caps={caps.data} me={me} onDone={reload} /></ul>
                : (
                  <div key={g[0].group} className="rounded-xl border border-dashed border-line p-3">
                    <div className="mb-3 flex items-center gap-3 px-1 text-sm">
                      <span className="text-ink-soft">Sent together to {g.map((e) => e.destination.label).join(", ")}</span>
                      {sec.key === "planned" && <Button className="ml-auto" onClick={() => approveAll(g)}>Approve all {g.length}</Button>}
                    </div>
                    <ul className="space-y-3">{g.map((e) => <Card key={e.id} e={e} caps={caps.data} me={me} onDone={reload} />)}</ul>
                  </div>
                ))}
            </div>
          </section>
        );
      })}
    </>
  );
}
