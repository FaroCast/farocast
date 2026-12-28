"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { api, filesLink } from "@/studio/api";
import FilterMenu, { FilterValue, passes } from "@/studio/FilterMenu";
import { Icon } from "@/studio/icons";
import PlatformLogo, { PlatformTag } from "@/studio/PlatformLogo";
import { ago } from "@/studio/TopBar";
import { Button, fmtDate, Notice, PageHeader, platformName, useApi } from "@/studio/ui";

type Reply = { id: string; text: string; url: string | null; posted_at: string | null; direct: boolean };
type Post = { id: string; url: string; platform: string; title: string; text: string; published_at: string | null; path: string | null;
  topic: string | null; topic_title: string | null; numbers?: { impressions: number | null; reactions: number | null; comments: number | null; reposts: number | null; read_at: string } | null };
type Comment = {
  id: string; platform: string; external_id: string; url: string | null; author_name: string | null; author_url: string | null;
  text: string; posted_at: string | null; time_text: string | null; first_seen_at: string; status: string;
  reply_draft: string | null; reply_url: string | null; replied_at: string | null; owner_replies_on_post: number;
  post: Post | null; replies: Reply[];
};
type PlatformResult = { checked: number; opened: number; comments: number; new: number; failed: number; error?: string; path?: string; api_error?: string };
const VIA: Record<string, string> = { api: "by API", browser: "in your Chrome", public: "from its public page", manual: "not read (by hand)" };
type Status = { running: boolean; started: string | null; ended: string | null; result: Record<string, PlatformResult> | null;
  error: string | null; new: number; enabled: boolean };
type Finding = { rule: string; message: string; severity: string };
type DraftResp = { text: string; note?: string | null; model?: string; findings: Finding[]; limit: number };
type ReplyResp = { posted?: boolean; already_live?: boolean; url?: string | null; verified?: boolean; button_found?: boolean };

const STATUS_LABEL: Record<string, string> = { new: "New", seen: "Seen", replied: "Replied", flagged: "Flagged", ignored: "Ignored" };
const REPLY_PLATFORMS = ["x", "linkedin"];

function Avatar({ name, me = false, size = 36 }: { name: string; me?: boolean; size?: number }) {
  const ini = name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?";
  // a stable soft tint per name, so the same person looks the same everywhere
  const hue = Array.from(name).reduce((h, ch) => (h * 31 + ch.charCodeAt(0)) % 360, 7);
  return (
    <span aria-hidden className="grid shrink-0 place-items-center rounded-full font-semibold"
      style={{ width: size, height: size, fontSize: size * 0.38, background: me ? "#0E7470" : `hsl(${hue} 45% 90%)`, color: me ? "#fff" : `hsl(${hue} 40% 28%)` }}>
      {ini}
    </span>
  );
}

function PostText({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const clean = text.replace(/!\[[^\]]*\]\([^)]*\)\s*/g, "").trim();
  if (!clean) return null;
  const long = clean.length > 420 || clean.split("\n").length > 7;
  return (
    <div className="px-5 pb-3">
      <p className={`whitespace-pre-wrap text-[14.5px] leading-relaxed text-ink ${!open && long ? "line-clamp-6" : ""}`}>{clean}</p>
      {long && <button onClick={() => setOpen(!open)} className="mt-1 text-[13px] font-medium text-ink-muted hover:text-ink hover:underline">{open ? "See less" : "See more"}</button>}
    </div>
  );
}

