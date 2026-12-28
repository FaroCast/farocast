"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { api, filesLink } from "@/studio/api";
import { Button, Notice, PageHeader, useApi } from "@/studio/ui";
import CollectionTab from "./CollectionTab";
import DestinationPicker from "./DestinationPicker";
import GenerateTab from "./GenerateTab";
import GifTab, { GifRequest } from "./GifTab";
import SearchTab from "./SearchTab";
import { CollectionItem, Dest, Destinations, destLabel, Found, Job, JobResult, lastDest, ProvidersResp, rememberDest, Saved } from "./lib";

const TABS = [
  { id: "generate", label: "Generate", hint: "Describe a picture and let Replicate, OpenAI, OpenRouter, or ChatGPT or Gemini (experimental) in your Chrome draw it." },
  { id: "search", label: "Search the web", hint: "Openly licensed images from Openverse and Wikimedia Commons, or Google Images through your Chrome." },
  { id: "collection", label: "Collection", hint: "Every image in your projects and in the unfiled collection, newest first." },
  { id: "gif", label: "Make a GIF", hint: "Put a few images or a short clip together as a GIF, sized for the platform it is for. Made on this computer." },
] as const;
type TabId = (typeof TABS)[number]["id"];

/** What is waiting for a destination: dropped files, a generated result, a search result or an unfiled image. */
type Pending =
  | { kind: "files"; files: File[] }
  | { kind: "generated"; job: Job; result: JobResult }
  | { kind: "found"; item: Found }
  | { kind: "file"; item: CollectionItem }
  | { kind: "gif"; req: GifRequest; what: string };

const IMAGE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"];

