// Studio API client. The built UI is served by the API itself, so requests go to the same address. For UI work with
// live reload (npm run dev) set NEXT_PUBLIC_STUDIO_API to the API's address, e.g. http://127.0.0.1:8765.
export const API_BASE = process.env.NEXT_PUBLIC_STUDIO_API || "";

export class ApiError extends Error {}

// The API token (studio_api/security.py). Farocast opens Studio with #farocast-token=... in the address; the page keeps
// it in this browser's storage and takes it out of the address bar. Scripts read it with `farocast token` instead.
const TOKEN_KEY = "farocast-token";

export function apiToken(): string | null {
  if (typeof window === "undefined") return null;
  const m = window.location.hash.match(/(?:^#|&)farocast-token=([A-Za-z0-9_-]{20,})/);
  if (m) {
    window.localStorage.setItem(TOKEN_KEY, m[1]);
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }
  return window.localStorage.getItem(TOKEN_KEY);
}

/** Headers every Studio request carries: the token and the client name the audit log records. */
export function authHeaders(): Record<string, string> {
  const t = apiToken();
  return { "x-farocast-client": "studio", ...(t ? { "x-farocast-token": t } : {}) };
}

function askForToken(): boolean {
  if (typeof window === "undefined" || typeof window.prompt !== "function") return false;
  const t = (window.prompt("This browser is not signed in to Farocast yet. Paste the token that `farocast token` prints (or open Studio with `farocast open`).") || "").trim();
  if (!/^[A-Za-z0-9_-]{20,}$/.test(t)) return false;
  window.localStorage.setItem(TOKEN_KEY, t);
  return true;
}

export async function api<T = unknown>(path: string, init?: RequestInit, retried = false): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: init?.body instanceof FormData ? { ...authHeaders(), ...(init?.headers || {}) }
        : { "content-type": "application/json", ...authHeaders(), ...(init?.headers || {}) },
    });
  } catch {
    throw new ApiError(`Farocast is not answering${API_BASE ? ` at ${API_BASE}` : ""}. Start it with: farocast start`);
  }
  const body = await res.json().catch(() => null);
  if (res.status === 401 && body?.code === "token" && !retried && askForToken()) return api<T>(path, init, true);
  if (!res.ok) throw new ApiError((body && (body.detail || body.error)) || `Request failed (${res.status})`);
  return body as T;
}

export const mediaUrl = (path: string, thumb = false) =>
  `${API_BASE}/api/media/file/${path.split("/").map(encodeURIComponent).join("/")}${thumb ? "?thumb=true" : ""}`;

export type Health = {
  workspace: string | null;
  browser: { running: boolean; connected?: boolean; busy?: string | null; error?: string };
  models: Record<string, string>;
  counts: { topics: number; items: number; publications: number; waiting_approval: number };
  features?: Record<string, boolean>;
};

export type Topic = {
  slug: string; title: string; status: string; items: number; live: number; last_published: string | null;
  platforms: Record<string, { status: string; url: string | null }>;
};

export type Step = {
  name: string; status: "running" | "ok" | "failed" | "skipped"; ms?: number; detail?: string;
  started_at?: string; ended_at?: string; log?: { at: string; text: string }[]; data?: Record<string, unknown> & { screenshot?: string | null };
};

export type Run = {
  id: string; status: "running" | "ok" | "failed" | "stopped"; trigger: string; current_step: string | null;
  started_at: string; ended_at: string | null; error: string | null; steps: Step[];
  platform?: string; entry?: string; result?: Record<string, unknown> | null;
};

export type Entry = {
  id: string; platform: string; status: string; scheduled_for: string; approved_by: string | null;
  live_url: string | null; error: string | null; text: string | null; topic: string | null; general: boolean;
  method: string; group: string | null; run: Run | null; destination: Destination;
  override?: Override | null;
};

/** "Approve anyway": who overrode which check, when and why (kept while the text is unchanged). */
export type Override = { review: boolean; lint: boolean; by: string; at: string; reason: string; found: string | null };

export type LivePost = { id: string; platform: string; url: string; at: string; title: string | null; topic: string | null; path: string | null };

/** open_url: where you start the post by hand when that differs from url (a LinkedIn page's admin view). */
export type Destination = { label: string; url: string | null; open_url?: string | null };

export type Capabilities = {
  worker_running: boolean; day0: string[];
  /** publishing.day0_extra_posts: a post on `platform` linking to the `links_to` article or video, from `link_key`. */
  day0_extra?: { platform: string; links_to: string; link_key: string }[];
  platforms: Record<string, { method: string; enabled?: boolean; post: boolean; dry_run: boolean; char_limit?: number; link_length?: number; destination: Destination }>;
};

export const screenshotUrl = (runId: string, path: string) =>
  `${API_BASE}/api/runs/${runId}/screenshot?path=${encodeURIComponent(path)}`;

export type AuditRow = { at: string; actor: string; action: string; entity: string; entity_id?: string | null; note: string | null; after: unknown };

export type RuleFile = { name: string; title: string; applies_to: string[]; used_by: string[]; text: string; updated: string };
export type TopicFile = { path: string; platform: string; status: string; title: string; words: number; parts: number;
  preview: string; links: Record<string, string> };
export type Finding = { rule: string; message: string; severity: string };
export type DerivedPost = { text: string; fixed: number; findings: Finding[] };
export type DerivedImage = { needs: string; required: string; sizes: { use: string; width: number; height: number }[];
  type?: string; shows?: string; alt?: string; prompt?: string };
export type Derived = { label?: string; model?: string; link?: string | null; warning?: string | null; error?: string;
  posts?: DerivedPost[]; image?: DerivedImage };

export type Project = {
  slug: string; title: string; stage: string; folder?: boolean; has_outline: boolean;
  platforms: Record<string, { posts: number; live: number; urls: string[] }>;
  counts: { posts: number; live: number; research: number; images: number; videos: number; pdfs: number };
  first_date: string | null; last_date: string | null; issues: string[]; parent?: string | null; children?: string[];
  dir?: string;
};
export type LibraryResp = { projects: Project[]; audit: { at: string; projects: number; issues: number } | null };
export type LibPost = { path: string; file: string; platform: string; title: string; status: string; status_note: string;
  live: boolean; url: string | null; links: Record<string, string>; date: string | null; words: number;
  has_front_matter: boolean; pdfs: string[]; images: number; issues: string[]; notes: string[] };
export type ProjectDetail = Project & { posts: LibPost[]; outline: string | null; notes: string | null; want: string[];
  research: { path: string; kind: string; size: number; text: boolean }[];
  images: { path: string; where: string }[]; videos: { path: string; size: number }[] };
export const projectFileUrl = (slug: string, path: string, raw = false) =>
  `${API_BASE}/api/library/${slug}/file?path=${encodeURIComponent(path)}${raw ? "&raw=1" : ""}`;

// ---------- Files view ----------
export type FileEntry = {
  name: string; path: string; dir: boolean; size: number; modified: string;
  git?: string; changed?: number;
};
export type FileProject = { stage: string | null; title: string | null; live: number; posts: number };
export type FileRead = {
  path: string; name: string; size: number; mime: string; modified: string;
  kind: "text" | "image" | "pdf" | "binary" | "too_large"; text?: string; sha?: string; limit?: number;
};
export const fileRawUrl = (path: string, thumb = false) =>
  `${API_BASE}/api/files/raw?path=${encodeURIComponent(path)}${thumb ? "&thumb=true" : ""}`;
export const filesLink = (path: string) => `/studio/explorer?open=${encodeURIComponent(path)}`;
