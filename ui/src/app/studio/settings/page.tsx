"use client";

import { useEffect, useMemo, useState } from "react";
import { api } from "@/studio/api";
import { Button, Notice, PageHeader, useApi } from "@/studio/ui";
import RulesEditor from "@/studio/RulesEditor";
import PlatformLogo from "@/studio/PlatformLogo";
import { platformName } from "@/studio/ui";
import { PLATFORM_KEYS, STATUS_CALL } from "@/studio/platformKeys";
import type { StorageStatus } from "@/studio/files/RemoteBar";
import HowToConnect from "@/studio/HowToConnect";

type Json = string | number | boolean | null | Json[] | { [k: string]: Json };
type Obj = { [k: string]: Json };
type Settings = { app: Obj; workspace: Obj; models: Obj; files: { defaults: string; local: string } };
type Secret = {
  name: string; label: string; used_in: string[]; set: boolean; masked: string;
  stored_in?: "secrets" | "legacy_env" | "environment" | null;
};
const STORED_IN: Record<string, string> = {
  secrets: "in Farocast's key file",
  legacy_env: "in the old .env file; save it here to move it",
  environment: "set in the environment Studio was started from",
};
type Available = Record<string, { models: string[]; error: string | null }>;
type Choices = Record<string, Record<string, string>>;

const TABS: { id: string; label: string; scope: "app" | "workspace" | "models" | "keys" | "rules"; keys?: string[]; help: string }[] = [
  { id: "rules", label: "Writing rules", scope: "rules", help: "How the agents write and what they check: tone, dos and don'ts and platform formats as plain text, and the automatic checks (banned words, limits, links)." },
  { id: "keys", label: "Keys", scope: "keys", help: "API keys and the Playwright extension token. They live in Farocast's own key file, secrets.env in its data folder ($FAROCAST_HOME, normally ~/.local/share/farocast), outside the code and never in the settings files, and are shown masked." },
  { id: "workspace", label: "Workspace", scope: "workspace", help: "Your accounts, publications, day-0 set and where things live in your content folder. Saved to the folder's .farocast/workspace.yaml." },
  { id: "routing", label: "Models", scope: "models", help: "Your everyday and strong models, and which one does each job. A job falls back to the everyday model when its own cannot be reached, then to the backup for every job. Start from a preset, pick from what each server offers, or type a name. Each model shows whether your text stays on this machine or is sent to a provider." },
  { id: "models", label: "Model servers", scope: "app", keys: ["llm"], help: "Where each model server or provider lives. Keys are set under Keys." },
  { id: "platforms", label: "Platforms", scope: "app", keys: ["platforms"], help: "For each platform, how Studio posts (your Chrome, the API, or you post it yourself), plus addresses and limits. Connecting LinkedIn through its API is done in the setup wizard at /studio/welcome/, step Platforms." },
  { id: "browser", label: "Browser", scope: "app", keys: ["browser"], help: "The browser worker keeps one connection to your Chrome, in one tab group that never takes focus." },
  { id: "writing", label: "Writing", scope: "app", keys: ["derive", "checks", "briefs", "layout"], help: "What the Write page produces for each platform, the checks before publishing (AI-text signals and copied text, experimental and off by default), research briefs, and how your folder maps to platforms." },
  { id: "studio", label: "Safety and schedule", scope: "app", keys: ["safety", "scheduler", "notifications", "studio", "desktop", "experimental"], help: "Daily caps, quiet hours, how often checks run on their own, desktop notifications, the time zone, the desktop window, and experimental features. The setup wizard is at /studio/welcome/." },
  { id: "folder", label: "Folder and storage", scope: "app", keys: ["workspace", "remote_storage", "storage", "database"], help: "Which folder Studio works on (on this computer, or pulled from a bucket such as S3 or DigitalOcean Spaces, or another folder), where media and backups go, and the database." },
];

const isObj = (v: Json): v is Obj => !!v && typeof v === "object" && !Array.isArray(v);
const isSecret = (v: Json) => isObj(v) && "set" in v && "env" in v;
// setting keys as words, with the usual abbreviations in capitals ("api_port" reads "API port")
const ABBR = new Set(["api", "ui", "url", "urls", "llm", "id", "pdf", "rss", "cdp", "ssl", "db", "sql", "http", "https", "ms", "px", "utc"]);
const human = (k: string) => k.split("_").map((w, i) => (ABBR.has(w.toLowerCase()) ? w.toUpperCase() : i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : w)).join(" ");
const TIMEZONES: string[] = (() => {
  try { return (Intl as unknown as { supportedValuesOf: (k: string) => string[] }).supportedValuesOf("timeZone"); }
  catch { return ["UTC", "Europe/London", "America/New_York", "Asia/Kolkata"]; }
})();

function setPath(o: Obj, path: string[], value: Json) {
  let cur = o;
  path.slice(0, -1).forEach((p) => { if (!isObj(cur[p])) cur[p] = {}; cur = cur[p] as Obj; });
  cur[path[path.length - 1]] = value;
}

const inputCls = (changed: boolean) =>
  `rounded-md border bg-white px-2 py-1 text-sm focus:border-sea focus:outline-none ${changed ? "border-signal-wait" : "border-line"}`;

/** A drop-down of known values that still accepts anything typed in ("Other, type it"). */
function Choice({ id, value, options, onChange, changed }:
  { id: string; value: string; options: Record<string, string>; onChange: (v: string) => void; changed: boolean }) {
  const known = value === "" || value in options;
  const [typing, setTyping] = useState(!known);
  if (typing) {
    return (
      <span className="flex gap-2">
        <input id={id} value={value} onChange={(e) => onChange(e.target.value)} className={`${inputCls(changed)} min-w-0 flex-1`} />
        <button type="button" className="text-xs text-sea hover:underline" onClick={() => setTyping(false)}>Pick from list</button>
      </span>
    );
  }
  return (
    <select id={id} value={value} className={`${inputCls(changed)} max-w-md`}
      onChange={(e) => (e.target.value === "__other" ? setTyping(true) : onChange(e.target.value))}>
      {value === "" && <option value="">Choose</option>}
      {Object.entries(options).map(([k, label]) => <option key={k} value={k}>{label === k ? k : `${label} (${k})`}</option>)}
      <option value="__other">Other, type it</option>
    </select>
  );
}

