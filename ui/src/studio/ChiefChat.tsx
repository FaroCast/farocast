"use client";

// Home > Chief: one agent to talk to. It plans with the model, runs Farocast's own tools step by step, asks when it is
// unsure and reports. It never publishes: a text goes to Approvals only by your click here or in Agents, and the
// approval after it is yours too. Steps show plain names, never tool ids.
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { API_BASE, api } from "./api";
import { Button, Notice, platformName, StatusPill, useApi } from "./ui";

type Text = { task: string; platform: string; verdict: string; sent: boolean; can_send: boolean };
type Qa = { task: string; platform: string | null; verdict: string; serious: string[] };
type Step = { n: number; tool: string; label: string; args: Record<string, unknown>; why: string | null; status: string; summary: string | null;
  files: string[]; links: string[]; error_code: string | null; detail: string | null; seconds: number | null; job_id: string | null; qa: Qa[]; texts: Text[] };
type Msg = { role: string; kind: string; text: string; at: string };
type Doctor = { code: string; say: string; next: string; next_label: string | null; step?: number };
type Earlier = { id: string; request: string; status: string; report: string | null };
type Run = { id: string; request: string; status: string; question: string | null; error: string | null; report: string | null;
  rounds: number; model: string | null; created: string; ended: string | null; messages: Msg[]; steps: Step[]; folder: string | null;
  doctor: Doctor[]; follows: string | null; earlier: Earlier[] };
type RunRow = { id: string; request: string; status: string; created: string };

const WORKING = ["waiting", "planning", "running"];
const STATE: Record<string, string> = {
  waiting: "Waiting for its turn", planning: "Deciding the next step", running: "Running a step", asking: "Waiting for your answer",
  done: "Finished", needs_you: "Ready for your approval", fix_first: "Fix first: QA found serious faults", failed: "Failed", stopped: "Stopped",
};
const TEXT: Record<string, string> = { linkedin: "LinkedIn post", xthread: "X thread", newsletter: "Newsletter", captions: "Caption", article: "Article", text: "Text" };
const POST: Record<string, string> = { linkedin: "LinkedIn post", x: "X thread", linkedin_newsletter: "Newsletter", youtube: "Video scripts" };
// "revise text" and "check text" name no kind, so the platform of the draft does
const textName = (t: Text) => {
  const kind = t.task.replace(/^(check|revise) /, "");
  return (kind !== "text" && TEXT[kind]) || POST[t.platform] || platformName(t.platform);
};
const NEXT: Record<string, string> = { browser: "the browser route", wait: "wait and try again", report: "nothing more by itself", ask: "ask you" };

// Shown only when the chief is on (chief.enabled, read from /api/health).
export default function ChiefChat() {
  const { data: health } = useApi<{ features?: Record<string, boolean> }>("/api/health");
  return health?.features?.chief ? <Chat /> : null;
}