function CommentRow({ c, me, onChange }: { c: Comment; me: string; onChange: (patch: Partial<Comment>) => void }) {
  const [draft, setDraft] = useState<string | null>(c.reply_draft);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [confirm, setConfirm] = useState(false);
  const canReply = REPLY_PLATFORMS.includes(c.platform) && !!c.url;
  const limit = c.platform === "x" ? 280 : 1250;
  const n = draft ? Array.from(draft).length : 0;

  const setStatus = async (status: string) => {
    setErr(null);
    try { await api(`/api/comments/${c.id}`, { method: "PATCH", body: JSON.stringify({ status }) }); onChange({ status }); }
    catch (e) { setErr((e as Error).message); }
  };
  const saveDraft = async () => {
    if (draft == null) return;
    try { await api(`/api/comments/${c.id}`, { method: "PATCH", body: JSON.stringify({ reply_draft: draft }) }); onChange({ reply_draft: draft }); }
    catch (e) { setErr((e as Error).message); }
  };
  const makeDraft = async () => {
    setBusy("draft"); setErr(null); setInfo(null);
    try {
      const r = await api<DraftResp>(`/api/comments/${c.id}/draft`, { method: "POST" });
      setDraft(r.text); setFindings(r.findings || []);
      setInfo([r.note, r.model ? `Written by ${r.model}. Read it before you post it.` : null].filter(Boolean).join(" ") || null);
      onChange({ reply_draft: r.text });
    } catch (e) { setErr((e as Error).message); } finally { setBusy(null); }
  };
  const send = async (approved: boolean) => {
    if (!draft?.trim()) return;
    setBusy(approved ? "post" : "rehearse"); setErr(null); setInfo(null); setConfirm(false);
    try {
      const r = await api<ReplyResp>(`/api/comments/${c.id}/reply`, { method: "POST", body: JSON.stringify({ text: draft, approved }) });
      if (approved) {
        setInfo(r.already_live ? "This reply was already there; nothing was sent twice." : r.url ? "Reply posted." : "Reply posted; its link was not found yet.");
        onChange({ status: "replied", reply_url: r.url || null, reply_draft: draft });
      } else {
        setInfo(r.verified ? `Practice run done: typed, read back${r.button_found ? ", Reply button found" : ", but the Reply button was not found"}, then cleared. Nothing was sent.`
          : "Practice run: the text did not read back the same and was cleared. Nothing was sent.");
      }
    } catch (e) { setErr((e as Error).message); } finally { setBusy(null); }
  };

  const when = c.posted_at ? ago(c.posted_at) : c.time_text || `seen ${fmtDate(c.first_seen_at)}`;
  const action = "text-[12.5px] font-semibold text-ink-muted hover:text-ink";
  return (
    <li className="flex gap-2.5">
      <Avatar name={c.author_name || "Someone"} />
      <div className="min-w-0 flex-1">
        <div className={`rounded-2xl rounded-tl-sm px-3.5 py-2.5 ${c.status === "new" ? "bg-sea-tint/70 ring-1 ring-sea/20" : "bg-paper"}`}>
          <div className="flex flex-wrap items-baseline gap-x-2">
            {c.author_url ? <a href={c.author_url} target="_blank" rel="noreferrer" className="text-[13.5px] font-semibold hover:underline">{c.author_name || "Someone"}</a>
              : <span className="text-[13.5px] font-semibold">{c.author_name || "Someone"}</span>}
            <span className="text-xs text-ink-muted">{when}</span>
            {c.status !== "seen" && <span className={`ml-auto rounded-full px-2 py-0.5 text-[11px] font-medium ${
              c.status === "new" ? "bg-sea text-white" : c.status === "replied" ? "bg-signal-live/10 text-signal-live" : c.status === "flagged" ? "bg-signal-fail/10 text-signal-fail" : "bg-line/60 text-ink-muted"}`}>{STATUS_LABEL[c.status]}</span>}
          </div>
          <p className="mt-0.5 whitespace-pre-wrap text-[14px] leading-relaxed">{c.text}</p>
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 px-2">
          {draft == null && <button className={action} onClick={() => setDraft("")}>Reply</button>}
          <button className={action} onClick={makeDraft} disabled={!!busy}>{busy === "draft" ? "Writing a draft" : draft ? "Draft again" : "Draft a reply"}</button>
          {c.status === "new" && <button className={action} onClick={() => setStatus("seen")}>Mark as read</button>}
          {c.status !== "flagged" ? <button className={action} onClick={() => setStatus("flagged")}>Flag</button> : <button className={action} onClick={() => setStatus("seen")}>Unflag</button>}
          {c.status !== "ignored" && <button className={action} onClick={() => setStatus("ignored")}>Ignore</button>}
          {c.url && <a className={action} href={c.url} target="_blank" rel="noreferrer">Open on {platformName(c.platform)}</a>}
        </div>

        {c.replies.length > 0 && (
          <ul className="mt-2 space-y-2">
            {c.replies.map((r) => (
              <li key={r.id} className="flex gap-2">
                <Avatar name={me} me size={28} />
                <div className="min-w-0 rounded-2xl rounded-tl-sm bg-paper px-3 py-2">
                  <p className="text-[13px] font-semibold">{me} <span className="font-normal text-ink-muted">{r.posted_at ? ago(r.posted_at) : ""}</span></p>
                  <p className="whitespace-pre-wrap text-[13.5px] leading-relaxed">{r.text}</p>
                  {r.url && <a href={r.url} target="_blank" rel="noreferrer" className="text-xs text-sea-dark hover:underline">Open</a>}
                </div>
              </li>
            ))}
          </ul>
        )}
        {c.reply_url && !c.replies.length && <p className="mt-1 px-2 text-xs"><a href={c.reply_url} target="_blank" rel="noreferrer" className="text-sea-dark hover:underline">Your reply, sent from Studio</a></p>}

        {draft != null && (
          <div className="mt-2 flex gap-2">
            <Avatar name={me} me size={28} />
            <div className="min-w-0 flex-1 rounded-xl border border-line bg-white focus-within:border-sea">
              <textarea aria-label={`Reply to ${c.author_name || "this comment"}`} autoFocus={!draft} value={draft}
                onChange={(e) => setDraft(e.target.value)} onBlur={saveDraft} rows={3} placeholder={`Reply to ${c.author_name || "this comment"}`}
                className="block w-full resize-y rounded-xl bg-transparent px-3 py-2 text-[14px] focus:outline-none" />
              {findings.length > 0 && <ul className="space-y-0.5 px-3 pb-1 text-xs text-signal-wait-ink">{findings.map((f, i) => <li key={i}>{f.message}</li>)}</ul>}
              <div className="flex flex-wrap items-center gap-2 border-t border-line px-2 py-1.5">
                <span className={`text-xs tabular-nums ${n > limit ? "text-signal-fail" : "text-ink-muted"}`}>{n} / {limit}</span>
                <button onClick={() => { setDraft(null); setFindings([]); }} className="ml-auto text-[13px] text-ink-muted hover:text-ink">Cancel</button>
                {canReply ? <>
                  <Button variant="quiet" onClick={() => send(false)} disabled={!!busy || !draft.trim()}>{busy === "rehearse" ? "Practising" : "Practice run"}</Button>
                  <Button onClick={() => setConfirm(true)} disabled={!!busy || !draft.trim() || n > limit}>{busy === "post" ? "Posting" : "Post reply"}</Button>
                </> : <span className="text-xs text-ink-muted">Replies on {platformName(c.platform)} are posted there by you; copy the text.</span>}
              </div>
            </div>
          </div>
        )}
        {confirm && (
          <div role="alertdialog" aria-label="Post reply" className="mt-2 rounded-lg border border-signal-wait/40 bg-signal-wait/10 p-3 text-sm">
            <p>Post this reply to {c.author_name || "this comment"} on {platformName(c.platform)} now? It goes live under your name.</p>
            <div className="mt-2 flex gap-2">
              <Button onClick={() => send(true)} disabled={!!busy}>Yes, post it</Button>
              <Button variant="quiet" onClick={() => setConfirm(false)}>Not yet</Button>
            </div>
          </div>
        )}
        {err && <div className="mt-2"><Notice kind="error">{err}</Notice></div>}
        {info && <div className="mt-2"><Notice kind="ok">{info}</Notice></div>}
      </div>
    </li>
  );
}