/** A key inside a settings group: a masked box, the eye shows it, typing a new value and Save stores it in the key file. */
function SecretField({ name, env, set }: { name: string; env: string | null; set: boolean }) {
  const [val, setVal] = useState("");
  const [see, setSee] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [isSet, setIsSet] = useState(set);
  const id = `secret-${env || name}`;
  const toggle = async () => {
    if (!see && isSet && !loaded && env) {
      try { setVal((await api<{ value: string }>(`/api/secrets/${env}`)).value); setLoaded(true); }
      catch (e) { setMsg({ kind: "error", text: (e as Error).message }); return; }
    }
    setSee(!see);
  };
  const save = async () => {
    if (!env || !val.trim()) return;
    setBusy(true);
    try { await api(`/api/secrets/${env}`, { method: "PUT", body: JSON.stringify({ value: val.trim() }) }); setIsSet(true); setLoaded(true); setMsg({ kind: "ok", text: "Saved" }); }
    catch (e) { setMsg({ kind: "error", text: (e as Error).message }); } finally { setBusy(false); }
  };
  const dirty = val.trim() !== "" && !(loaded && !msg);
  return (
    <div className="grid grid-cols-1 items-center gap-1 py-1.5 text-sm sm:grid-cols-[14rem_1fr] sm:gap-4">
      <label htmlFor={id} className="text-ink-soft">{name}</label>
      <span className="flex max-w-md items-center gap-2">
        <span className="relative flex min-w-0 flex-1">
          <input id={id} type={see ? "text" : "password"} autoComplete="off" value={val}
            onChange={(e) => { setVal(e.target.value); setLoaded(false); setMsg(null); }}
            placeholder={isSet ? "••••••••••••" : "Not set"} disabled={!env}
            className="w-full rounded-md border border-line bg-white px-2 py-1.5 pr-9 font-mono text-sm focus:border-sea focus:outline-none" />
          <button type="button" onClick={toggle} disabled={!env || (!isSet && !val)} className="absolute right-1.5 top-1.5 text-ink-soft hover:text-ink disabled:opacity-30"
            aria-label={see ? `Hide ${name}` : `Show ${name}`} title={see ? "Hide" : "Show"}><EyeIcon open={see} /></button>
        </span>
        {dirty && <Button onClick={save} disabled={busy}>Save</Button>}
        {msg && <span className={msg.kind === "ok" ? "text-xs text-signal-live" : "text-xs text-signal-fail"}>{msg.text}</span>}
      </span>
    </div>
  );
}

function Field({ path, value, edits, onEdit, choices }:
  { path: string[]; value: Json; edits: Record<string, Json>; onEdit: (p: string[], v: Json) => void; choices: Choices }) {
  const id = path.join(".");
  const key = path[path.length - 1];
  const v = id in edits ? edits[id] : value;
  const name = human(key);
  const changed = id in edits;
  if (isSecret(value)) {
    const s = value as { env: string | null; set: boolean };
    return <SecretField name={name} env={s.env} set={s.set} />;
  }
  if (isObj(value)) {
    return (
      <fieldset data-setting={id} className="mt-3 border-l-2 border-line pl-4">
        <legend className="text-sm font-semibold text-ink">{name}</legend>
        {Object.entries(value).map(([k, c]) => <Field key={k} path={[...path, k]} value={c} edits={edits} onEdit={onEdit} choices={choices} />)}
      </fieldset>
    );
  }
  const opts = key === "timezone" ? Object.fromEntries(TIMEZONES.map((t) => [t, t])) : choices[key];
  return (
    <div data-setting={id} className="grid grid-cols-1 items-center gap-1 rounded py-1.5 transition-colors sm:grid-cols-[14rem_1fr] sm:gap-4">
      <label htmlFor={id} className="text-sm text-ink-soft">{name}</label>
      {typeof value === "boolean" ? (
        <input id={id} type="checkbox" checked={!!v} onChange={(e) => onEdit(path, e.target.checked)} className="h-4 w-4 accent-sea" />
      ) : typeof value === "number" ? (
        <input id={id} type="number" value={v as number} onChange={(e) => onEdit(path, Number(e.target.value))} className={`${inputCls(changed)} w-40 tabular-nums`} />
      ) : opts && (typeof value === "string" || value === null) ? (
        <Choice id={id} value={(v as string) ?? ""} options={opts} onChange={(x) => onEdit(path, x)} changed={changed} />
      ) : Array.isArray(value) && value.every((x) => typeof x !== "object") ? (
        <input id={id} value={(v as Json[]).join(", ")} onChange={(e) => onEdit(path, e.target.value.split(",").map((s) => s.trim()).filter(Boolean))} className={inputCls(changed)} />
      ) : Array.isArray(value) ? (
        <code className="text-xs text-ink-muted">{JSON.stringify(value)}</code>
      ) : (
        <input id={id} value={(v as string) ?? ""} onChange={(e) => onEdit(path, e.target.value)} className={inputCls(changed)} />
      )}
    </div>
  );
}

function EyeIcon({ open }: { open: boolean }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
      <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z" />
      <circle cx="12" cy="12" r="3" />
      {!open && <path d="M4 4l16 16" />}
    </svg>
  );
}

