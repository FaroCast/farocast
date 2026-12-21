"use client";

import { useEffect, useMemo, useState } from "react";
import { api } from "@/studio/api";
import { LogoMark } from "@/studio/Logo";
import { Button, Notice, WhereBadge } from "@/studio/ui";

// First run: five short steps, each saved on its own, so you can stop and come back. Everything here can be changed
// later in Settings.

type Local = { provider: string; label: string; base_url: string; found: boolean; models: string[]; ms?: number; error?: string };
type Hosted = { provider: string; label: string; key: string; key_set: boolean; everyday: string; strong: string };
type Probe = { local: Local[]; hosted: Hosted[] };
type Pick = { provider: string; model: string };
type Plat = {
  platform: string; label: string; can: string[]; enabled: boolean; method: string; methods: string[];
  consent: string | null; handle: string; base_url: string; terms?: string; api_note?: string;
  account_field?: string | null; account_id?: string;
};
// Video platforms by API: the account field kept in settings and the keys, as [env name, placeholder, secret?].
const VIDEO_API: Record<string, { field?: string; keys: [string, string, boolean][] }> = {
  youtube: { keys: [["YOUTUBE_CLIENT_ID", "OAuth client ID (Google Cloud, Desktop app)", false], ["YOUTUBE_CLIENT_SECRET", "OAuth client secret", true]] },
  vimeo: { keys: [["VIMEO_ACCESS_TOKEN", "Personal access token with the upload scope", true]] },
  facebook: { field: "Page ID", keys: [["FACEBOOK_PAGE_ACCESS_TOKEN", "Page access token (long-lived)", true]] },
  instagram: { field: "Instagram user ID (professional account)", keys: [["INSTAGRAM_ACCESS_TOKEN", "Token with instagram_content_publish", true]] },
  tiktok: { field: "TikTok handle", keys: [["TIKTOK_ACCESS_TOKEN", "Access token", true], ["TIKTOK_REFRESH_TOKEN", "Refresh token", true],
    ["TIKTOK_CLIENT_KEY", "Client key", false], ["TIKTOK_CLIENT_SECRET", "Client secret", true]] },
};
type Status = { completed: boolean; owner_name: string; workspace: { root: string; projects: number | null } };

const STEPS = ["Your writing", "Models", "Platforms", "Safety", "Notifications"] as const;
const METHOD: Record<string, string> = {
  manual: "Manual: Studio copies the text and opens the site, you press Post",
  api: "Official API: posts with your own token",
  browser: "Browser (experimental): drives your signed-in Chrome",
};

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="text-sm font-medium">{label}</span>
      {hint && <span className="mt-0.5 block text-xs text-ink-muted">{hint}</span>}
      <span className="mt-1.5 block">{children}</span>
    </label>
  );
}
const input = "w-full rounded-md border border-line bg-white px-3 py-2 text-sm focus:border-sea focus:outline-none";

