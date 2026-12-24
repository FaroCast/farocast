"use client";

import { useSearchParams, useRouter } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { api, API_BASE } from "@/studio/api";
import { Button, Notice, PageHeader, useApi } from "@/studio/ui";

type Action = Record<string, unknown>;
type Beat = { say: string; do?: Action[]; then?: Action[]; speak?: string };
type Scene = { scene: string; part: number; cues?: string[]; beats: Beat[] };
type Plan = { title: string; parts: string[]; scenes: Scene[]; approved?: { by: string; at: string } };
type Report = { problems: string[]; warnings: string[]; seconds: number; lufs: number; beats: number };
type Now = { path: string | null; step: string | null; log: string[]; error: string | null };
type Brief = { path: string; name: string; title: string; stage: string; has_video: boolean };
type List = { videos: Brief[]; missing: string[]; studio: boolean; studio_command: string; voice: string; now: Now };
type One = Brief & { script: string; plan: Plan | null; plan_text: string; problems: string[]; notes: string[]; report: Report | null; now: Now };

const STAGE: Record<string, string> = {
  script: "Needs a plan", plan: "Plan to read", approved: "Ready to build", working: "Working", done: "Finished",
};
const STEP: Record<string, string> = { plan: "Planning", build: "Starting", voice: "Speaking", record: "Recording", join: "Joining", verify: "Checking" };

/** An action in plain words: "Run: npm test", "Highlight: def add(task):, 4 lines". */
function words(a: Action): string {
  const k = ["terminal", "editor_open", "editor_select", "editor_cursor", "browser_open", "click", "scroll", "image", "show", "keys", "wait_for", "wait"].find((x) => x in a) || Object.keys(a)[0];
  const v = a[k];
  const s = (v && typeof v === "object" ? v : {}) as { from?: string; lines?: number; to?: string };
  const t: Record<string, string> = {
    terminal: `Run: ${v}`, editor_open: `Open ${v}`, editor_select: `Highlight: ${s.from}${s.lines ? `, ${s.lines} lines` : s.to ? ` to ${s.to}` : ""}`,
    editor_cursor: `Scroll to: ${s.from}`, browser_open: `Go to ${v}`, click: `Click "${v}"`, scroll: "Scroll down", image: `Show picture ${v}`,
    show: `Switch to the ${v}`, keys: v === "Control+c" ? "Stop the command" : "Clear the terminal", wait_for: `Wait for "${v}"`, wait: `Wait ${v} s`,
  };
  return (t[k] || `${k}: ${v}`) + (k === "terminal" && a.wait_for ? ` (until "${a.wait_for}")` : "");
}

