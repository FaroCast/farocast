"use client";

// One job: its steps, its texts with what QA found, and what you can do with them.
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "./api";
import { Button, Notice, platformName, StatusPill, useApi } from "./ui";

type Problem = { kind: string; what: string; quote: string; serious: boolean; part: number; found_by: string };
type Fix = { what: string; before: string; after: string };
type Report = { verdict: string; problems: Problem[]; fixes: Fix[]; checked_by_model: boolean; note: string };
type Draft = { platform: string; parts: string[]; title: string | null; link: string | null; written_by: string; notes: string[] };
type Change = { before: string; after: string };
type Output = { draft?: Draft; report?: Report; yours?: { draft: Draft; report: Report; changes?: Change[] }; sent?: { at: string }; blocked?: string[];
  findings?: { text: string; sources: number[] }[]; gaps?: string[]; left_out?: string[]; sources?: { n: number; title: string; url: string | null; kind: string; year: number | null; material?: string | null }[]; library_used?: string[]; web_searched?: boolean;
  sections?: { heading: string; point: string }[]; angle?: string; title?: string } | null;
type Step = { n: number; agent: string; task: string; status: string; model: string | null; seconds: number | null; attempts: number; error: string | null; output: Output };
type JobOne = { id: string; label: string; title: string; status: string; error: string | null; recipe: string; request: { project: string | null }; steps_done: Step[]; files: string[]; folder: string | null };

const TASK: Record<string, string> = { research: "Look for sources", outline: "Plan the piece", article: "Write the article", "check article": "Check the article", linkedin: "Write the LinkedIn post",
  newsletter: "Write the newsletter", xthread: "Write the X thread", captions: "Write the caption", "long video": "Write the long script", shorts: "Write the short scripts", "check video": "Check the scripts", "check text": "Check the text", "revise text": "Repair the text" };
const taskName = (t: string) => TASK[t] || (t.startsWith("check ") ? `Check: ${(TASK[t.slice(6)] || t.slice(6)).replace(/^Write /, "")}` : t);
const LONG = ["substack", "medium", "linkedin_newsletter"];

