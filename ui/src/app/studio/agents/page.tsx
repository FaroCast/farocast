"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/studio/api";
import { JobView } from "@/studio/AgentJob";
import { ago } from "@/studio/TopBar";
import { Button, fmtDate, Notice, PageHeader, StatusPill, useApi } from "@/studio/ui";

type Agent = { agent_id: string; name: string; role: string; about: string; did: string; parent: string | null; version: string; since: string | null;
  last_seen: string | null; earlier_keys: number; model_job: string | null; input: string | null; output: string | null; tools: { name: string; does: string }[] };
type Team = { agents: Agent[]; problems: string[]; recipes: { id: string; label: string; from: "idea" | "text"; help: string }[];
  targets: { id: string; platform: string; label: string }[]; languages: Record<string, string>; producer: { long_minutes: number; shorts: number } };
type Job = { id: string; label: string; title: string; status: string; error: string | null; created: string; steps: number; done: number };
type Entry = { seq: number; at: string; agent: string; action: string; subject: string | null; data: Record<string, unknown>; hash: string };
type Consent = { id: string; person: string; use: string; given_by: string; given_on: string; proof: string; limits: string | null; withdrawn_on: string | null };
type Found = { read: number; drafts: number; found: { path: string; platform: string; problems: { what: string; quote: string; serious: boolean }[]; repairs: { what: string }[] }[] };

const TABS = ["Jobs", "Identity", "Activities", "Old Drafts", "Consent"] as const;
const field = "w-full rounded-md border border-line bg-white px-2.5 py-1.5 text-sm";
const DID: Record<string, string> = { job_started: "started a job", job_ended: "ended a job", step_started: "began a step", step_done: "finished a step", step_failed: "could not finish a step",
  model_asked: "asked a model", text_checked: "checked a text", tool_refused: "was refused a tool", sent_to_approvals: "sent a text to Approvals", maintenance_check: "checked old drafts",
  agent_created: "gave an agent its identity", agent_replaced: "gave an agent a new version", agent_retired: "retired an agent" };