function StepWorkspace({ status, onDone }: { status: Status | null; onDone: () => void }) {
  const [path, setPath] = useState(status?.workspace.root || "");
  const [name, setName] = useState(status?.owner_name || "");
  const [sample, setSample] = useState(!status?.workspace.root);
  const [res, setRes] = useState<{ projects: number; markdown_files: number; examples: string[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (sample && !path) setPath("~/Farocast/sample-workspace"); }, [sample, path]);
  const save = async () => {
    setErr(null);
    try {
      setRes(await api("/api/setup/workspace", { method: "POST", body: JSON.stringify({ path, sample, owner_name: name }) }));
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="space-y-5">
      <p className="text-[15px] text-ink-soft">Farocast works on a folder of Markdown files that stays yours: one folder per piece,
        one subfolder per platform. Nothing is uploaded anywhere.</p>
      <Field label="Your name" hint="Shown on approvals and in the activity log.">
        <input className={input} value={name} onChange={(e) => setName(e.target.value)} placeholder="Alex Writer" />
      </Field>
      <div className="grid gap-2 sm:grid-cols-2">
        {[{ v: true, t: "Start with the sample", d: "Three example pieces, so you can try everything before connecting an account." },
          { v: false, t: "Use my own folder", d: "A folder of Markdown you already keep, such as a blog repository." }].map((o) => (
          <button key={String(o.v)} onClick={() => { setSample(o.v); setPath(o.v ? "~/Farocast/sample-workspace" : ""); setRes(null); }}
            className={`rounded-lg border p-3 text-left ${sample === o.v ? "border-sea bg-sea-tint/60" : "border-line bg-white hover:border-ink-muted"}`}>
            <span className="block text-sm font-semibold">{o.t}</span><span className="mt-1 block text-xs text-ink-muted">{o.d}</span>
          </button>
        ))}
      </div>
      <Field label={sample ? "Copy the sample to" : "Folder"} hint={sample ? "A new, empty folder." : "Full path, for example ~/writing or /home/alex/blog."}>
        <input className={`${input} font-mono`} value={path} onChange={(e) => setPath(e.target.value)} />
      </Field>
      {err && <Notice kind="error">{err}</Notice>}
      {res && <Notice kind="ok">Found {res.projects} project{res.projects === 1 ? "" : "s"} and {res.markdown_files} Markdown files
        {res.examples.length > 0 && <>: {res.examples.join(", ")}</>}.</Notice>}
      <div className="flex gap-2">
        <Button onClick={save} disabled={!path}>{res ? "Save again" : sample ? "Copy the sample" : "Read this folder"}</Button>
        <Button variant="quiet" onClick={onDone} disabled={!res && !status?.workspace.root}>Next</Button>
      </div>
    </div>
  );
}

function StepModels({ onDone }: { onDone: () => void }) {
  const [probe, setProbe] = useState<Probe | null>(null);
  const [busy, setBusy] = useState(false);
  const [keyFor, setKeyFor] = useState<string | null>(null);
  const [key, setKey] = useState("");
  const [everyday, setEveryday] = useState<Pick | null>(null);
  const [strong, setStrong] = useState<Pick | null>(null);
  const [test, setTest] = useState<Record<string, { ok: boolean; reply?: string; error?: string; ms: number; where: string }>>({});
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [srv, setSrv] = useState<{ open: boolean; provider: string; url: string }>({ open: false, provider: "ollama", url: "" });
  const scan = async () => { setBusy(true); try { setProbe(await api<Probe>("/api/setup/probe")); } finally { setBusy(false); } };
  useEffect(() => { scan(); }, []);
  const options = useMemo(() => {
    const o: { value: string; label: string; local: boolean }[] = [];
    probe?.local.filter((l) => l.found).forEach((l) => l.models.forEach((m) => o.push({ value: `${l.provider}|${m}`, label: `${m} (${l.label})`, local: true })));
    probe?.hosted.filter((h) => h.key_set).forEach((h) => [h.everyday, h.strong].forEach((m) =>
      o.push({ value: `${h.provider}|${m}`, label: `${m} (${h.label})`, local: false })));
    return o.filter((x, i) => o.findIndex((y) => y.value === x.value) === i);
  }, [probe]);
  useEffect(() => {
    if (!everyday && options.length) { const [provider, model] = options[0].value.split("|"); setEveryday({ provider, model }); }
  }, [options, everyday]);
  const pick = (v: string): Pick | null => { if (!v) return null; const [provider, ...m] = v.split("|"); return { provider, model: m.join("|") }; };
  const val = (p: Pick | null) => (p ? `${p.provider}|${p.model}` : "");
  const runTest = async (p: Pick | null) => {
    if (!p) return;
    setTest((t) => ({ ...t, [val(p)]: { ok: false, ms: 0, where: "", reply: "Asking..." } }));
    const r = await api<{ ok: boolean; reply?: string; error?: string; ms: number; where: string }>("/api/setup/test", { method: "POST", body: JSON.stringify(p) });
    setTest((t) => ({ ...t, [val(p)]: r }));
  };
  const saveServer = async () => {
    try {
      await api("/api/setup/server", { method: "POST", body: JSON.stringify({ provider: srv.provider, base_url: srv.url }) });
      setSrv({ ...srv, open: false });
      await scan();
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  };
  const saveKey = async () => {
    if (!keyFor) return;
    try { await api("/api/setup/key", { method: "POST", body: JSON.stringify({ name: keyFor, value: key }) }); setKey(""); setKeyFor(null); scan(); }
    catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  };
  const save = async () => {
    try {
      await api("/api/setup/models", { method: "POST", body: JSON.stringify({ everyday, strong: strong || everyday }) });
      setMsg({ kind: "ok", text: "Saved. Every job uses these until you change one in Settings > Models." });
      onDone();
    } catch (e) { setMsg({ kind: "error", text: (e as Error).message }); }
  };
  const Sel = ({ label, hint, v, set }: { label: string; hint: string; v: Pick | null; set: (p: Pick | null) => void }) => {
    const t = v ? test[val(v)] : undefined;
    const o = options.find((x) => x.value === val(v));
    return (
      <Field label={label} hint={hint}>
        <span className="flex flex-wrap items-center gap-2">
          <select className={`${input} max-w-md`} value={val(v)} onChange={(e) => set(pick(e.target.value))}>
            <option value="">{options.length ? "Choose a model" : "No models found yet"}</option>
            {options.map((x) => <option key={x.value} value={x.value}>{x.label}</option>)}
          </select>
          {o && <WhereBadge where={o.local ? "local" : "remote"} />}
          <Button variant="quiet" onClick={() => runTest(v)} disabled={!v}>Test</Button>
        </span>
        {t && <span className={`mt-1.5 block text-xs ${t.ok ? "text-signal-live" : t.error ? "text-signal-fail" : "text-ink-muted"}`}>
          {t.ok ? `"${t.reply}" in ${(t.ms / 1000).toFixed(1)} s` : t.error || t.reply}</span>}
      </Field>
    );
  };
  return (
    <div className="space-y-5">
      <p className="text-[15px] text-ink-soft">Farocast uses a language model to check posts against your rules, draft replies and
        suggest ideas. A local model keeps every word on this computer; a hosted one is faster on a small laptop.</p>
      <div>
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-semibold">On this computer or your network</h3>
          <button className="text-xs text-sea hover:underline" onClick={scan} disabled={busy}>{busy ? "Looking..." : "Look again"}</button>
        </div>
        <ul className="divide-y divide-line rounded-lg border border-line bg-white">
          {(probe?.local || []).map((l) => (
            <li key={l.provider} className="flex items-center gap-3 px-3 py-2 text-sm">
              <span className={`h-2 w-2 rounded-full ${l.found ? "bg-signal-live" : "bg-ink-muted/30"}`} aria-hidden />
              <span className="w-36 font-medium">{l.label}</span>
              <span className="text-xs text-ink-muted">{l.found ? (l.models.length ? `${l.models.length} model${l.models.length === 1 ? "" : "s"} at ${l.base_url}` : `running at ${l.base_url}, no models yet`) : `not running on ${l.base_url}`}</span>
            </li>
          ))}
        </ul>
        {probe && !probe.local.some((l) => l.models.length) && (
          <p className="mt-2 text-xs text-ink-muted">
            {probe.local.some((l) => l.found) ? <>A server is running but has no models yet. With Ollama, run </>
              : <>No local server found. Install <a className="text-sea underline" href="https://ollama.com" target="_blank" rel="noreferrer">Ollama</a>, run </>}
            <code className="rounded bg-ink/[0.06] px-1">ollama pull qwen3:8b</code>, then press Look again. Or add a key below.</p>
        )}
        {!srv.open ? (
          <button className="mt-2 text-xs text-sea hover:underline" onClick={() => setSrv({ ...srv, open: true })}>
            My model server runs on another computer</button>
        ) : (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <select className={`${input} w-44`} value={srv.provider} onChange={(e) => setSrv({ ...srv, provider: e.target.value })}>
              {(probe?.local || []).map((l) => <option key={l.provider} value={l.provider}>{l.label}</option>)}
            </select>
            <input className={`${input} max-w-xs font-mono`} placeholder={srv.provider === "ollama" ? "http://gpu-box.lan:11434" : "http://gpu-box.lan:8000"}
              value={srv.url} onChange={(e) => setSrv({ ...srv, url: e.target.value })} />
            <Button onClick={saveServer} disabled={!srv.url}>Use this server</Button>
            <Button variant="quiet" onClick={() => setSrv({ ...srv, open: false })}>Cancel</Button>
            <span className="w-full text-xs text-ink-muted">A computer on your home or office network, or on your Tailscale network,
              still counts as local: your text does not go to a cloud provider.</span>
          </div>
        )}
      </div>
      <div>
        <h3 className="mb-2 text-sm font-semibold">Hosted providers <span className="font-normal text-ink-muted">(optional)</span></h3>
        <div className="flex flex-wrap gap-2">
          {(probe?.hosted || []).map((h) => (
            <button key={h.provider} onClick={() => setKeyFor(h.key)}
              className={`rounded-full border px-3 py-1 text-xs ${h.key_set ? "border-signal-live/40 bg-signal-live/5 text-signal-live" : "border-line bg-white hover:border-ink-muted"}`}>
              {h.label}{h.key_set ? " · key saved" : " · add key"}
            </button>
          ))}
        </div>
        {keyFor && (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <input type="password" autoComplete="off" className={`${input} max-w-sm font-mono`} placeholder={keyFor} value={key} onChange={(e) => setKey(e.target.value)} />
            <Button onClick={saveKey} disabled={!key}>Save key</Button>
            <Button variant="quiet" onClick={() => { setKeyFor(null); setKey(""); }}>Cancel</Button>
            <span className="w-full text-xs text-ink-muted">Kept in a file only you can read on this computer ($FAROCAST_HOME/secrets.env), never in the settings files.</span>
          </div>
        )}
      </div>
      <Sel label="Everyday model" hint="Checks, short posts, replies. Small and quick is right here." v={everyday} set={setEveryday} />
      <Sel label="Strong model" hint="Long drafts and the weekly analysis. Leave empty to use the everyday model." v={strong} set={setStrong} />
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      <div className="flex gap-2">
        <Button onClick={save} disabled={!everyday}>Save and continue</Button>
        <Button variant="quiet" onClick={onDone}>Skip for now</Button>
      </div>
    </div>
  );
}

function StepPlatforms({ onDone }: { onDone: () => void }) {
  const [data, setData] = useState<{ platforms: Plat[]; warning: string } | null>(null);
  const [edit, setEdit] = useState<Record<string, Plat & { accept_risk?: boolean }>>({});
  const [check, setCheck] = useState<Record<string, string>>({});
  const [secret, setSecret] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api<{ platforms: Plat[]; warning: string }>("/api/setup/platforms").then((d) => {
      setData(d); setEdit(Object.fromEntries(d.platforms.map((p) => [p.platform, { ...p }])));
    }).catch((e) => setErr(e.message));
  }, []);
  const set = (p: string, x: Partial<Plat & { accept_risk?: boolean }>) => setEdit((e) => ({ ...e, [p]: { ...e[p], ...x } }));
  const save = async (next = true) => {
    setErr(null);
    try {
      const body = Object.fromEntries(Object.values(edit).map((p) => [p.platform,
        { enabled: p.enabled, method: p.method, accept_risk: !!p.accept_risk, handle: p.handle, base_url: p.base_url,
          ...(p.account_field && !["bluesky", "mastodon"].includes(p.platform) ? { account_id: p.account_id || "" } : {}) }]));
      await api("/api/setup/platforms", { method: "POST", body: JSON.stringify(body) });
      for (const [k, v] of Object.entries(secret)) if (v) await api("/api/setup/key", { method: "POST", body: JSON.stringify({ name: k, value: v }) });
      setSecret({});
      if (next) onDone();
    } catch (e) { setErr((e as Error).message); }
  };
  const [li, setLi] = useState<{ connected: boolean; name: string | null; has_app: boolean; redirect_uri: string } | null>(null);
  useEffect(() => { api<typeof li>("/api/connect/linkedin/status").then(setLi).catch(() => {}); }, []);
  const connectLinkedIn = async () => {
    await save(false);
    try {
      const r = await api<{ url: string }>("/api/connect/linkedin/start", { method: "POST" });
      window.open(r.url, "_blank", "noopener");
      setCheck((c) => ({ ...c, linkedin: "Finish signing in on LinkedIn, then press Check the connection." }));
    } catch (e) { setErr((e as Error).message); }
  };
  const [yt, setYt] = useState<{ connected: boolean; channel: string | null; has_app: boolean; redirect_uri: string } | null>(null);
  useEffect(() => { api<typeof yt>("/api/connect/youtube/status").then(setYt).catch(() => {}); }, []);
  const connectYouTube = async () => {
    await save(false);
    try {
      const r = await api<{ url: string }>("/api/connect/youtube/start", { method: "POST" });
      window.open(r.url, "_blank", "noopener");
      setCheck((c) => ({ ...c, youtube: "Finish signing in with Google, then press Check the connection." }));
    } catch (e) { setErr((e as Error).message); }
  };
  const test = async (p: string) => {
    await save(false);
    const r = await api<{ ok: boolean; account?: string; error?: string }>(`/api/setup/platforms/${p}/check`, { method: "POST" });
    setCheck((c) => ({ ...c, [p]: r.ok ? `Signed in as ${r.account}. Nothing was posted.` : r.error || "failed" }));
  };
  if (!data) return err ? <Notice kind="error">{err}</Notice> : <p className="text-sm text-ink-muted">Loading...</p>;
  return (
    <div className="space-y-4">
      <p className="text-[15px] text-ink-soft">Turn on the places you publish. Bluesky and Mastodon post through their official APIs, and
        LinkedIn, YouTube, Vimeo, a Facebook Page, Instagram Reels and TikTok can too with your own keys.
        For the others Farocast prepares the post and you press Post yourself, unless you choose the experimental browser mode.</p>
      <ul className="space-y-2">
        {data.platforms.map((p0) => {
          const p = edit[p0.platform];
          if (!p) return null;
          const needRisk = p.enabled && p.method === "browser" && !p.consent;
          return (
            <li key={p.platform} className={`rounded-lg border bg-white p-3 ${p.enabled ? "border-sea/50" : "border-line"}`}>
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2 text-sm font-semibold">
                  <input type="checkbox" checked={p.enabled} onChange={(e) => set(p.platform, { enabled: e.target.checked })} className="h-4 w-4 accent-sea" />
                  {p.label}
                </label>
                {p.enabled && (
                  <select className="rounded-md border border-line bg-white px-2 py-1 text-xs" value={p.method} onChange={(e) => set(p.platform, { method: e.target.value })}>
                    {p.methods.map((m) => <option key={m} value={m}>{METHOD[m] || m}</option>)}
                  </select>
                )}
              </div>
              {p.enabled && p.method === "api" && (
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  {p.platform === "bluesky" && <>
                    <input className={input} placeholder="you.bsky.social" value={p.handle} onChange={(e) => set(p.platform, { handle: e.target.value })} />
                    <input type="password" autoComplete="off" className={input} placeholder="App password (bsky.app > Settings > App passwords)"
                      value={secret.BLUESKY_APP_PASSWORD || ""} onChange={(e) => setSecret((s) => ({ ...s, BLUESKY_APP_PASSWORD: e.target.value }))} />
                  </>}
                  {p.platform === "mastodon" && <>
                    <input className={input} placeholder="https://mastodon.social" value={p.base_url} onChange={(e) => set(p.platform, { base_url: e.target.value })} />
                    <input type="password" autoComplete="off" className={input} placeholder="Access token (Preferences > Development)"
                      value={secret.MASTODON_TOKEN || ""} onChange={(e) => setSecret((s) => ({ ...s, MASTODON_TOKEN: e.target.value }))} />
                  </>}
                  {p.platform === "linkedin" && <>
                    <p className="text-xs text-ink-soft sm:col-span-2">Needs your own LinkedIn developer app with the Share on LinkedIn and
                      Sign In with LinkedIn using OpenID Connect products. Add this Authorized redirect URL to it:{" "}
                      <code className="select-all">{li?.redirect_uri || "..."}</code>. Posts only; numbers and comments stay manual or browser.</p>
                    <input className={input} placeholder="Client ID" autoComplete="off"
                      value={secret.LINKEDIN_CLIENT_ID || ""} onChange={(e) => setSecret((s) => ({ ...s, LINKEDIN_CLIENT_ID: e.target.value }))} />
                    <input type="password" autoComplete="off" className={input} placeholder={li?.has_app ? "Client secret (saved)" : "Client secret"}
                      value={secret.LINKEDIN_CLIENT_SECRET || ""} onChange={(e) => setSecret((s) => ({ ...s, LINKEDIN_CLIENT_SECRET: e.target.value }))} />
                    <div className="flex items-center gap-2 sm:col-span-2">
                      <Button variant="quiet" onClick={connectLinkedIn}>{li?.connected ? "Connect again" : "Connect LinkedIn"}</Button>
                      <span className="text-xs text-ink-muted">{li?.connected ? `Connected as ${li.name || "you"}.` : "Opens LinkedIn's sign-in page in a new tab."}</span>
                    </div>
                  </>}
                  {VIDEO_API[p.platform] && <>
                    {p.api_note && <p className="text-xs text-ink-soft sm:col-span-2">{p.api_note} Setup: docs/platforms.md, &quot;Video hosts&quot;.</p>}
                    {VIDEO_API[p.platform].field && (
                      <input className={input} placeholder={VIDEO_API[p.platform].field} value={p.account_id || ""}
                        onChange={(e) => set(p.platform, { account_id: e.target.value })} />
                    )}
                    {VIDEO_API[p.platform].keys.map(([k, ph, hide]) => (
                      <input key={k} type={hide ? "password" : "text"} autoComplete="off" className={input} placeholder={ph}
                        value={secret[k] || ""} onChange={(e) => setSecret((s) => ({ ...s, [k]: e.target.value }))} />
                    ))}
                    {p.platform === "youtube" && (
                      <div className="flex items-center gap-2 sm:col-span-2">
                        <Button variant="quiet" onClick={connectYouTube}>{yt?.connected ? "Connect again" : "Connect YouTube"}</Button>
                        <span className="text-xs text-ink-muted">{yt?.connected ? `Connected as ${yt.channel || "your channel"}.` : "Opens Google's sign-in page in a new tab."}</span>
                      </div>
                    )}
                  </>}
                  <div className="flex items-center gap-2 sm:col-span-2">
                    <Button variant="quiet" onClick={() => test(p.platform)}>Check the connection</Button>
                    {check[p.platform] && <span className="text-xs text-ink-muted">{check[p.platform]}</span>}
                  </div>
                </div>
              )}
              {p.enabled && p.platform === "linkedin_page" && (
                <p className="mt-2 text-xs text-ink-soft">Add the page&apos;s address and its admin view in Settings &gt; Workspace, under
                  accounts, LinkedIn page. LinkedIn lets only approved partners post as a page through its API, so you post these
                  yourself. Approvals copies the text and opens the page for you.</p>
              )}
              {needRisk && (
                <div className="mt-3 rounded-md border border-signal-wait/40 bg-signal-wait/5 p-3 text-xs text-ink-soft">
                  <p>{data.warning}</p>
                  {p.terms && <p className="mt-1">Read <a className="text-sea underline" href={p.terms} target="_blank" rel="noreferrer">{p.label}&apos;s terms</a> before you decide.</p>}
                  <label className="mt-2 flex items-center gap-2 font-medium">
                    <input type="checkbox" checked={!!p.accept_risk} onChange={(e) => set(p.platform, { accept_risk: e.target.checked })} className="accent-sea" />
                    I understand the risk and want to use browser automation for {p.label}.
                  </label>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {err && <Notice kind="error">{err}</Notice>}
      <div className="flex gap-2"><Button onClick={() => save(true)}>Save and continue</Button></div>
    </div>
  );
}

function StepSafety({ onDone }: { onDone: () => void }) {
  const [quiet, setQuiet] = useState({ start: "22:00", end: "07:00", on: true });
  const [checks, setChecks] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const save = async () => {
    try {
      await api("/api/setup/safety", { method: "POST", body: JSON.stringify({
        quiet_start: quiet.on ? quiet.start : "", quiet_end: quiet.on ? quiet.end : "",
        metrics_hours: checks ? 12 : 0, audit_hours: checks ? 24 : 0 }) });
      onDone();
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="space-y-5">
      <ul className="space-y-2 text-sm text-ink-soft">
        <li className="flex gap-2"><span className="text-signal-live" aria-hidden>✓</span> Nothing goes live without your approval in the queue. This stays on.</li>
        <li className="flex gap-2"><span className="text-signal-live" aria-hidden>✓</span> Each post is checked against your writing rules before it can be approved.</li>
        <li className="flex gap-2"><span className="text-signal-live" aria-hidden>✓</span> Daily caps per platform (for example 2 LinkedIn posts a day). Change them in Settings.</li>
      </ul>
      <div className="rounded-lg border border-line bg-white p-3">
        <label className="flex items-center gap-2 text-sm font-medium">
          <input type="checkbox" checked={quiet.on} onChange={(e) => setQuiet({ ...quiet, on: e.target.checked })} className="accent-sea" /> Quiet hours
        </label>
        <p className="mt-1 text-xs text-ink-muted">No post goes out between these times; a post due then waits.</p>
        {quiet.on && (
          <div className="mt-2 flex items-center gap-2 text-sm">
            <input type="time" className={`${input} w-32`} value={quiet.start} onChange={(e) => setQuiet({ ...quiet, start: e.target.value })} /> to
            <input type="time" className={`${input} w-32`} value={quiet.end} onChange={(e) => setQuiet({ ...quiet, end: e.target.value })} />
          </div>
        )}
      </div>
      <div className="rounded-lg border border-line bg-white p-3">
        <label className="flex items-center gap-2 text-sm font-medium">
          <input type="checkbox" checked={checks} onChange={(e) => setChecks(e.target.checked)} className="accent-sea" /> Check numbers and comments on their own
        </label>
        <p className="mt-1 text-xs text-ink-muted">Twice a day, plus a daily check of your folder. Off by default because, for browser platforms,
          it opens your Chrome without you pressing anything. Each run is in Logs, and in a pop-up if it fails and desktop notifications are on.</p>
      </div>
      {err && <Notice kind="error">{err}</Notice>}
      <Button onClick={save}>Save and continue</Button>
    </div>
  );
}

function StepNotify({ onDone }: { onDone: () => void }) {
  const [desktop, setDesktop] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const test = async () => {
    await api("/api/setup/notifications", { method: "POST", body: JSON.stringify({ desktop }) });
    const r = await api<{ shown: boolean; note: string }>("/api/setup/notifications/test", { method: "POST" });
    setNote(r.shown ? "Sent. Did you see it?" : r.note);
  };
  const finish = async () => {
    await api("/api/setup/notifications", { method: "POST", body: JSON.stringify({ desktop }) });
    await api("/api/setup/finish", { method: "POST" });
    onDone();
  };
  return (
    <div className="space-y-5">
      <p className="text-[15px] text-ink-soft">Everything Farocast does is written to an activity log (Logs, or <code className="rounded bg-ink/[0.06] px-1">farocast activity -f</code>).
        The bell in Studio shows what needs you. Desktop pop-ups are off unless you turn them on; then they come only for
        warnings, errors and a post or reply going out.</p>
      <label className="flex items-center gap-2 text-sm font-medium">
        <input type="checkbox" checked={desktop} onChange={(e) => setDesktop(e.target.checked)} className="accent-sea" /> Desktop notifications
      </label>
      <div className="flex items-center gap-3">
        <Button variant="quiet" onClick={test} disabled={!desktop}>Send a test</Button>
        {note && <span className="text-xs text-ink-muted">{note}</span>}
      </div>
      <Button onClick={finish}>Finish and open Studio</Button>
    </div>
  );
}

export default function Welcome() {
  const [step, setStep] = useState(0);
  const [status, setStatus] = useState<Status | null>(null);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => { api<Status>("/api/setup/status").then(setStatus).catch(() => {}).finally(() => setLoaded(true)); }, []);
  const next = () => setStep((s) => Math.min(s + 1, STEPS.length - 1));
  return (
    <div className="mx-auto flex min-h-screen max-w-5xl flex-col px-5 py-10 md:flex-row md:gap-12">
      <aside className="mb-8 md:mb-0 md:w-56 md:shrink-0">
        <div className="flex items-center gap-2.5"><LogoMark size={36} /><span className="text-lg font-semibold tracking-tight">Farocast</span></div>
        <p className="mt-3 text-sm text-ink-muted">Set up in about five minutes. You can change all of it later in Settings.</p>
        <ol className="mt-6 space-y-1">
          {STEPS.map((s, i) => (
            <li key={s}>
              <button onClick={() => setStep(i)} aria-current={i === step ? "step" : undefined}
                className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm ${i === step ? "bg-sea-tint font-semibold text-sea-dark" : "text-ink-soft hover:bg-ink/[0.05]"}`}>
                <span className={`grid h-6 w-6 place-items-center rounded-full text-xs ${i < step ? "bg-sea text-white" : i === step ? "border-2 border-sea text-sea-dark" : "border border-line text-ink-muted"}`}>
                  {i < step ? "✓" : i + 1}</span>
                {s}
              </button>
            </li>
          ))}
        </ol>
        {status?.completed && <a href="/studio/" className="mt-6 block px-2.5 text-sm text-sea hover:underline">Back to Studio</a>}
      </aside>
      <main className="min-w-0 flex-1">
        <p className="text-xs font-medium uppercase tracking-wider text-ink-muted">Step {step + 1} of {STEPS.length}</p>
        <h1 className="mb-5 mt-1 text-[28px] font-semibold tracking-tight">{STEPS[step]}</h1>
        <div className="rounded-xl border border-line bg-white/60 p-5 md:p-7">
          {!loaded ? <p className="text-sm text-ink-muted">Loading...</p>
            : step === 0 ? <StepWorkspace status={status} onDone={next} />
            : step === 1 ? <StepModels onDone={next} />
            : step === 2 ? <StepPlatforms onDone={next} />
            : step === 3 ? <StepSafety onDone={next} />
            : <StepNotify onDone={() => window.location.assign("/studio/")} />}
        </div>
      </main>
    </div>
  );
}