export function JobView({ id, names, onChange }: { id: string; names: Record<string, string>; onChange: () => void }) {
  const { data: j, error, reload } = useApi<JobOne>(`/api/agents/jobs/${id}`);
  const [err, setErr] = useState<string | null>(null);
  const busy = !!j && ["running", "waiting"].includes(j.status);
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(reload, 3000);
    return () => clearInterval(t);
  }, [busy, reload]);
  useEffect(() => { if (j?.status) onChange(); }, [j?.status, onChange]);
  const act = async (what: string) => { setErr(null); try { await api(`/api/agents/jobs/${id}/${what}`, { method: "POST" }); reload(); onChange(); } catch (e) { setErr((e as Error).message); } };
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!j) return null;
  const texts = j.steps_done.filter((s) => s.output?.draft && j.recipe !== "video");
  const research = j.steps_done.find((s) => s.task === "research")?.output;
  const outline = j.steps_done.find((s) => s.task === "outline")?.output;
  const video = j.steps_done.find((s) => s.task === "check video");
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="text-xl font-semibold">{j.title}</h2><p className="text-sm text-ink-muted">{j.label} <StatusPill status={j.status} /></p></div>
        <div className="flex gap-2">
          {(busy || j.status === "paused") && <Button variant="quiet" onClick={() => act("stop")}>Stop</Button>}
          {["paused", "stopped", "failed"].includes(j.status) && <Button onClick={() => act("go_on")}>{j.status === "failed" ? "Try again from here" : "Go on"}</Button>}
        </div>
      </header>
      {(err || j.error) && <Notice kind={err || j.status === "failed" ? "error" : "info"}>{err || j.error}</Notice>}
      <ol className="divide-y divide-line rounded-lg border border-line bg-white text-sm">
        {j.steps_done.map((s) => (
          <li key={s.n} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-2.5">
            <span><span className="font-medium">{taskName(s.task)}</span> <span className="text-ink-muted">{names[s.agent] || s.agent}</span></span>
            <span className="flex items-center gap-2 text-xs text-ink-muted">
              {s.model}{s.seconds != null && `, ${Math.round(s.seconds)} s`}{s.attempts > 1 && ", tried twice"} <StatusPill status={s.status} />
            </span>
            {s.error && <p className="w-full text-signal-fail">{s.error}</p>}
          </li>
        ))}
      </ol>
      {texts.map((s) => <TextView key={s.n} job={j} step={s} names={names} onChange={reload} />)}
      {video?.output && <VideoView job={j} out={video.output} onChange={reload} />}
      {outline?.sections && (
        <section className="text-sm"><h3 className="mb-1 text-base font-semibold">Plan: {outline.title}</h3><p className="text-ink-soft">{outline.angle}</p>
          <ol className="mt-2 list-decimal space-y-1 pl-5">{outline.sections.map((x, i) => <li key={i}><b>{x.heading}</b> {x.point}</li>)}</ol></section>
      )}
      {research?.findings && (
        <section className="text-sm"><h3 className="mb-1 text-base font-semibold">What the sources say</h3>
          <ul className="list-disc space-y-1 pl-5">{research.findings.map((x, i) => <li key={i}>{x.text} <span className="text-ink-muted">[{x.sources.join(", ")}]</span></li>)}</ul>
          <LibraryUsed ids={research.library_used} none={research.library_used && "Nothing from the library was used."} />
          {research.web_searched === false && <p className="mt-2 text-ink-soft">The web was not searched, as the library held enough checked sources.</p>}
          {!!research.gaps?.length && <p className="mt-2 text-ink-soft">Not found: {research.gaps.join("; ")}</p>}
          <details className="mt-2"><summary className="cursor-pointer text-sea-dark">{research.sources?.length} sources</summary>
            <ol className="mt-1 space-y-1">{research.sources?.map((x) => <li key={x.n}>[{x.n}] {x.url ? <a href={x.url} target="_blank" rel="noreferrer" className="text-sea-dark underline">{x.title}</a> : x.title} <span className="text-ink-muted">{x.kind}, {x.year || "no year"}</span></li>)}</ol></details></section>
      )}
      {!!j.files.length && <details className="text-sm"><summary className="cursor-pointer text-sea-dark">Files of this job</summary><p className="mt-1 break-all text-xs text-ink-muted">{j.folder}</p>
        <ul className="mt-1 space-y-0.5">{j.files.map((f) => <li key={f}><FileLink id={id} name={f} /></li>)}</ul></details>}
    </div>
  );
}

function LibraryUsed({ ids, none }: { ids?: string[]; none?: string }) {
  if (!ids?.length) return none ? <p className="mt-2 text-sm text-ink-muted">{none}</p> : null;
  return <p className="mt-2 text-sm">Used from the library: {ids.map((k, i) => <span key={k}>{i > 0 && ", "}<Link href={`/studio/library?item=${encodeURIComponent(k)}`} className="text-sea-dark underline">{k}</Link></span>)}</p>;
}

function FileLink({ id, name }: { id: string; name: string }) {
  const [text, setText] = useState<string | null>(null);
  const open = async () => {
    if (text != null) return setText(null);
    const { API_BASE, authHeaders } = await import("./api");
    const r = await fetch(`${API_BASE}/api/agents/jobs/${id}/file?name=${encodeURIComponent(name)}`, { headers: authHeaders() });
    setText(r.ok ? await r.text() : "This file could not be read.");
  };
  return <><button onClick={open} aria-expanded={text != null} className="text-sea-dark underline-offset-2 hover:underline">{name}</button>
    {text != null && <pre className="my-2 max-h-96 overflow-auto whitespace-pre-wrap rounded-md border border-line bg-white p-3 text-xs">{text}</pre>}</>;
}