function KeyRow({ s, onSaved }: { s: Secret; onSaved: (note: string) => void }) {
  const [shown, setShown] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [val, setVal] = useState("");
  const [seeNew, setSeeNew] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [asking, setAsking] = useState(false); // second click needed to remove a key
  const reveal = async () => {
    if (shown !== null) { setShown(null); return; }
    try { setShown((await api<{ value: string }>(`/api/secrets/${s.name}`)).value); } catch (e) { setErr((e as Error).message); }
  };
  const save = async () => {
    try {
      const r = await api<{ note: string }>(`/api/secrets/${s.name}`, { method: "PUT", body: JSON.stringify({ value: val }) });
      setEditing(false); setVal(""); setShown(null); setErr(null); onSaved(`${s.label} saved. ${r.note}`);
    } catch (e) { setErr((e as Error).message); }
  };
  const clear = async () => {
    setAsking(false);
    try {
      const r = await api<{ note?: string }>(`/api/secrets/${s.name}`, { method: "DELETE" });
      setShown(null); onSaved(r.note || `${s.label} removed.`);
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <li className="space-y-2 py-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <div className="min-w-[16rem] flex-1">
          <p className="text-sm font-medium">{s.label}</p>
          <p className="text-xs text-ink-muted">{s.name}{s.used_in.length ? `, used by ${s.used_in.join(", ")}` : ""}{s.set && s.stored_in ? `, ${STORED_IN[s.stored_in]}` : ""}</p>
        </div>
        {s.set ? (
          <span className="flex items-center gap-2">
            <code className="max-w-[22rem] truncate rounded bg-paper px-2 py-1 text-xs">{shown ?? s.masked}</code>
            <button type="button" onClick={reveal} className="rounded p-1 text-ink-soft hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-sea"
              aria-label={shown !== null ? `Hide ${s.label}` : `Show ${s.label}`} title={shown !== null ? "Hide" : "Show"}>
              <EyeIcon open={shown !== null} />
            </button>
          </span>
        ) : <span className="text-sm text-signal-wait-ink">Not set</span>}
        <div className="flex gap-2">
          {!editing && <Button variant="quiet" onClick={() => setEditing(true)}>{s.set ? "Replace" : "Add"}</Button>}
          {s.set && !editing && !asking && <Button variant="danger" onClick={() => setAsking(true)}>Remove</Button>}
          {asking && (
            <span className="flex items-center gap-2 text-sm">
              <span className="text-ink-soft">Remove it from the key file?</span>
              <Button variant="danger" onClick={clear}>Remove {s.label}</Button>
              <Button variant="quiet" onClick={() => setAsking(false)}>Keep it</Button>
            </span>
          )}
        </div>
      </div>
      {editing && (
        <form onSubmit={(e) => { e.preventDefault(); save(); }} className="flex flex-wrap items-center gap-2">
          <label htmlFor={`k-${s.name}`} className="sr-only">New value for {s.label}</label>
          <span className="relative flex min-w-[18rem] flex-1">
            <input id={`k-${s.name}`} type={seeNew ? "text" : "password"} autoComplete="off" value={val} autoFocus
              onChange={(e) => setVal(e.target.value)} placeholder="Paste the key"
              className="w-full rounded-md border border-line bg-white px-2 py-1.5 pr-9 font-mono text-sm focus:border-sea focus:outline-none" />
            <button type="button" onClick={() => setSeeNew((x) => !x)} className="absolute right-1.5 top-1.5 text-ink-soft hover:text-ink"
              aria-label={seeNew ? "Hide what I typed" : "Show what I typed"}><EyeIcon open={seeNew} /></button>
          </span>
          <Button type="submit" disabled={!val.trim()}>Save key</Button>
          <Button type="button" variant="quiet" onClick={() => { setEditing(false); setVal(""); }}>Cancel</Button>
        </form>
      )}
      {err && <Notice kind="error">{err}</Notice>}
    </li>
  );
}

function Keys() {
  const { data, reload } = useApi<Secret[]>("/api/secrets");
  const [note, setNote] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const extra = newName && !data?.some((x) => x.name === newName)
    ? [{ name: newName, label: newName, used_in: [], set: false, masked: "" }] : [];
  return (
    <>
      <ul className="divide-y divide-line">
        {[...(data || []), ...extra].map((s) => <KeyRow key={s.name} s={s} onSaved={(n) => { setNote(n); reload(); }} />)}
      </ul>
      <form onSubmit={(e) => { e.preventDefault(); }} className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-4">
        <label htmlFor="newkey" className="text-sm text-ink-soft">Another key</label>
        <input id="newkey" value={newName} onChange={(e) => setNewName(e.target.value.toUpperCase().replace(/[^A-Z0-9_]/g, ""))}
          placeholder="NAME_OF_KEY" className="rounded-md border border-line px-2 py-1 font-mono text-sm" />
        <span className="text-xs text-ink-muted">Then use it in any setting as {"${NAME_OF_KEY}"}.</span>
      </form>
      <ShellKeys />
      {note && <div className="mt-3"><Notice kind="ok">{note}</Notice></div>}
    </>
  );
}

/** Keys exported in the shell (for example in ~/.bashrc) are refused for paid image calls unless this is on. */
function ShellKeys() {
  const { data, reload } = useApi<{ allow_shell_keys: boolean; providers: { label: string; shell_key: string | null }[] }>("/api/images/providers");
  const [err, setErr] = useState<string | null>(null);
  if (!data) return null;
  const from = data.providers.filter((p) => p.shell_key);
  const set = async (on: boolean) => {
    setErr(null);
    try { await api("/api/settings", { method: "PUT", body: JSON.stringify({ app: { images: { allow_shell_keys: on } } }) }); reload(); }
    catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="mt-4 border-t border-line pt-4">
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-0.5 accent-sea" checked={data.allow_shell_keys} onChange={(e) => set(e.target.checked)} />
        <span>Use keys exported in my shell for image providers
          <span className="block text-xs text-ink-muted">
            {from.length ? `From your shell now: ${from.map((p) => `${p.shell_key} (${p.label})`).join(", ")}.` : "No image key comes from your shell right now."}
            {" "}Off by default; turn it on when the key in your shell is one of your own accounts.
          </span>
        </span>
      </label>
      {err && <div className="mt-2"><Notice kind="error">{err}</Notice></div>}
    </div>
  );
}

type Where = { kind: "this_machine" | "own_network" | "hosted"; label: string; name?: string };
type PresetRouting = { slots: Record<string, Pick2 | null>; jobs: Record<string, JobSpec>; backup?: Pick2 | null };
type Preset = { id: string; label: string; note: string; routing: PresetRouting; where: (Where & { provider: string })[] };
type PresetsData = { presets: Preset[]; where: Record<string, Where>; backup: Pick2 | null };

/** Where a model sends your text, read from its server address: this machine, your own network, or a provider. */
function WhereLabel({ w }: { w?: Where }) {
  if (!w) return null;
  const cls = w.kind === "hosted" ? "bg-signal-wait/15 text-signal-wait-ink" : "bg-signal-live/10 text-signal-live";
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${cls}`}>{w.label}</span>;
}

function ModelPick({ id, spec, onChange, avail, providers, where }:
  { id: string; spec: { provider: string; model: string }; onChange: (s: { provider: string; model: string }) => void; avail: Available; providers: Record<string, string>; where?: Record<string, Where> }) {
  const list = avail[spec.provider]?.models || [];
  return (
    <span className="flex flex-wrap items-center gap-2">
      <select aria-label={`${id} provider`} value={spec.provider} onChange={(e) => onChange({ ...spec, provider: e.target.value })}
        className="rounded-md border border-line bg-white px-2 py-1 text-sm">
        {Object.entries(providers).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
      </select>
      <input aria-label={`${id} model`} list={`models-${spec.provider}`} value={spec.model} onChange={(e) => onChange({ ...spec, model: e.target.value })}
        className="w-72 rounded-md border border-line bg-white px-2 py-1 font-mono text-[13px]" placeholder="model name" />
      {avail[spec.provider]?.error && <span className="text-xs text-signal-wait-ink" title={avail[spec.provider].error || ""}>server not reachable</span>}
      {!avail[spec.provider]?.error && list.length > 0 && !list.includes(spec.model) && <span className="text-xs text-signal-wait-ink">not on that server</span>}
      <WhereLabel w={where?.[spec.provider]} />
    </span>
  );
}

type Pick2 = { provider: string; model: string; options?: Obj };
type JobSpec = { slot?: string; provider?: string; model?: string; options?: Obj; fallback?: unknown; no_backup?: boolean };
const SLOTS: [string, string][] = [["everyday", "Everyday: checks, short posts, replies"], ["strong", "Strong: long drafts, weekly analysis"],
  ["embeddings", "Embeddings: searching your archive by meaning"]];

function Routing({ models, onSaved, choices }: { models: Obj; onSaved: () => void; choices: Choices }) {
  const avail = useApi<Available>("/api/models/available");
  const pre = useApi<PresetsData>("/api/models/presets");
  const where = pre.data?.where || {};
  const src = { slots: (models.slots || {}) as unknown as Record<string, Pick2 | null>, jobs: (models.jobs || {}) as unknown as Record<string, JobSpec>,
    backup: ((models.backup as unknown) as Pick2 | undefined) || null };
  const [edit, setEdit] = useState(src);
  const [applied, setApplied] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  useEffect(() => { setEdit(JSON.parse(JSON.stringify(src))); setApplied(null); }, [models]); // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = JSON.stringify(edit) !== JSON.stringify(src);
  const providers = choices.provider || {};
  const first = Object.keys(providers)[0] || "ollama";
  const save = async () => {
    try {
      const slots = Object.fromEntries(Object.entries(edit.slots).map(([k, v]) => [k, v && v.model ? v : null]));
      const backup = edit.backup && edit.backup.model ? edit.backup : null;
      const r = await api<{ saved: string[] }>("/api/models", { method: "PUT", body: JSON.stringify({ models: { slots, jobs: edit.jobs, backup } }) });
      setMsg({ kind: "ok", text: `Saved to ${r.saved.join(", ")}, with a copy of the previous file.` }); onSaved(); pre.reload();
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  };
  const setSlot = (k: string, v: Pick2 | null) => setEdit((e) => ({ ...e, slots: { ...e.slots, [k]: v } }));
  const setJob = (k: string, v: JobSpec) => setEdit((e) => ({ ...e, jobs: { ...e.jobs, [k]: v } }));
  const fillPreset = (p: Preset) => {
    setEdit((e) => ({ slots: JSON.parse(JSON.stringify(p.routing.slots)), jobs: JSON.parse(JSON.stringify(p.routing.jobs)),
      backup: "backup" in p.routing ? (p.routing.backup ? JSON.parse(JSON.stringify(p.routing.backup)) : null) : e.backup }));
    setApplied(p.label); setMsg(null);
  };
  return (
    <>
      <section aria-label="Presets" className="mb-5">
        <h3 className="mb-1 text-sm font-semibold">Presets</h3>
        <p className="mb-2 max-w-[70ch] text-xs text-ink-muted">One click fills your models below. Nothing is saved until you press Save, and every model stays editable. The presets are in config/defaults.yaml under model_presets; add your own in your settings file.</p>
        {pre.error && <Notice kind="error">{pre.error}</Notice>}
        <ul className="grid gap-2 sm:grid-cols-2">
          {(pre.data?.presets || []).map((p) => (
            <li key={p.id} className="flex flex-col gap-2 rounded-md border border-line p-3">
              <span className="text-sm font-medium">{p.label}</span>
              {p.note && <span className="text-xs text-ink-muted">{p.note}</span>}
              <span className="flex flex-wrap gap-2">{p.where.map((w) => <span key={w.provider} className="flex items-center gap-1 text-xs text-ink-muted">{providers[w.provider] || w.provider}: <WhereLabel w={w} /></span>)}</span>
              <span><Button variant="quiet" onClick={() => fillPreset(p)}>Fill in {p.label}</Button></span>
            </li>
          ))}
        </ul>
        {applied && <div className="mt-2"><Notice>{applied} filled in. Check the models, then Save.</Notice></div>}
      </section>
      {Object.entries(avail.data || {}).map(([p, a]) => (
        <datalist key={p} id={`models-${p}`}>{a.models.map((m) => <option key={m} value={m} />)}</datalist>
      ))}
      <p className="mb-3 text-xs text-ink-muted">
        {avail.loading ? "Asking each server which models it has..." : Object.entries(avail.data || {})
          .map(([p, a]) => `${providers[p] || p}: ${a.error ? "not reachable" : `${a.models.length} models`}`).join("; ")}
      </p>
      <h3 className="mb-1 text-sm font-semibold">Your models</h3>
      <p className="mb-2 text-xs text-ink-muted">Choose these once; every job below uses one of them unless you give it its own model.</p>
      <ul className="mb-6 divide-y divide-line">
        {SLOTS.map(([k, label]) => {
          const v = edit.slots[k];
          return (
            <li key={k} className="grid gap-2 py-3 lg:grid-cols-[16rem_1fr]">
              <span className="text-sm font-medium">{label}</span>
              <span className="flex flex-wrap items-center gap-2">
                {v ? <>
                  <ModelPick id={k} spec={{ provider: v.provider, model: v.model }} avail={avail.data || {}} providers={providers} where={where}
                    onChange={(x) => setSlot(k, { ...v, ...x })} />
                  <button className="text-xs text-signal-fail hover:underline" onClick={() => setSlot(k, null)}>Clear</button>
                </> : <button className="text-sm text-sea hover:underline" onClick={() => setSlot(k, { provider: first, model: "" })}>Choose a model</button>}
              </span>
            </li>
          );
        })}
      </ul>
      <h3 className="mb-1 text-sm font-semibold">Jobs</h3>
      <ul className="divide-y divide-line">
        {Object.entries(edit.jobs).map(([job, s]) => {
          const mode = s.slot || "custom";
          return (
            <li key={job} className="grid gap-2 py-3 lg:grid-cols-[16rem_1fr]">
              <span className="text-sm font-medium">{human(job)}</span>
              <span className="flex flex-wrap items-center gap-2">
                <select aria-label={`${job} model`} value={mode} className="rounded-md border border-line bg-white px-2 py-1 text-sm"
                  onChange={(e) => setJob(job, e.target.value === "custom"
                    ? { provider: edit.slots.everyday?.provider || first, model: edit.slots.everyday?.model || "", options: s.options }
                    : { slot: e.target.value, options: s.options, fallback: s.fallback })}>
                  {SLOTS.map(([k]) => <option key={k} value={k}>{k[0].toUpperCase() + k.slice(1)} model</option>)}
                  <option value="custom">A model of its own</option>
                </select>
                {mode === "custom" && (
                  <ModelPick id={job} spec={{ provider: s.provider || first, model: s.model || "" }} avail={avail.data || {}} providers={providers} where={where}
                    onChange={(x) => setJob(job, { ...s, ...x })} />
                )}
                {mode !== "custom" && !edit.slots[mode]?.model && <span className="text-xs text-signal-wait-ink">that model is not chosen yet</span>}
                {edit.backup && (
                  <label className="flex items-center gap-1 text-xs text-ink-muted">
                    <input type="checkbox" className="accent-sea" checked={!s.no_backup}
                      onChange={(e) => { const n = { ...s }; if (e.target.checked) delete n.no_backup; else n.no_backup = true; setJob(job, n); }} />
                    use the backup
                  </label>
                )}
              </span>
            </li>
          );
        })}
      </ul>
      <section aria-label="Backup model" className="mt-4 rounded-md border border-line p-3">
        <h3 className="text-sm font-semibold">Backup for every job</h3>
        <p className="mb-2 text-xs text-ink-muted">Tried last, after a job&apos;s own model and its fallback, so work goes on when your main server is off. A job can opt out above.</p>
        {edit.backup ? (
          <span className="flex flex-wrap items-center gap-2">
            <ModelPick id="backup" spec={{ provider: edit.backup.provider, model: edit.backup.model }} avail={avail.data || {}} providers={providers} where={where}
              onChange={(x) => setEdit((e) => ({ ...e, backup: { ...(e.backup || {}), ...x } }))} />
            <button className="text-xs text-signal-fail hover:underline" onClick={() => setEdit((e) => ({ ...e, backup: null }))}>Remove the backup</button>
          </span>
        ) : (
          <button className="text-xs text-sea hover:underline" onClick={() => setEdit((e) => ({ ...e, backup: { provider: first, model: "" } }))}>Add a backup model</button>
        )}
      </section>
      <div className="mt-6 flex items-center gap-3 border-t border-line pt-4">
        <Button onClick={save} disabled={!dirty}>Save changes</Button>
        <Button variant="quiet" onClick={() => { setEdit(JSON.parse(JSON.stringify(src))); setApplied(null); }} disabled={!dirty}>Discard</Button>
      </div>
      {msg && <div className="mt-3"><Notice kind={msg.kind}>{msg.text}</Notice></div>}
    </>
  );
}


/* ---------- Settings > Platforms: one panel per platform, grouped by how it posts. Closed, a panel shows the platform,
   its method and how many of its API keys are set; open, it shows the method, its addresses, its API keys (save or
   clear each, secrets masked), the connection state where Studio can read it, and the rest folded under "More". ---------- */
const METHOD_LABEL: Record<string, string> = { api: "API", browser: "Your Chrome", manual: "By hand" };
const METHOD_ORDER = ["api", "browser", "manual"];
const GROUP_TITLE: Record<string, string> = { api: "Posted through the platform's API", browser: "Posted through your Chrome (experimental)", manual: "Posted by you" };
const isAddress = (k: string, v: Json) => (typeof v === "string" || v === null) && /(^|_)url$/.test(k);

function PlatformKeyRow({ name, label, secret, s, onSaved }: { name: string; label: string; secret: boolean; s?: Secret; onSaved: () => void }) {
  const [val, setVal] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = !!s?.set;
  async function save() {
    setBusy(true); setMsg(null);
    try { const r = await api<{ note?: string }>(`/api/secrets/${name}`, { method: "PUT", body: JSON.stringify({ value: val.trim() }) }); setVal(""); setMsg(r.note || "Saved."); onSaved(); }
    catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  }
  async function clear() {
    setBusy(true); setMsg(null);
    try { const r = await api<{ note?: string }>(`/api/secrets/${name}`, { method: "DELETE" }); setMsg(r.note || null); onSaved(); }
    catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <li className="grid grid-cols-1 items-center gap-1 py-2 sm:grid-cols-[14rem_1fr] sm:gap-4">
      <div>
        <span className="block text-sm text-ink-soft">{label}</span>
        <code className="text-xs text-ink-muted">{name}</code>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <span className={`w-36 shrink-0 truncate font-mono text-xs ${set ? "text-ink" : "text-ink-muted"}`}>{set ? (s?.masked || "set") : "not set"}</span>
        <input type={secret ? "password" : "text"} value={val} onChange={(e) => setVal(e.target.value)} autoComplete="off"
          placeholder={set ? "Paste a new value" : "Paste the value"} aria-label={`New value for ${label}`}
          className="min-w-0 flex-1 rounded-md border border-line px-2 py-1 text-sm" />
        <Button onClick={save} disabled={busy || !val.trim()}>Save</Button>
        {set && <Button variant="quiet" onClick={clear} disabled={busy}>Clear</Button>}
        {msg && <span className="basis-full text-xs text-ink-muted">{msg}</span>}
      </div>
    </li>
  );
}

function ConnectionState({ platform }: { platform: string }) {
  const [res, setRes] = useState<Record<string, Json> | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const call = STATUS_CALL[platform];
  if (!call) return null;
  const run = async () => { setErr(null); try { setRes(await api<Record<string, Json>>(call)); } catch (e) { setErr((e as Error).message); } };
  const who = res ? (res.channel || res.name || "") : "";
  return (
    <div className="mt-2 flex flex-wrap items-center gap-3">
      <Button variant="quiet" onClick={run}>Show connection</Button>
      <span className="text-xs text-ink-muted">Reads what Studio holds; nothing is posted. Connect or renew it on the Welcome page.</span>
      {res && <div className="basis-full"><Notice kind={res.connected ? "ok" : "info"}>
        {res.connected ? `Connected${who ? `: ${String(who)}` : ""}.` : res.has_app ? "The app keys are set; not connected yet." : "Not connected: set the app keys first."}
      </Notice></div>}
      {err && <div className="basis-full"><Notice kind="error">{err}</Notice></div>}
    </div>
  );
}

/** Facebook only: paste a token from Meta's Graph API Explorer and Studio saves the Page's lasting token. */
function LastingPageToken({ onSaved }: { onSaved: () => void }) {
  const [tok, setTok] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  async function go() {
    setBusy(true); setRes(null);
    try {
      const r = await api<{ page: string; instagram: string | null }>("/api/connect/facebook/token", { method: "POST", body: JSON.stringify({ token: tok.trim() }) });
      setTok(""); setRes({ kind: "ok", text: `Page token saved for ${r.page}. ${r.instagram || ""}` }); onSaved();
    } catch (e) { setRes({ kind: "error", text: (e as Error).message }); } finally { setBusy(false); }
  }
  return (
    <div className="mt-3 rounded-md border border-line bg-paper px-3 py-2">
      <p className="text-xs text-ink-muted">Lasting Page token: in Meta&apos;s Graph API Explorer pick your app, add pages_show_list,
        pages_read_engagement and pages_manage_posts (and instagram_basic, instagram_content_publish for Instagram), press
        Generate Access Token, copy it and paste it here. It is swapped for a token that does not expire; the pasted one is not kept.</p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <input type="password" value={tok} onChange={(e) => setTok(e.target.value)} autoComplete="off" aria-label="User token from the Graph API Explorer"
          placeholder="User token from the Graph API Explorer" className="min-w-0 flex-1 rounded-md border border-line px-2 py-1 text-sm" />
        <Button onClick={go} disabled={busy || !tok.trim()}>{busy ? "Saving..." : "Get the Page token"}</Button>
      </div>
      {res && <div className="mt-2"><Notice kind={res.kind}>{res.text}</Notice></div>}
    </div>
  );
}

// docs/tutorials/<name>.md for each platform with a connection ("How to connect" in its panel)
const TUTORIAL: Record<string, string> = { bluesky: "bluesky", mastodon: "mastodon", youtube: "youtube", vimeo: "vimeo",
  facebook: "facebook-page", instagram: "instagram", tiktok: "tiktok", linkedin: "linkedin", patreon: "patreon" };

type PatreonSummary = { connected: boolean; ok?: boolean; error?: string; next_step?: string;
  campaign?: { name: string; url: string; patron_count: number | null }; members_only?: number;
  posts?: { id: string; title: string | null; published_at: string | null; url: string | null; members_only: boolean }[] };

/** Patreon, read only: the campaign's member count and latest posts. Posts are made in Patreon's own editor. */
function PatreonPanel() {
  const [res, setRes] = useState<PatreonSummary | null>(null);
  const [busy, setBusy] = useState(false);
  const [rule, setRule] = useState<string | null>(null);
  async function load() {
    setBusy(true);
    try { setRes(await api<PatreonSummary>("/api/patreon/summary")); } catch (e) { setRes({ connected: false, error: (e as Error).message }); } finally { setBusy(false); }
  }
  async function install() {
    try {
      const r = await api<{ copied: string[]; skipped: string[] }>("/api/rules/install-pack", { method: "POST", body: JSON.stringify({ pack: "platforms" }) });
      setRule(r.copied.includes("platform-patreon.md") ? "Added platform-patreon.md to your rule files; edit it under Writing rules."
        : r.skipped.includes("platform-patreon.md") ? "You already have platform-patreon.md; it was left as it is." : "The platform rules are in place.");
    } catch (e) { setRule((e as Error).message); }
  }
  return (
    <div className="mt-4">
      <h4 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Patreon summary</h4>
      <p className="mt-1 max-w-[70ch] text-xs text-ink-muted">Patreon&apos;s API reads a campaign and its posts but cannot make a post, so posts stay by hand. With paid_pairs set (for example substack: patreon), a paid post shows an issue in Projects until its Patreon copy is planned.</p>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <Button variant="quiet" onClick={load} disabled={busy}>{busy ? "Reading..." : "Read the campaign"}</Button>
        <Button variant="quiet" onClick={install}>Add the rule file for Patreon posts</Button>
        {rule && <span className="text-xs text-ink-muted">{rule}</span>}
      </div>
      {res && !res.connected && <p className="mt-2 text-xs text-ink-muted">{res.error || `Not connected: ${res.next_step}`}</p>}
      {res && res.connected && res.ok === false && <div className="mt-2"><Notice kind="error">{res.error}</Notice></div>}
      {res?.ok && res.campaign && (
        <div className="mt-2 text-sm">
          <p>{res.campaign.name}: {res.campaign.patron_count ?? "?"} members. {res.members_only} of the last {res.posts?.length} posts are for members only.</p>
          <ul className="mt-1 list-disc pl-5 text-[13px]">
            {(res.posts || []).slice(0, 8).map((x) => <li key={x.id}>{x.url ? <a href={x.url} target="_blank" rel="noreferrer" className="text-sea hover:underline">{x.title || "Untitled"}</a> : x.title || "Untitled"}{x.published_at ? `, ${x.published_at.slice(0, 10)}` : ""}{x.members_only ? " (members)" : ""}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}

function PlatformPanel({ p, value, edits, onEdit, choices, secrets, onKeys, open, onToggle, moreOpen }:
  { p: string; value: Obj; edits: Record<string, Json>; onEdit: (path: string[], v: Json) => void; choices: Choices;
    secrets: Record<string, Secret>; onKeys: () => void; open: boolean; onToggle: () => void; moreOpen: boolean }) {
  const base = ["platforms", p];
  const method = String(`platforms.${p}.method` in edits ? edits[`platforms.${p}.method`] : value.method ?? "");
  const changed = Object.keys(edits).filter((e) => e.startsWith(`platforms.${p}.`)).length;
  const entries = Object.entries(value);
  const addresses = entries.filter(([k, v]) => isAddress(k, v));
  const rest = entries.filter(([k, v]) => k !== "method" && !isAddress(k, v));
  const keys = PLATFORM_KEYS[p];
  const nSet = keys ? keys.filter(([n]) => secrets[n]?.set).length : 0;
  const panelId = `platform-${p}`;
  return (
    <li className="rounded-md border border-line bg-white">
      <button type="button" onClick={onToggle} aria-expanded={open} aria-controls={panelId}
        className="flex w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-paper">
        <PlatformLogo platform={p} size={22} />
        <span className="flex-1 text-sm font-medium text-ink">{platformName(p)}</span>
        {changed > 0 && <span className="rounded bg-signal-wait-tint px-1.5 py-0.5 text-xs text-signal-wait-ink">{changed} unsaved</span>}
        {keys && (
          <span className={`rounded px-1.5 py-0.5 text-xs ${nSet === keys.length ? "bg-sea-tint text-sea" : "bg-paper text-ink-muted"}`}>
            {nSet} of {keys.length} keys
          </span>
        )}
        <span className="rounded border border-line px-1.5 py-0.5 text-xs text-ink-soft">{METHOD_LABEL[method] || method || "not set"}</span>
        <span aria-hidden className={`text-ink-muted transition-transform ${open ? "rotate-90" : ""}`}>&#9656;</span>
      </button>
      {open && (
        <div id={panelId} className="border-t border-line px-4 pb-4 pt-2">
          {"method" in value && <Field path={[...base, "method"]} value={value.method} edits={edits} onEdit={onEdit} choices={choices} />}
          {addresses.length > 0 && (
            <div className="mt-3">
              <h4 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Addresses</h4>
              {addresses.map(([k, v]) => <Field key={k} path={[...base, k]} value={v} edits={edits} onEdit={onEdit} choices={choices} />)}
            </div>
          )}
          {keys && (
            <div className="mt-4">
              <h4 className="flex items-baseline gap-3 text-xs font-semibold uppercase tracking-wide text-ink-muted">API keys
                {TUTORIAL[p] && <span className="normal-case tracking-normal"><HowToConnect name={TUTORIAL[p]} /></span>}</h4>
              {method !== "api" && <p className="mt-1 text-xs text-ink-muted">Used only when this platform posts through its API.</p>}
              <ul className="divide-y divide-line">
                {keys.map(([n, label, secret]) => <PlatformKeyRow key={n} name={n} label={label} secret={secret} s={secrets[n]} onSaved={onKeys} />)}
              </ul>
              <ConnectionState platform={p} />
              {p === "facebook" && <LastingPageToken onSaved={onKeys} />}
            </div>
          )}
          {!keys && TUTORIAL[p] && <p className="mt-3"><HowToConnect name={TUTORIAL[p]} /></p>}
          {p === "patreon" && <PatreonPanel />}
          {rest.length > 0 && (
            <details className="mt-4" open={moreOpen || undefined}>
              <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-ink-muted">More: account, limits, formats, page parts</summary>
              {rest.map(([k, v]) => <Field key={k} path={[...base, k]} value={v} edits={edits} onEdit={onEdit} choices={choices} />)}
            </details>
          )}
        </div>
      )}
    </li>
  );
}

function PlatformsPanel({ platforms, edits, onEdit, choices, goTo }:
  { platforms: Obj; edits: Record<string, Json>; onEdit: (path: string[], v: Json) => void; choices: Choices; goTo: string | null }) {
  const sec = useApi<Secret[]>("/api/secrets");
  const secrets = useMemo(() => Object.fromEntries((sec.data || []).map((x) => [x.name, x])), [sec.data]);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [q, setQ] = useState("");
  // a search pick inside a platform opens that platform (and "More" when the setting lives there) in the same render
  const parts = goTo && goTo.startsWith("platforms.") ? goTo.split(".") : [];
  const target = parts[1] || null;
  const targetMore = parts.length > 2 && parts[2] !== "method" && !/(^|_)url$/.test(parts[2]);
  useEffect(() => { if (target) setOpen((o) => new Set(o).add(target)); }, [target]);
  const names = Object.keys(platforms).filter((p) => !q || platformName(p).toLowerCase().includes(q.toLowerCase()) || p.includes(q.toLowerCase()));
  const methodOf = (p: string) => String((platforms[p] as Obj)?.method ?? "");
  const groups = METHOD_ORDER.map((m) => ({ m, list: names.filter((p) => methodOf(p) === m) }))
    .concat([{ m: "other", list: names.filter((p) => !METHOD_ORDER.includes(methodOf(p))) }]);
  const toggle = (p: string) => setOpen((o) => { const n = new Set(o); if (n.has(p)) n.delete(p); else n.add(p); return n; });
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a platform" aria-label="Find a platform"
          className="w-56 rounded-md border border-line px-3 py-1.5 text-sm" />
        <Button variant="quiet" onClick={() => setOpen(new Set(names))}>Open all</Button>
        <Button variant="quiet" onClick={() => setOpen(new Set())}>Close all</Button>
      </div>
      {sec.error && <Notice kind="error">{sec.error}</Notice>}
      {groups.filter((g) => g.list.length).map((g) => (
        <section key={g.m} className="mb-5">
          <h3 className="mb-2 text-sm font-semibold text-ink">{GROUP_TITLE[g.m] || "Other"}</h3>
          <ul className="flex flex-col gap-2">
            {g.list.map((p) => (
              <PlatformPanel key={p} p={p} value={(platforms[p] as Obj) || {}} edits={edits} onEdit={onEdit} choices={choices}
                secrets={secrets} onKeys={sec.reload} open={open.has(p) || target === p} onToggle={() => toggle(p)}
                moreOpen={target === p && targetMore} />
            ))}
          </ul>
        </section>
      ))}
      {names.length === 0 && <p className="text-sm text-ink-muted">No platform matches.</p>}
    </div>
  );
}

/** Settings > Folder and storage: a bucket or another folder behind the workspace (off until named and turned on). */
function RemoteStoragePanel({ onUsed }: { onUsed: () => void }) {
  const st = useApi<StorageStatus>("/api/storage/status");
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "error" | "info"; text: string } | null>(null);
  const s = st.data;
  if (!s) return null;
  const run = async (what: string, f: () => Promise<string>) => {
    setBusy(what); setMsg(null);
    try { setMsg({ kind: "ok", text: await f() }); st.reload(); } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); } finally { setBusy(null); }
  };
  return (
    <section aria-label="Remote workspace" className="mb-5 rounded-md border border-line p-3">
      <h3 className="text-sm font-semibold text-ink">Workspace in a bucket or another folder</h3>
      {!s.configured ? (
        <p className="mt-1 text-xs text-ink-muted">{s.why} Fill in Remote storage below, put the keys{s.key_names.length ? ` (${s.key_names.join(", ")})` : ""} under Keys, then Save. <HowToConnect name="s3-and-spaces" /></p>
      ) : (
        <>
          <p className="mt-1 text-xs text-ink-muted">
            {s.label}: {s.last_pull ? `last pulled ${new Date(s.last_pull).toLocaleString()}, ${s.files} files` : "not pulled yet"}. The pulled copy is in {s.cache_dir}.
            {s.active ? " Files works on it now; each file there has Save locally and Update live." : " Files does not work on it yet."}
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            <Button variant="quiet" disabled={!!busy} onClick={() => run("check", async () => {
              const r = await api<{ ok: boolean; error?: string; sample?: string[] }>("/api/storage/check", { method: "POST" });
              if (!r.ok) throw new Error(r.error || "not reachable");
              return `Reached ${s.label}. ${r.sample?.length ? `First files: ${r.sample.join(", ")}` : "It is empty."}`;
            })}>{busy === "check" ? "Checking" : "Check connection"}</Button>
            <Button disabled={!!busy} onClick={() => run("pull", async () => {
              const r = await api<{ pulled_count: number; unchanged: number; kept_local: string[]; too_large: string[] }>("/api/storage/pull", { method: "POST" });
              return `Pulled ${r.pulled_count} files, ${r.unchanged} unchanged.${r.kept_local.length ? ` Kept your local changes to ${r.kept_local.length}: ${r.kept_local.slice(0, 5).join(", ")}.` : ""}${r.too_large.length ? ` ${r.too_large.length} too large to pull.` : ""}`;
            })}>{busy === "pull" ? "Pulling" : "Pull content and images"}</Button>
            {!s.active && <Button variant="quiet" disabled={!!busy} onClick={() => run("use", async () => {
              await api("/api/settings", { method: "PUT", body: JSON.stringify({ app: { workspace: { root: s.cache_dir } } }) });
              onUsed(); return `Files now works on ${s.cache_dir}. Your previous settings file was kept as a backup.`;
            })}>Work on the pulled copy</Button>}
          </div>
          <p className="mt-2 text-xs text-ink-muted">Nothing is deleted in the remote. Update live never changes a post that is already live on a platform, only the stored copy.</p>
        </>
      )}
      {msg && <div className="mt-2"><Notice kind={msg.kind}>{msg.text}</Notice></div>}
    </section>
  );
}

export default function SettingsPage() {
  const { data, error, reload } = useApi<Settings>("/api/settings");
  const ch = useApi<{ choices: Choices }>("/api/settings/choices");
  const choices = ch.data?.choices || {};
  const [tab, setTab] = useState("keys");
  // ?tab=rules (and the old /studio/rules link) opens a section directly
  useEffect(() => {
    const want = new URLSearchParams(window.location.search).get("tab");
    if (want && TABS.some((x) => x.id === want)) setTab(want);
  }, []);
  const [edits, setEdits] = useState<Record<string, Json>>({});
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const t = TABS.find((x) => x.id === tab)!;
  const source: Obj = useMemo(() => {
    if (!data) return {};
    if (t.scope === "workspace") return data.workspace;
    if (t.scope === "models" || t.scope === "keys" || t.scope === "rules") return {};
    return Object.fromEntries((t.keys || []).map((k) => [k, data.app[k]]).filter(([, v]) => v !== undefined));
  }, [data, t]);

  async function save() {
    const patch: Obj = {};
    Object.entries(edits).forEach(([p, v]) => setPath(patch, p.split("."), v));
    try {
      const r = await api<{ saved: string[] }>("/api/settings", { method: "PUT", body: JSON.stringify({ [t.scope]: patch }) });
      setMsg({ kind: "ok", text: `Saved to ${r.saved.join(" and ")}. The previous file was kept as a backup.` });
      setEdits({}); reload();
      return true;
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); return false; }
  }

  const n = Object.keys(edits).length;
  const [leaving, setLeaving] = useState<string | null>(null); // a section picked while changes are unsaved
  const [q, setQ] = useState("");
  const [goTo, setGoTo] = useState<string | null>(null);

  // Every setting, with its section, so one can be found by name or path.
  const index = useMemo(() => {
    if (!data) return [] as { tab: string; label: string; path: string }[];
    const out: { tab: string; label: string; path: string }[] = [];
    const walk = (tabId: string, label: string, o: Json, path: string[]) => {
      if (isObj(o) && !isSecret(o)) Object.entries(o).forEach(([k, v]) => walk(tabId, label, v, [...path, k]));
      else out.push({ tab: tabId, label, path: path.join(".") });
    };
    TABS.forEach((x) => {
      if (x.scope === "workspace") walk(x.id, x.label, data.workspace, []);
      else if (x.scope === "app") (x.keys || []).forEach((k) => data.app[k] !== undefined && walk(x.id, x.label, data.app[k], [k]));
    });
    return out;
  }, [data]);
  const found = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return [];
    return index.filter((x) => words.every((w) => x.path.toLowerCase().replace(/_/g, " ").includes(w) || x.path.toLowerCase().includes(w))).slice(0, 30);
  }, [q, index]);

  const switchTo = (id: string, target?: string) => {
    if (id !== tab && n) { setLeaving(id); setGoTo(target || null); return; }
    setTab(id); setMsg(null); setGoTo(target || null);
  };
  // after a search pick, bring the field into view and mark it for a moment
  useEffect(() => {
    if (!goTo) return;
    const el = document.querySelector<HTMLElement>(`[data-setting="${CSS.escape(goTo)}"]`);
    if (!el) return;
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    el.classList.add("bg-sea-tint");
    el.querySelector<HTMLElement>("input,select,button")?.focus({ preventScroll: true });
    const t2 = setTimeout(() => el.classList.remove("bg-sea-tint"), 1800);
    setGoTo(null);
    return () => clearTimeout(t2);
  }, [goTo, tab, source]);
  const [exporting, setExporting] = useState(false);
  const [exported, setExported] = useState<string | null>(null);
  const exportLedger = async () => {
    setExporting(true); setExported(null);
    try { const r = await api<{ rows: number; folder: string }>("/api/ledger/export", { method: "POST" }); setExported(`${r.rows} records written as CSV to ${r.folder}.`); }
    catch (e) { setExported((e as Error).message); } finally { setExporting(false); }
  };
  return (
    <>
      <PageHeader title="Settings" lead="Every value Studio uses lives in your settings files. Change it here and it is saved there, with a backup.">
        <Button variant="quiet" disabled={exporting} onClick={exportLedger}>{exporting ? "Writing" : "Export records as CSV"}</Button>
      </PageHeader>
      {exported && <Notice>{exported}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      <div className="grid gap-8 md:grid-cols-[13rem_1fr]">
        <nav aria-label="Settings sections" className="flex flex-col gap-0.5">
          <div className="relative mb-3">
            <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a setting"
              aria-label="Find a setting" className="w-full rounded-md border border-line bg-white px-3 py-1.5 text-sm" />
            {q && (
              <ul className="absolute left-0 right-0 top-full z-20 mt-1 max-h-80 overflow-y-auto rounded-md border border-line bg-white py-1 shadow-lg md:w-[26rem]">
                {found.length === 0 && <li className="px-3 py-2 text-sm text-ink-muted">No setting matches. Keys are under Keys, models under Model per job.</li>}
                {found.map((x) => (
                  <li key={x.tab + x.path}>
                    <button onClick={() => { setQ(""); switchTo(x.tab, x.path); }} className="block w-full px-3 py-1.5 text-left hover:bg-paper">
                      <span className="block text-sm text-ink">{human(x.path.split(".").pop() || x.path)}</span>
                      <span className="block truncate text-xs text-ink-muted">{x.label}, {x.path}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          {TABS.map((x) => (
            <button key={x.id} onClick={() => switchTo(x.id)}
              aria-current={tab === x.id ? "page" : undefined}
              className={`rounded-md px-3 py-1.5 text-left text-sm ${tab === x.id ? "bg-white font-medium text-ink shadow-[inset_2px_0_0_#0E7470]" : "text-ink-soft hover:text-ink"}`}>{x.label}</button>
          ))}
          {data && <p className="mt-4 px-3 text-xs text-ink-muted">Your file: {data.files.local}</p>}
        </nav>
        <section className="min-w-0 rounded-lg border border-line bg-white p-5">
          {leaving && (
            <div role="alertdialog" aria-label="Unsaved changes" className="mb-4 flex flex-wrap items-center gap-3 rounded-md border border-signal-wait/50 bg-signal-wait-tint px-3 py-2 text-sm">
              <span className="text-signal-wait-ink">{n} unsaved change{n > 1 ? "s" : ""} in {t.label}.</span>
              <Button onClick={async () => { const to = leaving; setLeaving(null); if (await save()) setTab(to); }}>Save and go on</Button>
              <Button variant="quiet" onClick={() => { const to = leaving; setLeaving(null); setEdits({}); setTab(to); setMsg(null); }}>Discard them</Button>
              <Button variant="quiet" onClick={() => { setLeaving(null); setGoTo(null); }}>Stay here</Button>
            </div>
          )}
          <p className="mb-2 max-w-[68ch] text-sm text-ink-muted">{t.help}</p>
          {t.scope === "keys" && <Keys />}
          {t.scope === "rules" && <RulesEditor />}
          {t.scope === "models" && data && <Routing models={data.models} onSaved={reload} choices={choices} />}
          {(t.scope === "app" || t.scope === "workspace") && (
            <>
              {t.id === "folder" && <RemoteStoragePanel onUsed={reload} />}
              {t.id === "platforms" && isObj(source.platforms ?? null) ? (
                <PlatformsPanel platforms={source.platforms as Obj} edits={edits} choices={choices} goTo={goTo}
                  onEdit={(p, val) => setEdits((e) => ({ ...e, [p.join(".")]: val }))} />
              ) : Object.entries(source).map(([k, v]) => (
                <Field key={k} path={[k]} value={v} edits={edits} choices={choices}
                  onEdit={(p, val) => setEdits((e) => ({ ...e, [p.join(".")]: val }))} />
              ))}
              <div className={`mt-6 flex items-center gap-3 border-t border-line pt-4 ${n ? "sticky bottom-0 -mx-5 -mb-5 rounded-b-lg bg-white px-5 pb-4 shadow-[0_-6px_12px_-10px_rgba(19,36,58,0.35)]" : ""}`}>
                <Button onClick={save} disabled={!n}>Save changes</Button>
                <Button variant="quiet" onClick={() => setEdits({})} disabled={!n}>Discard</Button>
                <span className="text-xs text-ink-muted">{n ? `${n} unsaved change${n > 1 ? "s" : ""}` : "No changes"}</span>
              </div>
              {msg && <div className="mt-3"><Notice kind={msg.kind}>{msg.text}</Notice></div>}
            </>
          )}
        </section>
      </div>
    </>
  );
}