function Images() {
  const router = useRouter();
  const params = useSearchParams();
  const tab = (TABS.find((t) => t.id === params.get("tab"))?.id || "generate") as TabId;
  const dests = useApi<Destinations>("/api/images/destinations");
  const providers = useApi<ProvidersResp>("/api/images/providers");
  const [pending, setPending] = useState<Pending | null>(null);
  const [result, setResult] = useState<{ saved: Saved[]; failed: { name: string; error: string }[]; dest: Dest } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [version, setVersion] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  const setTab = (id: TabId) => router.replace(`/studio/images?tab=${id}`, { scroll: false });

  function takeFiles(list: FileList | null) {
    const files = Array.from(list || []);
    if (!files.length) return;
    const ok = files.filter((f) => IMAGE_TYPES.includes(f.type) || /\.(png|jpe?g|gif|webp)$/i.test(f.name));
    if (!ok.length) { setErr("Only PNG, JPEG, GIF and WebP images can be saved here."); return; }
    setErr(ok.length < files.length ? `${files.length - ok.length} file(s) skipped: not PNG, JPEG, GIF or WebP.` : null);
    setResult(null);
    setPending({ kind: "files", files: ok });
  }

  // Dropping a file anywhere on the page asks where it goes first.
  useEffect(() => {
    let depth = 0;
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types || []).includes("Files");
    const enter = (e: DragEvent) => { if (!hasFiles(e)) return; e.preventDefault(); depth++; setDragging(true); };
    const over = (e: DragEvent) => { if (hasFiles(e)) e.preventDefault(); };
    const leave = (e: DragEvent) => { if (!hasFiles(e)) return; depth = Math.max(0, depth - 1); if (!depth) setDragging(false); };
    const drop = (e: DragEvent) => { if (!hasFiles(e)) return; e.preventDefault(); depth = 0; setDragging(false); takeFiles(e.dataTransfer?.files || null); };
    window.addEventListener("dragenter", enter); window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave); window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter); window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave); window.removeEventListener("drop", drop);
    };
  }, []);

  async function save(dest: Dest) {
    if (!pending) return;
    let saved: Saved[] = [];
    let failed: { name: string; error: string }[] = [];
    if (pending.kind === "files") {
      const fd = new FormData();
      pending.files.forEach((f) => fd.append("files", f));
      fd.append("dest_kind", dest.kind);
      if (dest.project) fd.append("project", dest.project);
      if (dest.platform) fd.append("platform", dest.platform);
      const r = await api<{ saved: Saved[]; failed: { name: string; error: string }[] }>("/api/images/upload", { method: "POST", body: fd });
      saved = r.saved; failed = r.failed;
    } else if (pending.kind === "generated") {
      saved = [await api<Saved>("/api/images/save", { method: "POST", body: JSON.stringify({ job: pending.job.id, name: pending.result.name, dest }) })];
    } else if (pending.kind === "found") {
      saved = [await api<Saved>("/api/images/save", { method: "POST", body: JSON.stringify({ found: pending.item, dest }) })];
    } else if (pending.kind === "gif") {
      saved = [await api<Saved>("/api/images/gif", { method: "POST", body: JSON.stringify({ ...pending.req, dest }) })];
    } else {
      saved = [await api<Saved>("/api/images/file", { method: "POST", body: JSON.stringify({ name: pending.item.name, dest }) })];
    }
    rememberDest(dest);
    setResult({ saved, failed, dest });
    setPending(null);
    setVersion((v) => v + 1);
    if (pending.kind === "files" || pending.kind === "file") dests.reload();  // a new platform folder may exist now
  }

  const picker = pending && (() => {
    const what = pending.kind === "files" ? `${pending.files.length} file${pending.files.length > 1 ? "s" : ""}: ${pending.files.map((f) => f.name).join(", ")}`
      : pending.kind === "generated" ? `Generated by ${pending.job.provider_label}: ${pending.job.prompt}`
      : pending.kind === "found" ? `${pending.item.title || "Untitled"}, from ${pending.item.source_label}${pending.item.licence_known ? `, ${pending.item.licence}` : ", licence unknown"}`
      : pending.kind === "gif" ? pending.what
      : `${pending.item.name}, from the unfiled collection`;
    const hint = pending.kind === "files" ? pending.files[0].name.replace(/\.[^.]+$/, "") : pending.kind === "generated" ? pending.job.prompt
      : pending.kind === "found" ? pending.item.title || "image" : pending.kind === "gif" ? pending.req.hint : pending.item.name.replace(/\.[^.]+$/, "");
    const ext = pending.kind === "files" ? (pending.files[0].name.split(".").pop() || "png").toLowerCase().replace("jpeg", "jpg") : pending.kind === "file" ? pending.item.name.split(".").pop() : pending.kind === "gif" ? "gif" : "png";
    const slug = hint.toLowerCase().match(/[a-z0-9]+/g)?.slice(0, 6).join("-").slice(0, 60) || "image";
    return (
      <DestinationPicker title={pending.kind === "file" ? "File into a project" : pending.kind === "files" ? "Where should these images go?" : pending.kind === "gif" ? "Where should the GIF go?" : "Save image"}
        what={what} dests={dests.data} initial={lastDest()} hint={slug} ext={ext} allowUnfiled={pending.kind !== "file"}
        onSave={save} onCancel={() => setPending(null)} />
    );
  })();

  const current = TABS.find((t) => t.id === tab)!;
  return (
    <>
      <PageHeader title="Images" lead="Generate pictures, find openly licensed ones, and keep every image in the project it belongs to. Nothing is saved until you choose where it goes.">
        <Button variant="quiet" onClick={() => input.current?.click()}>Add images from this computer</Button>
        <input ref={input} type="file" multiple accept="image/png,image/jpeg,image/gif,image/webp" className="hidden" aria-hidden tabIndex={-1}
          onChange={(e) => { takeFiles(e.target.files); e.target.value = ""; }} />
      </PageHeader>

      {err && <div className="mb-4"><Notice kind="error">{err}</Notice></div>}
      {dests.error && <div className="mb-4"><Notice kind="error">{dests.error}</Notice></div>}
      {result && <SavedNotice result={result} dests={dests.data} onClose={() => setResult(null)} />}

      <div role="tablist" aria-label="Images" className="mt-2 flex gap-1 border-b border-line cf-noscroll overflow-x-auto sm:overflow-visible"
        onKeyDown={(e) => {
          const i = TABS.findIndex((t) => t.id === tab);
          const next = e.key === "ArrowRight" ? TABS[(i + 1) % TABS.length] : e.key === "ArrowLeft" ? TABS[(i + TABS.length - 1) % TABS.length] : null;
          if (next) { e.preventDefault(); setTab(next.id); tabRefs.current[next.id]?.focus(); }
        }}>
        {TABS.map((t) => (
          <button key={t.id} ref={(el) => { tabRefs.current[t.id] = el; }} role="tab" id={`tab-${t.id}`} aria-selected={tab === t.id} aria-controls={`panel-${t.id}`}
            tabIndex={tab === t.id ? 0 : -1} onClick={() => setTab(t.id)}
            className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-sm ${tab === t.id ? "border-sea font-medium text-ink" : "border-transparent text-ink-soft hover:text-ink"}`}>
            {t.label}
          </button>
        ))}
      </div>
      <p className="mb-5 mt-2 max-w-[70ch] text-sm text-ink-muted">{current.hint} Drop image files anywhere on this page to add them.</p>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {providers.error && tab !== "collection" && <div className="mb-4"><Notice kind="error">{providers.error}</Notice></div>}
        {tab === "generate" && <GenerateTab providers={providers.data} onProviders={providers.reload} onSave={(job, r) => { setResult(null); setPending({ kind: "generated", job, result: r }); }} />}
        {tab === "search" && <SearchTab providers={providers.data} onSave={(item) => { setResult(null); setPending({ kind: "found", item }); }} />}
        {tab === "gif" && <GifTab onMake={(req, what) => { setResult(null); setPending({ kind: "gif", req, what }); }} />}
        {tab === "collection" && <CollectionTab version={version} onFile={(item) => { setResult(null); setPending({ kind: "file", item }); }} />}
      </div>

      {picker}
      {dragging && (
        <div className="pointer-events-none fixed inset-0 z-40 flex items-center justify-center bg-sea/10 p-6" aria-hidden>
          <div className="rounded-xl border-2 border-dashed border-sea bg-white/95 px-10 py-8 text-center shadow-lg">
            <p className="text-[17px] font-semibold text-ink">Drop to add images</p>
            <p className="mt-1 text-sm text-ink-muted">You choose the project and folder next.</p>
          </div>
        </div>
      )}
    </>
  );
}

function SavedNotice({ result, dests, onClose }: {
  result: { saved: Saved[]; failed: { name: string; error: string }[]; dest: Dest }; dests: Destinations | null; onClose: () => void;
}) {
  const n = result.saved.length;
  return (
    // Fixed at the bottom of the window, so it is seen after saving from far down a list of results.
    <div role="status" className="fixed bottom-4 right-4 z-40 w-[min(560px,calc(100vw-2rem))] rounded-md border border-signal-live/40 bg-white px-4 py-3 text-sm text-ink shadow-lg">
      <div className="flex items-start justify-between gap-3">
        <p className="font-medium text-signal-live">
          {n ? `Saved ${n} image${n > 1 ? "s" : ""} to ${destLabel(result.dest, dests)}.` : "Nothing was saved."}
        </p>
        <button type="button" onClick={onClose} aria-label="Dismiss" className="text-[18px] leading-none text-ink-soft hover:text-ink">×</button>
      </div>
      <ul className="mt-1 grid gap-1">
        {result.saved.map((s) => (
          <li key={s.path} className="flex flex-wrap items-baseline gap-x-3">
            <code className="break-all font-mono text-[12px]">{s.path}</code>
            {s.where === "workspace"
              ? <Link href={filesLink(s.path)} className="text-[13px] text-sea-dark underline decoration-sea/30 underline-offset-2 hover:decoration-current">Open in Files</Link>
              : <span className="text-[12px] text-ink-muted">in the unfiled collection</span>}
          </li>
        ))}
      </ul>
      {n > 0 && <p className="mt-1 text-[12px] text-ink-muted">Each image has a provenance file next to it ({result.saved[0].sidecar}).</p>}
      {result.failed.map((f) => <p key={f.name} className="mt-1 text-[13px] text-signal-fail">{f.name}: {f.error}</p>)}
    </div>
  );
}

export default function ImagesPage() {
  return <Suspense fallback={<p className="p-6 text-sm text-ink-muted">Opening Images</p>}><Images /></Suspense>;
}
