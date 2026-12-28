"use client";

import { useState } from "react";
import { api, API_BASE } from "@/studio/api";
import { Button, Notice, PageHeader, useApi } from "@/studio/ui";

type Task = { id: string; source: "template" | "mine"; name: string; task: string; note: string; template_only: boolean; placeholders: string[] };
type List = { tasks: Task[]; values: Record<string, string>; folder: string };
type Step = { step: number; field?: string; clicked?: string; reason?: string; ok?: boolean };
type Page = { ok?: boolean; url: string; error?: string; filled?: Step[]; refused?: Step[]; skipped?: Step[]; missing?: Step[]; final_buttons?: string[]; image?: string };
type Result = { name: string; pages: Page[] };

function PageReport({ p }: { p: Page }) {
  if (p.ok === false) return <Notice kind="error">{p.url}: {p.error}</Notice>;
  const line = (title: string, rows?: Step[]) => rows?.length ? (
    <div><span className="font-medium">{title}:</span> {rows.map((r) => `${r.field || r.clicked}${r.reason ? ` (${r.reason})` : ""}`).join("; ")}</div>) : null;
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-line p-3 text-sm">
      <div className="break-all font-medium">{p.url}</div>
      <div>{p.filled?.length || 0} filled. The tab is open in the Farocast group{p.final_buttons?.length ? `; press ${p.final_buttons.join(" or ")} yourself` : ""}.</div>
      {line("Left for you", p.refused)}
      {line("Needs a value", p.skipped)}
      {line("Not found on the page", p.missing)}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {p.image && <img src={`${API_BASE}${p.image}`} alt={`The form at ${p.url} after filling`} className="max-h-[480px] w-full rounded border border-line object-contain object-top" />}
    </div>
  );
}

function Card({ t, defaults }: { t: Task; defaults: Record<string, string> }) {
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(t.placeholders.map((k) => [k, defaults[k] || ""])));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<Result | null>(null);

  async function run() {
    setBusy(true); setErr(null); setRes(null);
    try { setRes(await api<Result>("/api/forms/run", { method: "POST", body: JSON.stringify({ id: t.id, values }) })); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <section className="flex flex-col gap-3 rounded-xl border border-line bg-white p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">{t.name}</h2>
        <span className="text-xs text-ink-muted">{t.source === "mine" ? "Your task" : t.template_only ? "Template only" : "Template"}, {t.task === "forms.open_pages" ? "opens pages" : "fills a form"}</span>
      </div>
      {t.note && <p className="text-sm text-ink-muted">{t.note}</p>}
      {t.placeholders.length > 0 && (
        <div className="grid gap-2 sm:grid-cols-2">
          {t.placeholders.map((k) => (
            <label key={k} className="text-sm">
              <span className="mb-1 block font-medium">{k.replace(/_/g, " ")}</span>
              <input value={values[k] || ""} onChange={(e) => setValues({ ...values, [k]: e.target.value })} autoComplete="off"
                className="w-full rounded-md border border-line px-2 py-1.5" />
            </label>
          ))}
        </div>
      )}
      <div>
        <Button disabled={busy || t.template_only} onClick={run}>{busy ? "Filling in the browser..." : t.task === "forms.open_pages" ? "Open and fill" : "Fill in the browser"}</Button>
      </div>
      {t.template_only && <Notice>This one stays a template. Copy it into your form-tasks folder and remove template_only to run it.</Notice>}
      {err && <Notice kind="error">{err}</Notice>}
      {res?.pages.map((p, i) => <PageReport key={i} p={p} />)}
    </section>
  );
}

export default function FormsPage() {
  const list = useApi<List>("/api/forms");
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Forms" lead="Farocast opens the page in its own tab group, fills every field it may, takes a screenshot and stops before the last button. It never types passwords, codes, card or bank numbers or keys, and never ticks a terms box." />
      {list.error && <Notice kind="error">{list.error}</Notice>}
      {list.data && <Notice>Your own form tasks go in {list.data.folder} (a YAML file each, shaped like the templates). Fields left empty here are skipped and listed.</Notice>}
      {list.data?.tasks.map((t) => <Card key={t.id} t={t} defaults={list.data!.values} />)}
    </div>
  );
}