function Chat() {
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [runId, setRunId] = useState<string | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [text, setText] = useState("");
  const [fresh, setFresh] = useState(false);
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sentNote, setSentNote] = useState<string | null>(null);

  const loadRuns = useCallback(async () => {
    try {
      const rows = await api<RunRow[]>("/api/chief/runs?limit=6");
      setRuns(rows);
      setRunId((cur) => cur || rows[0]?.id || null);
    } catch (e) { setError((e as Error).message); }
  }, []);
  const loadRun = useCallback(async (id: string) => {
    try { setRun(await api<Run>(`/api/chief/runs/${id}`)); setError(null); } catch (e) { setError((e as Error).message); }
  }, []);

  // /studio?run=<id> opens that run (the work queue links a waiting run there).
  useEffect(() => { const r = new URLSearchParams(window.location.search).get("run"); if (r) setRunId(r); }, []);
  useEffect(() => { loadRuns(); }, [loadRuns]);
  useEffect(() => { if (runId) loadRun(runId); }, [runId, loadRun]);
  const working = !!run && WORKING.includes(run.status);
  useEffect(() => {
    if (!runId || !working) return;
    const t = setInterval(() => loadRun(runId), 2000);
    return () => clearInterval(t);
  }, [runId, working, loadRun]);
  const status = run?.status;
  useEffect(() => { if (status && !WORKING.includes(status)) loadRuns(); }, [status, loadRuns]);

  async function send(path: string, body: Record<string, unknown>, after: (id: string) => void) {
    setBusy(true);
    try {
      const got = await api<{ run_id?: string; status?: string }>(path, { method: "POST", body: JSON.stringify(body) });
      after(got.run_id || runId || "");
      setError(null);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  const ask = () => send("/api/chief/messages", { text, new: fresh }, (id) => { setText(""); setFresh(false); setRunId(id); loadRun(id); loadRuns(); });
  const answer = () => run && send(`/api/chief/runs/${run.id}/answer`, { text: reply }, (id) => { setReply(""); loadRun(id); });
  const stop = () => run && send(`/api/chief/runs/${run.id}/stop`, {}, (id) => loadRun(id));
  // The existing Approvals flow (Agents > a job > Send to Approvals): your click puts the text there; it still waits for your approval.
  const toApprovals = (job: string, t: Text) => send(`/api/agents/jobs/${job}/queue`, { task: t.task }, () => {
    setSentNote(`${textName(t)} is in Approvals now. It waits there for your approval.`);
    if (run) loadRun(run.id);
  });

  const talk = (run?.messages || []).filter((m) => m.kind !== "question" || run?.status !== "asking" || m.text !== run.question);
  const waitsOnYou = run && ["needs_you", "fix_first"].includes(run.status);

  return (
    <section aria-labelledby="chief" className="rounded-xl border border-line bg-white">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-5 py-3">
        <h2 id="chief" className="text-[16px] font-semibold">Chief</h2>
        {runs.length > 1 && (
          <label className="flex min-w-0 max-w-full items-center gap-2 text-[13px] text-ink-muted">
            Earlier requests
            <select value={runId || ""} onChange={(e) => setRunId(e.target.value)} className="min-w-0 max-w-[16rem] rounded-md border border-line bg-white px-2 py-1 text-[13px] text-ink">
              {runs.map((r) => <option key={r.id} value={r.id}>{r.request.slice(0, 60)}</option>)}
            </select>
          </label>
        )}
      </div>
      <div className="space-y-4 px-5 py-4">
        <p className="text-[13px] text-ink-muted">
          Ask for research, an outline, a draft, posts or video scripts. The chief runs Farocast&apos;s tools one step at a time,
          asks when it is unsure and never publishes: a text goes to Approvals only when you send it.
        </p>
        {error && <Notice kind="error">{error}</Notice>}
        {sentNote && <Notice kind="ok">{sentNote}</Notice>}

        {run && (
          <div className="space-y-3">
            {run.earlier.length > 0 && (
              <div className="rounded-lg border border-dashed border-line px-3 py-2 text-[13px] text-ink-muted">
                <span className="font-medium text-ink-soft">Follows on from</span>{" "}
                {run.earlier.map((e, i) => (
                  <button key={e.id} onClick={() => setRunId(e.id)} className="text-sea-dark underline-offset-2 hover:underline">
                    {i > 0 && ", "}{e.request.slice(0, 80)}
                  </button>
                ))}
              </div>
            )}
            <ol className="space-y-2">
              {talk.map((m, i) => (
                <li key={i} className={`rounded-lg px-3 py-2 text-sm ${m.role === "you" ? "bg-paper" : "border border-line"}`}>
                  <span className="mb-0.5 block text-xs font-medium text-ink-muted">{m.role === "you" ? "You" : "Chief"}</span>
                  <span className="whitespace-pre-wrap text-ink">{m.text}</span>
                </li>
              ))}
            </ol>

            {run.steps.length > 0 && (
              <div>
                <p className="mb-1.5 text-[13px] font-medium text-ink-soft">Plan</p>
                <ol className="divide-y divide-line rounded-lg border border-line">
                  {run.steps.map((s) => <StepRow key={s.n} run={run} s={s} busy={busy} onSend={toApprovals} />)}
                </ol>
              </div>
            )}

            {run.doctor.length > 0 && (
              <div className="rounded-lg border border-signal-wait/40 bg-signal-wait/5 px-3 py-2">
                <p className="mb-1 text-[13px] font-medium text-ink">What went wrong on the way</p>
                <ul className="space-y-1 text-[13px] text-ink-soft">
                  {run.doctor.map((d, i) => (
                    <li key={i}>
                      {d.step ? <span className="text-ink-muted">Step {d.step}: </span> : null}{d.say}
                      {d.next && <span className="text-ink-muted"> Next: {d.next_label ? d.next_label.toLowerCase() : NEXT[d.next] || d.next}.</span>}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <p className="flex flex-wrap items-center gap-2 text-[13px] text-ink-muted">
              <StatusPill status={run.status === "fix_first" ? "stop" : run.status} />
              <span>{STATE[run.status] || run.status}</span>
              {run.error && <span className="text-signal-fail">{run.error}</span>}
              {waitsOnYou && <Link href="/studio/approvals" className="ml-auto text-sea-dark underline-offset-2 hover:underline">Open Approvals</Link>}
              {(working || run.status === "asking") && <Button variant="quiet" className="ml-auto" onClick={stop} disabled={busy}>Stop</Button>}
            </p>

            {run.status === "asking" && run.question && (
              <div className="rounded-lg border border-signal-wait/40 bg-signal-wait/5 px-3 py-3">
                <label htmlFor="chief-reply" className="mb-1.5 block text-sm font-medium text-ink">{run.question}</label>
                <textarea id="chief-reply" value={reply} onChange={(e) => setReply(e.target.value)} rows={2}
                  className="w-full rounded-md border border-line bg-white px-3 py-2 text-sm focus:border-sea focus:outline-none" />
                <div className="mt-2 flex justify-end">
                  <Button onClick={answer} disabled={busy || !reply.trim()}>Send answer</Button>
                </div>
              </div>
            )}
          </div>
        )}

        <div>
          <label htmlFor="chief-ask" className="mb-1.5 block text-sm font-medium text-ink">What should the chief do?</label>
          <textarea id="chief-ask" value={text} onChange={(e) => setText(e.target.value)} rows={2}
            placeholder="For example: find papers on wind farm maintenance crews and outline an article"
            className="w-full rounded-md border border-line bg-white px-3 py-2 text-sm focus:border-sea focus:outline-none" />
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
            <label className="flex items-center gap-2 text-[13px] text-ink-muted">
              <input type="checkbox" checked={fresh} onChange={(e) => setFresh(e.target.checked)} />
              New conversation (a message that refers to the last request follows on from it)
            </label>
            <Button onClick={ask} disabled={busy || text.trim().length < 2}>Send</Button>
          </div>
        </div>
      </div>
    </section>
  );
}

function StepRow({ run, s, busy, onSend }: { run: Run; s: Step; busy: boolean; onSend: (job: string, t: Text) => void }) {
  const fileUrl = (name: string) => `${API_BASE}/api/chief/runs/${run.id}/file?name=${encodeURIComponent(name)}`;
  return (
    <li className="px-3 py-2 text-sm">
      <span className="flex flex-wrap items-center gap-2">
        <StatusPill status={s.status} />
        <span className="font-medium text-ink">{s.label}</span>
        {s.why && <span className="text-ink-muted">{s.why}</span>}
        {s.seconds !== null && <span className="ml-auto text-xs tabular-nums text-ink-muted">{s.seconds} s</span>}
      </span>
      {s.summary && <span className="mt-1 line-clamp-3 block text-[13px] text-ink-soft">{s.summary}</span>}
      {s.error_code && <span className="mt-1 block text-[13px] text-signal-fail">{s.detail || "This step failed."}</span>}
      {(s.job_id || s.links.length > 0) && (
        <span className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[13px]">
          {s.job_id && <Link href={`/studio/agents?job=${s.job_id}`} className="text-sea-dark underline-offset-2 hover:underline">Open the job in Agents</Link>}
          {s.links.slice(0, 6).map((f) => (
            <a key={f} href={fileUrl(f)} target="_blank" rel="noreferrer" className="text-sea-dark underline-offset-2 hover:underline">{f.split("/").pop()}</a>
          ))}
          {s.links.length > 6 && <span className="text-ink-muted">and {s.links.length - 6} more in the run folder</span>}
        </span>
      )}
      {s.job_id && s.texts.length > 0 && (
        <ul className="mt-2 space-y-1.5">
          {s.texts.map((t) => (
            <li key={t.task} className="flex flex-wrap items-center gap-2 text-[13px]">
              <span className="text-ink">{textName(t)}</span>
              <StatusPill status={t.verdict} />
              {t.sent ? <span className="text-ink-muted">In Approvals</span>
                : t.verdict === "stop" ? <span className="text-signal-fail">Fix first in Agents, or ask the chief to repair it</span>
                : !t.can_send ? <span className="text-ink-muted">Save it into a project from Agents</span>
                : <Button variant="quiet" className="ml-auto" disabled={busy} onClick={() => onSend(s.job_id as string, t)}>Send to Approvals</Button>}
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}