function ReportView({ r }: { r: Report }) {
  return (
    <div className="space-y-2 text-sm">
      <p className="flex flex-wrap items-center gap-2"><StatusPill status={r.verdict} /><span className="text-ink-muted">{r.checked_by_model ? "Checked by rules and by a model." : "Checked by rules only."} {r.note}</span></p>
      {!!r.problems.length && <ul className="space-y-1">{r.problems.map((p, i) => (
        <li key={i} className="rounded-md border border-line bg-paper px-3 py-1.5">{p.serious && <b className="text-signal-fail">Serious: </b>}{p.what}{p.quote && <span className="text-ink-muted"> &ldquo;{p.quote}&rdquo;</span>}
          {p.found_by === "model" && <span className="text-xs text-ink-muted"> (a model thinks so)</span>}</li>))}</ul>}
      {!!r.fixes.length && <details><summary className="cursor-pointer text-sea-dark">{r.fixes.length} repair{r.fixes.length > 1 ? "s" : ""} made</summary><Changes rows={r.fixes} /></details>}
    </div>
  );
}

function Changes({ rows }: { rows: (Change & { what?: string })[] }) {
  return <ul className="mt-2 space-y-2 text-sm">{rows.map((c, i) => <li key={i}>{c.what && <span className="block text-xs text-ink-muted">{c.what}</span>}{c.before && <del className="block text-ink-muted">{c.before}</del>}{c.after && <ins className="block no-underline">{c.after}</ins>}</li>)}</ul>;
}

