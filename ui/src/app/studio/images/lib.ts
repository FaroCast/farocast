// Types and small helpers for Studio > Images. The API answers with paths relative to the Studio API
// (/api/files/raw?..., /api/images/...); `abs` turns them into full addresses.
import { API_BASE } from "@/studio/api";
import { platformName } from "@/studio/ui";

export const abs = (rel: string) => (rel.startsWith("data:") || /^https?:/.test(rel) ? rel : `${API_BASE}${rel}`);

export type DestKind = "project" | "shared" | "unfiled";
export type Dest = { kind: DestKind; project?: string | null; platform?: string | null };

export type PlatformFolder = { folder: string; platform: string; exists: boolean; images: boolean };
export type DestProject = { slug: string; title: string; dir: string; parent: string | null; platforms: PlatformFolder[]; shared: string };
export type Destinations = { projects: DestProject[]; folder: string; shared_dir: string; unfiled_dir: string; number_width: number };

export type Saved = {
  path: string; where: "workspace" | "unfiled"; name?: string; src: string; thumb: string; label: string;
  sidecar: string; kind: string; project: string | null; platform: string;
};

export type Provider = { id: string; label: string; ready: boolean; why: string; shell_key: string | null; models: string[]; default_model: string | null;
  max_count: number; browser: boolean; note: string | null; experimental?: boolean };
export type Source = { id: string; label: string; browser: boolean; ready: boolean; note: string | null; default: boolean };
export type ProvidersResp = { providers: Provider[]; allow_shell_keys: boolean; default_provider: string; sizes: { id: string; label: string }[];
  default_size: string; sources: Source[] };

export type JobResult = { name: string; index: number; width: number; height: number; bytes: number; src: string; note?: string | null };
export type Job = { id: string; status: "queued" | "running" | "done" | "failed"; provider: string; provider_label: string;
  model: string; size: string; count: number; prompt: string; created: string; results: JobResult[]; error: string | null };

export type Found = { id: string; source: string; source_label: string; title: string | null; image_url: string | null;
  thumb_url: string; page_url: string | null; author: string | null; author_url: string | null; licence: string | null;
  licence_url: string | null; licence_known: boolean; note?: string | null; provider: string | null;
  width: number | null; height: number | null; attribution: string | null };
export type SearchResp = { q: string; page: number; items: Found[]; errors: Record<string, string>; counts: Record<string, number> };

export type Provenance = Record<string, unknown> & { kind?: string };
export type CollectionItem = { path: string; name: string; where: "workspace" | "unfiled"; project: string | null;
  project_title: string | null; folder: string; platform: string; kind: SourceKind; bytes: number; modified: string;
  src: string; thumb: string; provenance: Provenance | null };
export type Facet = { label: string; count: number; platform?: string };
export type CollectionResp = { total: number; all: number; items: CollectionItem[];
  facets: { project: Record<string, Facet>; platform: Record<string, Facet>; source: Record<string, Facet> }; unfiled_dir: string };

export type SourceKind = "generated" | "found" | "uploaded" | "other";
export const KIND_LABEL: Record<string, string> = {
  generated: "Generated", found: "Found on the web", uploaded: "Uploaded", other: "No record",
};

/** A platform folder in words: medium -> Medium, twitter -> X, shared -> Shared assets. */
export function folderName(folder: string, platform?: string) {
  if (folder === "shared") return "Shared assets";
  if (folder === "unfiled") return "Unfiled";
  if (folder === "top folder") return "Top folder";
  const p = platform || folder;
  const name = platformName(p);
  return name === p ? folder.charAt(0).toUpperCase() + folder.slice(1) : name;
}

// ---------- the last destination used, remembered on this computer ----------
const LAST = "cf.images.lastDest";

export function lastDest(): Dest | null {
  try {
    const d = JSON.parse(localStorage.getItem(LAST) || "null");
    return d && ["project", "shared", "unfiled"].includes(d.kind) ? d : null;
  } catch { return null; }
}

export function rememberDest(d: Dest) {
  try { localStorage.setItem(LAST, JSON.stringify(d)); } catch { /* private mode: nothing to remember */ }
}

/** Where a destination writes, as the path the next file will get (NN is the next free number). */
export function previewPath(d: Dest, dests: Destinations | null, ext = "png", hint = "image") {
  const nn = "N".repeat(dests?.number_width || 2);
  if (d.kind === "unfiled") return `${dests?.unfiled_dir || "unfiled"}/${hint}-${nn}.${ext}`;
  const p = dests?.projects.find((x) => x.slug === d.project);
  if (!p) return "";
  if (d.kind === "shared") return `${p.shared}/${p.slug}-${nn}.${ext}`;
  if (!d.platform) return "";
  return `${p.dir}/${d.platform}/${dests?.folder || "images"}/${p.slug}-${nn}.${ext}`;
}

export function destLabel(d: Dest, dests: Destinations | null) {
  if (d.kind === "unfiled") return "the unfiled collection";
  const p = dests?.projects.find((x) => x.slug === d.project);
  const title = p?.title || d.project || "";
  if (d.kind === "shared") return `${title}, shared assets`;
  const f = p?.platforms.find((x) => x.folder === d.platform);
  return `${title}, ${folderName(d.platform || "", f?.platform)} images`;
}

export const bytesText = (n: number) => (n < 1024 ? `${n} B` : n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1)} MB`);