function Videos() {
  const q = useSearchParams(), router = useRouter();
  const path = q.get("v");
  const list = useApi<List>("/api/videos");
  const one = useApi<One>(path ? `/api/videos/one?path=${encodeURIComponent(path)}` : null, [path]);
  const [err, setErr] = useState<string | null>(null);
  const [edit, setEdit] = useState<string | null>(null);
  const [name, setName] = useState(""), [project, setProject] = useState("");
  const now = list.data?.now;
  const busy = !!now?.path;
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(() => { list.reload(); one.reload(); }, 2000);
    return () => clearInterval(t);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy]);

  async function act(what: string, body: object = {}) {
    setErr(null);
    try {
      await api(`/api/videos/${what}`, { method: what === "save" ? "PUT" : "POST", body: JSON.stringify({ path, ...body }) });
    } catch (e) { setErr((e as Error).message); }
    await Promise.all([list.reload(), one.reload()]);
  }
  async function save() {
    setErr(null);
    try { await api("/api/videos/plan", { method: "PUT", body: JSON.stringify({ path, text: edit }) }); setEdit(null); await one.reload(); await list.reload(); }
    catch (e) { setErr((e as Error).message); }
  }
  async function create() {
    setErr(null);
    try {
      const v = await api<Brief>("/api/videos", { method: "POST", body: JSON.stringify({ project, name }) });
      setName(""); await list.reload(); router.push(`/studio/videos?v=${encodeURIComponent(v.path)}`);
    } catch (e) { setErr((e as Error).message); }
  }
  const v = one.data, mine = !!path && now?.path === path;
  const file = (beat?: number) => `${API_BASE}/api/videos/file?path=${encodeURIComponent(path || "")}${beat ? `&beat=${beat}` : `&t=${v?.report?.seconds || ""}`}`;
  let k = 0;

  return (
    <>
      <PageHeader title="Videos" lead="Turn a script into a narrated screen recording. The model suggests what to show for each sentence, you approve the plan, and Farocast records it with real tools." />
      <div className="grid gap-3">
        {(err || list.error) && <Notice kind="error">{err || list.error}</Notice>}
        {now?.error && !busy && <Notice kind="error">The last run stopped. {now.error}</Notice>}
        {list.data?.missing.map((m) => <Notice key={m} kind="error">{m}</Notice>)}
        {list.data && !list.data.missing.length && !list.data.studio && (
          <Notice>The recording studio is not built yet. Run <code>{list.data.studio_command}</code> once in a terminal. You can write and plan videos before that.</Notice>)}
      </div>

      <div className="mt-5 grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)]">
        <nav aria-label="Videos">
          {list.data?.videos.length === 0 && <p className="text-sm text-ink-muted">No videos yet. Start one below; it comes with a small sample you can try at once.</p>}
          <ul className="grid gap-1">
            {list.data?.videos.map((b) => (
              <li key={b.path}>
                <button onClick={() => { setEdit(null); router.push(`/studio/videos?v=${encodeURIComponent(b.path)}`); }} aria-current={b.path === path}
                  className={`w-full rounded-md px-3 py-2 text-left text-sm ${b.path === path ? "bg-sea-tint text-sea-dark" : "hover:bg-ink/[0.05]"}`}>
                  <span className="block font-medium">{b.title}</span>
                  <span className="text-xs text-ink-muted">{STAGE[b.stage]}</span>
                </button>
              </li>))}
          </ul>
          <form className="mt-5 grid gap-2 border-t border-line pt-4" onSubmit={(e) => { e.preventDefault(); create(); }}>
            <label className="text-xs text-ink-muted">Project folder<input required value={project} onChange={(e) => setProject(e.target.value)} className="mt-1 w-full rounded-md border border-line px-2 py-1.5 text-sm text-ink" /></label>
            <label className="text-xs text-ink-muted">Name of the video<input required value={name} onChange={(e) => setName(e.target.value)} className="mt-1 w-full rounded-md border border-line px-2 py-1.5 text-sm text-ink" /></label>
            <Button type="submit" variant="quiet">New video</Button>
          </form>
        </nav>

        {!path || !v ? <p className="text-sm text-ink-muted">{one.error || "Choose a video on the left."}</p> : (
          <section aria-label={v.title}>
            <div className="mb-4 flex flex-wrap items-center gap-2">
              <h2 className="mr-auto text-lg font-semibold">{v.title}</h2>
              <Button variant="quiet" disabled={busy} onClick={() => act("plan")}>{v.plan ? "Plan again" : "Plan with the model"}</Button>
              {v.plan && v.stage === "plan" && <Button disabled={busy || !!v.problems.length} onClick={() => act("approve")}>Approve plan</Button>}
              {(v.stage === "approved" || v.stage === "done") && <Button variant={v.stage === "done" ? "quiet" : "primary"} disabled={busy || !list.data?.studio} onClick={() => act("build")}>{v.stage === "done" ? "Build again" : "Build the video"}</Button>}
            </div>
            <p className="mb-4 text-sm text-ink-muted">The script is <code>{v.path}/script.md</code>. Edit it in Write or any editor, then plan again.</p>

            {mine && <div className="mb-4"><Notice><span className="font-medium">{STEP[now?.step || ""] || "Working"}…</span><span className="block text-xs">{now?.log[now.log.length - 1]}</span></Notice></div>}
            {v.has_video && !mine && <video key={v.report?.seconds} controls preload="metadata" src={file()} className="mb-4 w-full rounded-lg border border-line bg-black" />}
            {v.report && !mine && v.has_video && (v.report.problems.length
              ? <div className="mb-4"><Notice kind="error">The check found {v.report.problems.length} problems. {v.report.problems.join(" ")}</Notice></div>
              : <div className="mb-4"><Notice kind="ok">Checked: {Math.round(v.report.seconds)} s, 1080p, no errors on screen. Watch it yourself before you use it.</Notice></div>)}
            {v.problems.map((p) => <div key={p} className="mb-2"><Notice kind="error">{p}</Notice></div>)}
            {v.notes.map((p) => <div key={p} className="mb-2"><Notice>{p}</Notice></div>)}

            {v.plan && edit === null && (
              <>
                <div className="mb-2 mt-5 flex items-center justify-between">
                  <h3 className="text-[15px] font-semibold">Plan</h3>
                  <button className="text-sm text-sea hover:underline" onClick={() => setEdit(v.plan_text)}>Edit as text</button>
                </div>
                {v.plan.approved && v.stage !== "plan" && <p className="mb-2 text-xs text-ink-muted">Approved. Changing the script or the plan asks for your approval again.</p>}
                {v.plan.scenes.map((s) => (
                  <div key={s.scene} className="mb-4 overflow-hidden rounded-lg border border-line bg-white">
                    <p className="border-b border-line px-4 py-2 text-sm font-medium">{s.scene}</p>
                    <ol className="divide-y divide-line/70">
                      {s.beats.map((b) => {
                        k += 1;
                        return (
                          <li key={k} className="grid gap-x-5 gap-y-1 px-4 py-3 text-sm sm:grid-cols-2">
                            <p className="text-ink">{b.say}</p>
                            <ul className="grid content-start gap-1 text-ink-soft">
                              {!b.do?.length && !b.then?.length && <li className="text-ink-muted">Nothing changes on screen</li>}
                              {b.do?.map((a, i) => <li key={i} className="break-words">{words(a)}</li>)}
                              {b.then?.map((a, i) => <li key={`t${i}`} className="break-words">Afterwards: {words(a)}</li>)}
                              {v.report && v.has_video && !mine && (
                                // eslint-disable-next-line @next/next/no-img-element
                                <li><img src={file(k)} alt={`The screen at the end of this part: ${b.say.slice(0, 60)}`} loading="lazy" className="mt-1 rounded border border-line" /></li>)}
                            </ul>
                          </li>);
                      })}
                    </ol>
                  </div>))}
              </>)}
            {edit !== null && (
              <div className="mt-5">
                <label className="text-sm font-medium" htmlFor="plan">Plan as text</label>
                <textarea id="plan" value={edit} onChange={(e) => setEdit(e.target.value)} spellCheck={false}
                  className="mt-1 h-[60vh] w-full rounded-lg border border-line bg-white p-3 font-mono text-xs" />
                <div className="mt-2 flex gap-2"><Button onClick={save}>Save plan</Button><Button variant="quiet" onClick={() => setEdit(null)}>Discard changes</Button></div>
              </div>)}
          </section>)}
      </div>
    </>
  );
}

export default function Page() {
  return <Suspense><Videos /></Suspense>;
}