function PostCard({ post, comments, me, update }: { post: Post; comments: Comment[]; me: string; update: (id: string, p: Partial<Comment>) => void }) {
  const nums = post.numbers;
  const fresh = comments.filter((c) => c.status === "new").length;
  return (
    <article className="overflow-hidden rounded-xl border border-line bg-white" aria-label={post.title}>
      <header className="flex items-start gap-3 px-5 pb-2 pt-4">
        <Avatar name={me} me size={40} />
        <div className="min-w-0 flex-1">
          <p className="text-[14px] font-semibold leading-tight">{me}</p>
          <p className="text-xs text-ink-muted">{post.published_at ? fmtDate(post.published_at) : "Date not known"}{post.topic && <> in <Link href={`/studio/project?slug=${encodeURIComponent(post.topic)}`} className="hover:text-ink hover:underline">{post.topic_title || post.topic}</Link></>}</p>
        </div>
        <PlatformTag platform={post.platform} />
      </header>
      {post.text ? <PostText text={post.text} /> : <p className="px-5 pb-3 text-[14.5px] font-medium">{post.title}</p>}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-y border-line px-5 py-2 text-xs text-ink-muted">
        {nums ? <>
          {nums.impressions != null && <span><b className="font-semibold tabular-nums text-ink">{nums.impressions.toLocaleString()}</b> impressions</span>}
          {nums.reactions != null && <span><b className="font-semibold tabular-nums text-ink">{nums.reactions}</b> reactions</span>}
          {nums.comments != null && <span><b className="font-semibold tabular-nums text-ink">{nums.comments}</b> comments</span>}
          {nums.reposts ? <span><b className="font-semibold tabular-nums text-ink">{nums.reposts}</b> reposts</span> : null}
          <span>read {ago(nums.read_at)}</span>
        </> : <span>No numbers read for this post yet</span>}
        <span className="ml-auto flex gap-3">
          {post.path && <Link href={filesLink(post.path)} className="hover:text-ink hover:underline">Open the file</Link>}
          <a href={post.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:text-ink hover:underline">Open on {platformName(post.platform)}<Icon name="external" size={12} /></a>
        </span>
      </div>
      <div className="px-5 py-4">
        <p className="mb-3 text-[13px] font-medium text-ink-soft">{comments.length} comment{comments.length > 1 ? "s" : ""}{fresh ? `, ${fresh} new` : ""}</p>
        <ul className="space-y-4">
          {comments.map((c) => <CommentRow key={c.id} c={c} me={me} onChange={(p) => update(c.id, p)} />)}
        </ul>
      </div>
    </article>
  );
}

export default function Comments() {
  const [status, setStatus] = useState<Status | null>(null);
  const list = useApi<Comment[]>("/api/comments");
  const [rows, setRows] = useState<Comment[]>([]);
  const [filter, setFilter] = useState<FilterValue>({});
  const [me, setMe] = useState("You");
  useEffect(() => { if (list.data) setRows(list.data); }, [list.data]);
  useEffect(() => {
    api<Status>("/api/comments/status").then(setStatus).catch(() => {});
    api<{ workspace: { owner?: { name?: string } } }>("/api/settings").then((s) => setMe(s.workspace.owner?.name || "You")).catch(() => {});
    // a link from the bell or Home opens one post: /studio/comments?post=<id>
    const p = new URLSearchParams(window.location.search).get("post");
    if (p) setFilter({ post: [p] });
  }, []);
  useEffect(() => {
    if (!status?.running) return;
    const t = setInterval(async () => {
      const s = await api<Status>("/api/comments/status");
      setStatus(s);
      if (!s.running) list.reload();
    }, 3000);
    return () => clearInterval(t);
  }, [status?.running]); // eslint-disable-line react-hooks/exhaustive-deps

  const read = async () => {
    await api("/api/comments/refresh", { method: "POST" });
    setStatus(await api<Status>("/api/comments/status"));
  };
  const update = (id: string, patch: Partial<Comment>) => setRows((rs) => rs.map((r) => (r.id === id ? { ...r, ...patch } : r)));

  const count = (k: keyof Comment, v: string) => rows.filter((r) => r[k] === v).length;
  const groups = useMemo(() => {
    const plats = Array.from(new Set(rows.map((r) => r.platform)));
    const g = [
      { id: "status", label: "Status", options: Object.keys(STATUS_LABEL).map((s) => ({ value: s, label: STATUS_LABEL[s], count: count("status", s) })).filter((o) => o.count) },
      { id: "platform", label: "Platform", options: plats.map((p) => ({ value: p, label: platformName(p), count: count("platform", p), icon: <PlatformLogo platform={p} size={16} /> })) },
    ];
    const posts = Array.from(new Map(rows.filter((r) => r.post).map((r) => [r.post!.id, r.post!])).values());
    if (filter.post?.length) g.push({ id: "post", label: "Post", options: posts.filter((p) => filter.post!.includes(p.id)).map((p) => ({ value: p.id, label: p.title.slice(0, 60), count: rows.filter((r) => r.post?.id === p.id).length })) });
    return g;
  }, [rows, filter.post]); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = rows.filter((r) => passes(filter, "status", r.status) && passes(filter, "platform", r.platform) && passes(filter, "post", r.post?.id));
  // one card per post: posts with new comments first, then by the latest comment
  const cards = useMemo(() => {
    const m = new Map<string, { post: Post; comments: Comment[] }>();
    for (const c of shown) {
      if (!c.post) continue;
      const k = c.post.id;
      if (!m.has(k)) m.set(k, { post: c.post, comments: [] });
      m.get(k)!.comments.push(c);
    }
    const latest = (cs: Comment[]) => Math.max(...cs.map((c) => new Date(c.posted_at || c.first_seen_at).getTime()));
    return Array.from(m.values()).sort((a, b) =>
      Number(b.comments.some((c) => c.status === "new")) - Number(a.comments.some((c) => c.status === "new")) || latest(b.comments) - latest(a.comments));
  }, [shown]);

  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader title="Comments" lead="Comments under your live posts, shown with the post they belong to. Reply here; nothing is posted until you confirm.">
        <Button variant="quiet" onClick={read} disabled={!!status?.running}>
          <span className="inline-flex items-center gap-1.5"><Icon name="refresh" size={15} className={status?.running ? "animate-spin" : ""} />{status?.running ? "Checking" : "Check for new comments"}</span>
        </Button>
      </PageHeader>
      <div>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <FilterMenu groups={groups} value={filter} onChange={setFilter} results={shown.length} noun="comments" />
          {status && (status.running || status.ended) && (
            <p className="text-xs text-ink-muted" aria-live="polite">
              {status.running ? "Checking now, by API where connected, else in your Chrome" : status.error ? `The last check stopped: ${status.error}` : `Last checked ${ago(status.ended)}`}
            </p>
          )}
        </div>
        {(rows.length > 0 || status?.result) && (
          <ul className="mb-4 flex flex-wrap gap-2" aria-label="Comments by platform">
            {Array.from(new Set([...rows.map((r) => r.platform), ...Object.keys(status?.result || {})])).map((p) => {
              const res = status?.result?.[p];
              const on = (filter.platform || []).includes(p);
              const n = rows.filter((r) => r.platform === p).length;
              return (
                <li key={p}>
                  <button onClick={() => setFilter({ ...filter, platform: on ? [] : [p] })} aria-pressed={on}
                    title={res ? `Last read ${VIA[res.path || "browser"] || res.path}${res.error ? `: ${res.error}` : res.api_error ? ` (the API answered: ${res.api_error})` : ""}` : undefined}
                    className={`flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs ${on ? "border-ink bg-ink text-white" : "border-line bg-white text-ink-soft hover:text-ink"}`}>
                    <PlatformLogo platform={p} size={14} />{platformName(p)} <span className="tabular-nums">{n}</span>
                    {res?.error && <Icon name="alert" size={12} className={on ? "" : "text-signal-fail"} />}
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        {list.error && <div className="mb-4"><Notice kind="error">{list.error}</Notice></div>}
        {!list.loading && !cards.length && (
          <div className="rounded-xl border border-line bg-white p-8 text-center text-sm text-ink-muted">
            {rows.length ? "No comments match these filters." : "No comments read yet. Check for new comments to read them from your posts."}
          </div>
        )}
        <div className="space-y-5">
          {cards.map((x) => <PostCard key={x.post.id} post={x.post} comments={x.comments} me={me} update={update} />)}
        </div>
      </div>
    </div>
  );
}