export default function AgentsPage() {
  const { data, error } = useApi<Team>("/api/agents");
  const [tab, setTab] = useState<(typeof TABS)[number]>("Jobs");
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Agents" lead="One agent per kind of work. They hand their results on, QA checks them, and everything ends as a draft for you. No agent can publish." />
      {error && <Notice kind="error">{error}</Notice>}
      {data?.problems.map((p) => <div key={p} className="mb-3"><Notice kind="error">{p}</Notice></div>)}
      <div role="tablist" aria-label="Agents" className="mb-5 flex gap-1 border-b border-line cf-noscroll overflow-x-auto sm:overflow-visible">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3.5 py-2 text-[14px] ${tab === t ? "border-sea font-semibold text-ink" : "border-transparent text-ink-soft hover:text-ink"}`}>{t}</button>
        ))}
      </div>
      {tab === "Jobs" && data && <Jobs team={data} />}
      {tab === "Identity" && data && <Cards agents={data.agents} />}
      {tab === "Activities" && data && <LogView agents={data.agents} />}
      {tab === "Old Drafts" && <Maintenance />}
      {tab === "Consent" && <Consents />}
    </div>
  );
}

function Jobs({ team }: { team: Team }) {
  const { data: jobs, reload } = useApi<Job[]>("/api/agents/jobs");
  const [open, setOpen] = useState<string | null>(null);
  // /studio/agents?job=<id> opens that job (the chief's chat links each step to its job). Read once the page has
  // loaded, so the static export works too.
  useEffect(() => { const j = new URLSearchParams(window.location.search).get("job"); if (j) setOpen(j); }, []);
  const busy = jobs?.some((j) => ["running", "waiting"].includes(j.status));
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(reload, 4000);
    return () => clearInterval(t);
  }, [busy, reload]);
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
      <div className="space-y-6">
        <NewJob team={team} onStart={(id) => { setOpen(id); reload(); }} />
        <section aria-label="Jobs">
          <h2 className="mb-2 text-lg font-semibold">Jobs</h2>
          {jobs && !jobs.length && <p className="text-sm text-ink-muted">No jobs yet.</p>}
          <ul className="space-y-1.5">
            {jobs?.map((j) => (
              <li key={j.id}>
                <button onClick={() => { setOpen(j.id); if (window.innerWidth < 1024) setTimeout(() => document.getElementById("job-view")?.scrollIntoView({ behavior: "smooth" }), 50); }} aria-current={open === j.id}
                  className={`w-full rounded-lg border px-3 py-2 text-left text-sm ${open === j.id ? "border-sea bg-sea-tint" : "border-line bg-white hover:border-ink-muted"}`}>
                  <span className="flex items-start justify-between gap-2"><span className="font-medium">{j.title}</span><StatusPill status={j.status} /></span>
                  <span className="mt-0.5 block text-xs text-ink-muted">{j.label}, {j.done} of {j.steps} steps, {ago(j.created)}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      </div>
      <div id="job-view" className="min-w-0">
        {open ? <JobView key={open} id={open} names={Object.fromEntries(team.agents.map((a) => [a.agent_id, a.name]))} onChange={reload} />
          : <Notice>Start a job, or choose one to see its steps and texts.</Notice>}
      </div>
    </div>
  );
}

function NewJob({ team, onStart }: { team: Team; onStart: (id: string) => void }) {
  const [recipe, setRecipe] = useState(team.recipes[0].id);
  const [f, setF] = useState({ topic: "", notes: "", source_path: "", source_text: "", link: "", project: "" });
  const [targets, setTargets] = useState(["linkedin", "xthread"]);
  const [v, setV] = useState({ language: "en", look: "pictures", engine: "none", person: "", sample: "", people: "", shorts: String(team.producer.shorts || 3), images: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const r = team.recipes.find((x) => x.id === recipe)!;
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const setVideo = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });
  const start = async () => {
    setBusy(true); setErr(null);
    const options: Record<string, unknown> = {};
    if (["posts", "article_and_posts"].includes(recipe)) options.platforms = targets;
    if (recipe === "video") Object.assign(options, {
      language: v.language, look: v.look, shorts: Number(v.shorts) || 3, people: v.people.split(",").map((x) => x.trim()).filter(Boolean),
      voice: { engine: v.engine, person: v.person || null, sample: v.sample || null },
      // one picture or clip per line: file | scene | what it shows | source
      images: v.images.split("\n").map((l) => l.split("|").map((x) => x.trim())).filter((p) => p[0]).map(([file, scene, shows, source]) =>
        ({ file, scene: Number(scene) || 0, shows, source, kind: /\.(mp4|mov|webm|mkv)$/i.test(file) ? "clip" : "picture" })) });
    try {
      const got = await api<{ id: string }>("/api/agents/jobs", { method: "POST", body: JSON.stringify({ recipe, options, topic: f.topic, notes: f.notes,
        source_path: r.from === "text" ? f.source_path.trim() || null : null, source_text: r.from === "text" ? f.source_text || null : null, link: f.link.trim() || null, project: f.project.trim() || null }) });
      onStart(got.id);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <section aria-label="New job" className="space-y-3 rounded-lg border border-line bg-white p-4">
      <h2 className="text-lg font-semibold">New Job</h2>
      <label className="block text-sm">Job Type
        <select value={recipe} onChange={(e) => setRecipe(e.target.value)} className={`mt-1 ${field}`}>{team.recipes.map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}</select>
      </label>
      <p className="text-xs text-ink-muted">{r.help}</p>
      {r.from === "idea" ? (<>
        <label className="block text-sm">Topic<input value={f.topic} onChange={set("topic")} className={`mt-1 ${field}`} /></label>
        <label className="block text-sm">Notes (optional)<textarea value={f.notes} onChange={set("notes")} rows={3} className={`mt-1 ${field}`} /></label>
      </>) : (<>
        <label className="block text-sm">File<input value={f.source_path} onChange={set("source_path")} placeholder="topic/substack/posts/article.md" className={`mt-1 ${field}`} /></label>
        <label className="block text-sm">Text<textarea value={f.source_text} onChange={set("source_text")} placeholder="Or paste the text here" rows={4} className={`mt-1 ${field}`} /></label>
        <label className="block text-sm">Article Link (optional)<input value={f.link} onChange={set("link")} placeholder="https://" className={`mt-1 ${field}`} /></label>
      </>)}
      {["posts", "article_and_posts"].includes(recipe) && (
        <fieldset className="text-sm"><legend className="mb-1">Platforms</legend>
          {team.targets.map((t) => (
            <label key={t.id} className="mr-4 inline-flex items-center gap-1.5">
              <input type="checkbox" checked={targets.includes(t.id)} onChange={() => setTargets(targets.includes(t.id) ? targets.filter((x) => x !== t.id) : [...targets, t.id])} />{t.label}
            </label>
          ))}
        </fieldset>
      )}
      {recipe === "video" && (
        <div className="space-y-3 border-t border-line pt-3">
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-sm">Language<select value={v.language} onChange={setVideo("language")} className={`mt-1 ${field}`}>{Object.entries(team.languages).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
            <label className="block text-sm">Shorts<input type="number" min={1} max={8} value={v.shorts} onChange={setVideo("shorts")} className={`mt-1 ${field}`} /></label>
            <label className="block text-sm">Look<select value={v.look} onChange={setVideo("look")} className={`mt-1 ${field}`}><option value="pictures">Slides</option><option value="face">Face to Camera</option><option value="podcast">Podcast</option></select></label>
            <label className="block text-sm">Voice<select value={v.engine} onChange={setVideo("engine")} className={`mt-1 ${field}`}><option value="none">Later</option><option value="recorded">My Voice</option><option value="clone">Cloned Voice</option></select></label>
          </div>
          {v.engine === "clone" && <div className="grid grid-cols-2 gap-3">
            <label className="block text-sm">Speaker<input value={v.person} onChange={setVideo("person")} className={`mt-1 ${field}`} /></label>
            <label className="block text-sm">Voice Sample<input value={v.sample} onChange={setVideo("sample")} className={`mt-1 ${field}`} /></label></div>}
          {v.look !== "pictures" && <label className="block text-sm">People on Screen<input value={v.people} onChange={setVideo("people")} placeholder="Names, with commas" className={`mt-1 ${field}`} /></label>}
          <label className="block text-sm">Own Media (optional)
            <textarea value={v.images} onChange={setVideo("images")} rows={2} placeholder="photo.jpg | 2 | the harbour | my own   or   library:id-of-an-item | 3" className={`mt-1 ${field}`} />
            <span className="text-xs text-ink-muted">One per line: file, chapter number, what it shows, whose it is, separated by |. A clip by somebody else needs its source.</span></label>
          {(v.engine === "clone" || v.look !== "pictures") && <p className="text-xs text-ink-muted">A cloned voice or a face needs a recorded consent (tab Consent). Without it the scripts are written, and nothing is handed to the renderer.</p>}
        </div>
      )}
      <label className="block text-sm">Project (optional)<input value={f.project} onChange={set("project")} placeholder="folder name" className={`mt-1 ${field}`} /></label>
      {err && <Notice kind="error">{err}</Notice>}
      <Button onClick={start} disabled={busy}>{busy ? "Starting" : "Start"}</Button>
      <p className="text-xs text-ink-muted">Local models are slow. A set of posts takes some minutes, an article longer. You can leave this page.</p>
    </section>
  );
}

function Cards({ agents }: { agents: Agent[] }) {
  return (
    <div className="space-y-3">
      <p className="max-w-[68ch] text-sm text-ink-soft">Each agent has its own key. Its DID is the public half of that key, so every entry in the log can be traced to the agent that signed it. The rights below are signed by the agent above it and cannot be wider than its own.</p>
      <div className="grid gap-3 md:grid-cols-2">
        {agents.map((a) => (
          <section key={a.did} className="min-w-0 rounded-lg border border-line bg-white p-4">
            <div className="flex items-baseline justify-between gap-3"><h2 className="font-semibold">{a.name}</h2><span className="text-xs text-ink-muted">version {a.version}</span></div>
            <p className="mt-1 text-sm text-ink-soft">{a.about}</p>
            <p className="mt-2 break-all font-mono text-xs text-ink-muted">{a.did}</p>
            <details className="mt-2 text-sm"><summary className="cursor-pointer text-sea-dark">Permissions</summary>
              {a.tools.length ? <ul className="mt-1 list-disc pl-5 text-ink-soft">{a.tools.map((t) => <li key={t.name}>{t.does}</li>)}</ul> : <p className="mt-1 text-ink-soft">It runs no jobs.</p>}
              <p className="mt-2 text-xs text-ink-muted">
                {a.input && `Takes ${a.input}, gives ${a.output}. `}{a.model_job ? `Its model is set in models.yaml under ${a.model_job}. ` : "It uses no model. "}{a.parent && `Answers to: ${agents.find((x) => x.agent_id === a.parent)?.name}. `}
                {a.since && `Since ${fmtDate(a.since)}. `}{a.earlier_keys > 0 && `${a.earlier_keys} earlier key${a.earlier_keys > 1 ? "s" : ""}.`}
              </p></details>
            <p className="mt-2 text-xs text-ink-muted">{a.last_seen ? `Last worked ${ago(a.last_seen)}` : "Has not worked yet"}</p>
          </section>
        ))}
      </div>
    </div>
  );
}

function LogView({ agents }: { agents: Agent[] }) {
  const [agent, setAgent] = useState("");
  const { data } = useApi<Entry[]>(`/api/agents/log?limit=200&agent=${agent}`);
  const { data: check } = useApi<{ ok: boolean; entries: number; problems: string[] }>("/api/agents/log/check");
  const name = (id: string) => agents.find((a) => a.agent_id === id)?.name || id;
  const say = (d: Record<string, unknown>) => ["task", "model", "verdict", "status", "error", "reason"].filter((k) => d[k]).map((k) => `${k}: ${String(d[k]).slice(0, 160)}`).join(", ");
  return (
    <div className="space-y-4">
      {check && <Notice kind={check.ok ? "ok" : "error"}>{check.ok ? `All ${check.entries} entries are signed and in order.` : `The log was changed or cut: ${check.problems.join("; ")}`}</Notice>}
      <label className="text-sm">Agent <select value={agent} onChange={(e) => setAgent(e.target.value)} className="ml-1 rounded-md border border-line bg-white px-2 py-1"><option value="">All</option>{agents.map((a) => <option key={a.did} value={a.agent_id}>{a.name}</option>)}</select></label>
      <div className="overflow-x-auto rounded-lg border border-line bg-white">
        <table className="w-full text-sm"><thead className="bg-paper text-left text-ink-soft"><tr><th className="px-3 py-2 font-medium">No.</th><th className="px-3 py-2 font-medium">Time</th><th className="px-3 py-2 font-medium">Agent</th><th className="px-3 py-2 font-medium">Action</th><th className="px-3 py-2 font-medium">Details</th></tr></thead>
          <tbody>{data?.map((e) => (
            <tr key={e.seq} className="border-t border-line align-top"><td className="px-3 py-2 tabular-nums text-ink-muted">{e.seq}</td><td className="whitespace-nowrap px-3 py-2">{fmtDate(e.at, true)}</td><td className="px-3 py-2">{name(e.agent)}</td>
              <td className="px-3 py-2">{DID[e.action] || e.action.replace(/_/g, " ")}</td><td className="px-3 py-2 text-ink-soft">{say(e.data)}</td></tr>))}</tbody></table>
        {data && !data.length && <p className="px-3 py-4 text-sm text-ink-muted">Nothing yet.</p>}
      </div>
    </div>
  );
}

function Maintenance() {
  const [r, setR] = useState<Found | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const go = async () => { setBusy(true); setErr(null); try { setR(await api<Found>("/api/agents/maintenance", { method: "POST" })); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); } };
  return (
    <div className="space-y-4">
      <p className="max-w-[68ch] text-sm text-ink-soft">QA reads your newest unpublished drafts by the rules. No model is used and no file is changed. It cannot tell whether a number is right, because it does not know the source of an old draft.</p>
      <Button onClick={go} disabled={busy}>{busy ? "Reading drafts" : "Check"}</Button>
      {err && <Notice kind="error">{err}</Notice>}
      {r && <p className="text-sm">{r.read} of {r.drafts} drafts read, {r.found.length} with something to look at.</p>}
      {r?.found.map((x) => (
        <section key={x.path} className="rounded-lg border border-line bg-white p-4 text-sm">
          <Link className="break-all font-medium text-sea-dark underline-offset-2 hover:underline" href={`/studio/explorer?open=${encodeURIComponent(x.path)}`}>{x.path}</Link>
          <ul className="mt-2 list-disc space-y-1 pl-5">{x.problems.map((p, i) => <li key={i}>{p.serious && <b>Serious: </b>}{p.what}{p.quote && <span className="text-ink-muted"> &ldquo;{p.quote}&rdquo;</span>}</li>)}
            {x.repairs.map((p, i) => <li key={`r${i}`} className="text-ink-muted">QA could repair: {p.what}</li>)}</ul>
        </section>
      ))}
    </div>
  );
}

function Consents() {
  const { data, reload } = useApi<Consent[]>("/api/agents/consents");
  const blank = { person: "", use: "voice", given_by: "", given_on: "", proof: "", limits: "" };
  const [f, setF] = useState(blank);
  const [err, setErr] = useState<string | null>(null);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const act = async (path: string, body?: object) => { setErr(null); try { await api(path, { method: "POST", body: JSON.stringify(body || {}) }); if (body) setF(blank); reload(); } catch (e) { setErr((e as Error).message); } };
  return (
    <div className="space-y-5">
      <p className="max-w-[68ch] text-sm text-ink-soft">A cloned voice or a face is used only when that person said yes and you can show it. Write down who said it, when, and where the message or paper is kept. When a yes is taken back, the producer stops at once.</p>
      {data?.length ? (
        <ul className="divide-y divide-line rounded-lg border border-line bg-white text-sm">{data.map((c) => (
          <li key={c.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"><span><b>{c.person}</b>, {c.use}. {c.withdrawn_on ? `Taken back on ${c.withdrawn_on}.` : `Said by ${c.given_by} on ${c.given_on}.`} <span className="text-ink-muted">{c.proof}{c.limits ? ` Limits: ${c.limits}` : ""}</span></span>
            {!c.withdrawn_on && <Button variant="danger" onClick={() => act(`/api/agents/consents/${c.id}/withdraw`)}>Withdraw</Button>}</li>))}</ul>
      ) : <Notice>No consent is recorded, so every cloned voice and every face is blocked. This includes your own.</Notice>}
      <form className="grid max-w-3xl gap-3 rounded-lg border border-line bg-white p-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); act("/api/agents/consents", { ...f, limits: f.limits || null }); }}>
        <label className="text-sm">Person<input required value={f.person} onChange={set("person")} className={`mt-1 ${field}`} /></label>
        <label className="text-sm">Use<select value={f.use} onChange={set("use")} className={`mt-1 ${field}`}><option value="voice">Voice</option><option value="face">Face</option></select></label>
        <label className="text-sm">Given By<input required value={f.given_by} onChange={set("given_by")} className={`mt-1 ${field}`} /></label>
        <label className="text-sm">Date<input required type="date" value={f.given_on} onChange={set("given_on")} className={`mt-1 ${field}`} /></label>
        <label className="text-sm">Proof<input required value={f.proof} onChange={set("proof")} placeholder="Where the message or paper is kept" className={`mt-1 ${field}`} /></label>
        <label className="text-sm">Limits (optional)<input value={f.limits} onChange={set("limits")} className={`mt-1 ${field}`} /></label>
        <div className="sm:col-span-2">{err && <div className="mb-3"><Notice kind="error">{err}</Notice></div>}<Button type="submit">Record</Button></div>
      </form>
    </div>
  );
}