function TextView({ job, step, names, onChange }: { job: JobOne; step: Step; names: Record<string, string>; onChange: () => void }) {
  const out = step.output!;
  const now = out.yours || { draft: out.draft!, report: out.report!, changes: undefined };
  const [edit, setEdit] = useState<string[] | null>(null);
  const [changes, setChanges] = useState<Change[] | null>(null);
  const [lesson, setLesson] = useState("");
  const [reason, setReason] = useState("");
  const [topic, setTopic] = useState(job.request.project || "");
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string; href?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const d = now.draft, long = LONG.includes(d.platform);
  const post = async (what: string, body: object, done: (r: never) => void) => {
    setBusy(true); setMsg(null);
    try { done(await api(`/api/agents/jobs/${job.id}/${what}`, { method: "POST", body: JSON.stringify({ task: step.task, ...body }) })); onChange(); }
    catch (e) { setMsg({ kind: "error", text: (e as Error).message }); } finally { setBusy(false); }
  };
  const learn = async () => {
    try {
      await api("/api/writer/facts", { method: "POST", body: JSON.stringify({ kind: "lesson", value: lesson, platforms: [d.platform], source: `your edit of "${job.title}"` }) });
      setMsg({ kind: "ok", text: "Kept. The agents read it when a text is close to it." }); setLesson(""); setChanges(null);
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  };
  return (
    <section className="space-y-3 rounded-lg border border-line bg-white p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2"><h3 className="text-base font-semibold">{platformName(d.platform)}</h3>
        <span className="text-xs text-ink-muted">{out.yours ? "Your version" : `Written by: ${names[d.written_by] || d.written_by}`}</span></div>
      <ReportView r={now.report} />
      {d.notes?.map((n) => <p key={n} className="text-sm text-ink-soft">{n}</p>)}
      {(edit || d.parts).map((p, i) => (
        <div key={i} className="text-sm">{d.parts.length > 1 && <span className="text-xs text-ink-muted">Post {i + 1}, {p.length} characters</span>}
          {edit ? <textarea aria-label={`Text ${i + 1}`} value={p} rows={Math.min(30, Math.max(4, Math.ceil(p.length / 90) + p.split("\n").length))} onChange={(e) => setEdit(edit.map((x, k) => (k === i ? e.target.value : x)))} className="w-full rounded-md border border-line px-3 py-2 leading-relaxed" />
            : <p className={`whitespace-pre-wrap leading-relaxed ${long ? "max-h-[32rem] overflow-y-auto" : ""}`}>{p}</p>}</div>
      ))}
      {msg && <Notice kind={msg.kind}>{msg.text} {msg.href && <Link className="underline" href={msg.href}>Open</Link>}</Notice>}
      {!!changes?.length && (
        <div className="rounded-md border border-line bg-paper p-3 text-sm"><p className="font-medium">What you changed</p><Changes rows={changes} />
          <label className="mt-3 block">What should the agents learn from it? (optional)<input value={lesson} onChange={(e) => setLesson(e.target.value)} placeholder="One sentence in your words" className="mt-1 w-full rounded-md border border-line bg-white px-2.5 py-1.5" /></label>
          <Button variant="quiet" className="mt-2" onClick={learn} disabled={lesson.trim().length < 5}>Keep as a lesson</Button></div>
      )}
      {now.report.verdict === "stop" && !edit && !long && <label className="block text-sm">Serious faults are left. If it goes out anyway, say why<input value={reason} onChange={(e) => setReason(e.target.value)} className="mt-1 w-full rounded-md border border-line px-2.5 py-1.5" /></label>}
      <div className="flex flex-wrap items-center gap-2">
        {edit ? <><Button disabled={busy} onClick={() => post("draft", { parts: edit }, (r: { changes: Change[] }) => { setEdit(null); setChanges(r.changes); })}>Save and check</Button><Button variant="quiet" onClick={() => setEdit(null)}>Cancel</Button></> : <>
          <Button variant="quiet" onClick={() => setEdit(d.parts)}>Edit</Button>
          {!long && <Button disabled={busy || !!out.sent} onClick={() => post("queue", { reason }, () => setMsg({ kind: "ok", text: "It waits for your approval.", href: "/studio/approvals" }))}>{out.sent ? "Sent to Approvals" : "Send to Approvals"}</Button>}
          <span className="ml-auto flex items-center gap-2 text-sm"><input aria-label="Project folder" value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="project folder" className="w-44 rounded-md border border-line px-2.5 py-1.5" />
            <Button variant="quiet" disabled={busy || !topic} onClick={() => post("save", { topic }, (r: { path: string }) => setMsg({ kind: "ok", text: `Saved as ${r.path}.`, href: `/studio/explorer?open=${encodeURIComponent(r.path)}` }))}>Save into project</Button></span></>}
      </div>
    </section>
  );
}

function VideoView({ job, out, onChange }: { job: JobOne; out: NonNullable<Output>; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  const ready = job.files.includes("video/handoff.json");
  const again = async () => { setBusy(true); try { await api(`/api/agents/jobs/${job.id}/video_check`, { method: "POST" }); onChange(); } finally { setBusy(false); } };
  return (
    <section className="space-y-3 rounded-lg border border-line bg-white p-4">
      <h3 className="text-base font-semibold">Video scripts</h3>
      {!!out.blocked?.length && <Notice kind="error">Not handed over: {out.blocked.join("; ")}.</Notice>}
      {out.report && <ReportView r={out.report} />}
      <LibraryUsed ids={out.library_used} none={out.library_used && "No picture or clip from the library was used."} />
      <Notice kind={ready ? "ok" : "info"}>{ready ? "The file for the renderer is ready: video/handoff.json. It still needs the spoken audio, the music and the missing pictures. Read what the model found first; that does not hold the file back." : "No file for the renderer yet. It is written once the rules are met and every consent is recorded."}</Notice>
      <ul className="space-y-1 text-sm">{job.files.filter((f) => /-script\.md$/.test(f)).map((f) => <li key={f}><FileLink id={job.id} name={f} /></li>)}</ul>
      <Button variant="quiet" onClick={again} disabled={busy}>Check again</Button>
    </section>
  );
}
