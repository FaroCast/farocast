"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, Health } from "./api";
import { Icon, IconName } from "./icons";
import { LogoMark } from "./Logo";
import { NotificationBell, LiveBadge, UpdateButton } from "./TopBar";

// Named for what you do there. Approvals live in the bell and on Home; writing rules live in Settings.
// Items with a `feature` show only when that optional part is on (settings `<section>.enabled`, read from /api/health).
const NAV: { group: string | null; items: { href: string; label: string; icon: IconName; also?: string[]; feature?: string }[] }[] = [
  { group: null, items: [{ href: "/studio", label: "Home", icon: "home" }] },
  { group: "Create", items: [
    { href: "/studio/brainstorm", label: "Brainstorm", icon: "brainstorm" },
    { href: "/studio/agents", label: "Agents", icon: "agents", feature: "agents" },
    { href: "/studio/projects", label: "Projects", icon: "projects" },
    { href: "/studio/explorer", label: "Project explorer", icon: "explorer" },
    { href: "/studio/write", label: "Write", icon: "write", also: ["/studio/compose"] },
    { href: "/studio/library", label: "Library", icon: "library", feature: "library" },
    { href: "/studio/images", label: "Images", icon: "images", also: ["/studio/media"] },
    { href: "/studio/videos", label: "Videos", icon: "video", feature: "videos" },
    { href: "/studio/profile", label: "Writer profile", icon: "profile" }] },
  { group: "Publish", items: [
    { href: "/studio/calendar", label: "Calendar", icon: "calendar", also: ["/studio/approvals"] },
    { href: "/studio/clips", label: "Clips", icon: "clips", feature: "clips" }] },
  { group: "Audience", items: [
    { href: "/studio/comments", label: "Comments", icon: "comments" },
    { href: "/studio/insights", label: "Insights", icon: "insights" },
    { href: "/studio/guests", label: "Guests", icon: "guests" }] },
  { group: "Studio", items: [
    { href: "/studio/logs", label: "Logs", icon: "logs", also: ["/studio/runs"] },
    { href: "/studio/settings", label: "Settings", icon: "settings" }] },
];

function SystemStatus({ h, down }: { h: Health | null; down: string | null }) {
  const [open, setOpen] = useState(false);
  const rows: [string, boolean | null, string][] = [
    ["Studio API", h ? true : down ? false : null, down || "Answering"],
    ["Browser", h && h.browser.running && h.browser.connected ? true : null,
      !h ? "Unknown" : !h.browser.running ? "Not running (only needed for the experimental browser mode)" : h.browser.connected ? (h.browser.busy ? `Busy: ${h.browser.busy}` : "Connected to your Chrome") : "Running; connects on the next task"],
    ["Everyday model", h ? !!h.models.short_post : null, h ? (h.models.short_post || "Not chosen yet: Settings > Models") : "Unknown"],
  ];
  const bad = rows.some((r) => r[1] === false);
  return (
    <div className="relative" onMouseLeave={() => setOpen(false)}>
      <button onClick={() => setOpen(!open)} aria-expanded={open} aria-label={bad ? "System: something needs attention" : "System: all running"}
        className="grid h-9 w-9 place-items-center rounded-full hover:bg-ink/[0.06]">
        <span className={`h-2.5 w-2.5 rounded-full ${bad ? "bg-signal-fail" : h ? "bg-signal-live" : "bg-ink-muted/40"}`} />
      </button>
      {open && (
        <div role="dialog" aria-label="System" className="absolute right-0 top-full z-40 mt-1 w-72 rounded-xl border border-line bg-white p-3 text-sm shadow-lg">
          {rows.map(([l, ok, d]) => (
            <div key={l} className="flex items-start gap-2.5 py-1.5">
              <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${ok === null ? "bg-ink-muted/40" : ok ? "bg-signal-live" : "bg-signal-fail"}`} />
              <span><span className="font-medium">{l}</span><span className="block text-xs text-ink-muted">{d}</span></span>
            </div>
          ))}
          {h && <p className="mt-1 border-t border-line pt-2 text-xs text-ink-muted" title={h.workspace || undefined}>Workspace: {h.workspace?.split("/").filter(Boolean).pop()}</p>}
        </div>
      )}
    </div>
  );
}

export default function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const welcome = !!path?.startsWith("/studio/welcome");
  // Until the first-run wizard is finished, Studio opens on it (and shows nothing else first).
  const [checked, setChecked] = useState(false);
  useEffect(() => {
    if (welcome) { setChecked(true); return; }
    api<{ completed: boolean }>("/api/setup/status")
      .then((s) => { if (!s.completed) router.replace("/studio/welcome/"); else setChecked(true); })
      .catch(() => setChecked(true));
  }, [welcome, router]);
  const [h, setH] = useState<Health | null>(null);
  const [down, setDown] = useState<string | null>(null);
  const [newComments, setNewComments] = useState(0);
  const [me, setMe] = useState("Owner");
  useEffect(() => {
    let alive = true;
    const tick = () => api<Health>("/api/health").then((x) => { if (alive) { setH(x); setDown(null); } })
      .catch((e) => alive && setDown(e.message));
    const comments = () => api<{ new: number }>("/api/comments/status").then((x) => alive && setNewComments(x.new || 0)).catch(() => {});
    api<{ workspace: { owner?: { name?: string } } }>("/api/settings").then((s) => alive && setMe(s.workspace.owner?.name || "Owner")).catch(() => {});
    tick(); comments();
    const t = setInterval(() => { tick(); comments(); }, 15000);
    return () => { alive = false; clearInterval(t); };
  }, []);
  const [menu, setMenu] = useState(false);
  useEffect(() => { setMenu(false); }, [path]);
  // The project explorer is an editor: it fills the window and scrolls inside its own panes.
  const full = !!path?.startsWith("/studio/explorer");

  const nav = (
    <nav className="mt-5 flex flex-col gap-5" aria-label="Studio">
      {NAV.map((g) => (
        <div key={g.group || "home"}>
          {g.group && <p className="mb-1.5 px-2.5 text-xs font-medium text-ink-muted">{g.group}</p>}
          <div className="flex flex-col gap-0.5">
            {g.items.filter((n) => !n.feature || h?.features?.[n.feature]).map((n) => {
              const active = n.href === "/studio" ? path === "/studio"
                : path?.startsWith(n.href) || (n.also || []).some((a) => path?.startsWith(a));
              return (
                <Link key={n.href} href={n.href} aria-current={active ? "page" : undefined}
                  className={`flex items-center gap-2.5 rounded-lg px-2.5 py-[7px] text-[14px] transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-sea ${
                    active ? "bg-sea-tint font-semibold text-sea-dark" : "text-ink-soft hover:bg-ink/[0.05] hover:text-ink"}`}>
                  <Icon name={n.icon} size={18} className={active ? "text-sea" : "text-ink-muted"} />
                  <span className="flex-1">{n.label}</span>
                  {n.label === "Comments" && newComments > 0 && (
                    <span className="rounded-full bg-[#0A66C2] px-1.5 text-[11px] font-semibold tabular-nums text-white" aria-label={`${newComments} new comments`}>{newComments}</span>
                  )}
                </Link>
              );
            })}
          </div>
        </div>
      ))}
    </nav>
  );
  const brand = (
    <Link href="/studio" className="flex items-center gap-2.5 px-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-sea">
      <LogoMark size={32} />
      <span className="text-[16px] font-semibold tracking-tight text-ink">Farocast</span>
    </Link>
  );

  if (welcome) return <div className="min-h-screen bg-paper font-studio text-ink">{children}</div>;
  if (!checked) return <div className="min-h-screen bg-paper" />;
  return (
    <div className={`flex bg-paper font-studio text-ink ${full ? "h-screen overflow-hidden" : "min-h-screen"}`}>
      <a href="#studio-main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2 focus:text-sm">Skip to the page</a>
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col overflow-y-auto border-r border-line bg-white px-3 py-4 md:flex">
        {brand}
        {nav}
      </aside>
      {menu && (
        <div className="fixed inset-0 z-50 md:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <button className="absolute inset-0 bg-ink/40" aria-label="Close the menu" onClick={() => setMenu(false)} />
          <aside className="relative flex h-full w-64 flex-col overflow-y-auto bg-white px-3 py-4 shadow-xl">
            {brand}
            {nav}
          </aside>
        </div>
      )}
      <div className={`flex min-w-0 flex-1 flex-col ${full ? "h-screen" : ""}`}>
        <header className="sticky top-0 z-30 flex shrink-0 items-center gap-2 border-b border-line bg-white/90 px-3 py-2 backdrop-blur md:px-6">
          <button onClick={() => setMenu(true)} className="grid h-9 w-9 place-items-center rounded-full hover:bg-ink/[0.06] md:hidden" aria-expanded={menu} aria-label="Menu">
            <Icon name="menu" size={20} />
          </button>
          <span className="text-[15px] font-semibold md:hidden">Farocast</span>
          <div className="ml-auto flex items-center gap-1.5 sm:gap-2">
            <Link href="/studio/compose" className="inline-flex h-9 items-center gap-1.5 rounded-full bg-sea px-3.5 text-sm font-medium text-white hover:bg-sea-dark">
              <Icon name="plus" size={16} /><span className="hidden sm:inline">New post</span>
            </Link>
            <LiveBadge />
            <UpdateButton />
            <NotificationBell me={me} />
            <SystemStatus h={h} down={down} />
          </div>
        </header>
        {down && <div role="alert" className="border-b border-signal-fail/30 bg-signal-fail/5 px-6 py-2 text-sm text-signal-fail">{down}</div>}
        <main id="studio-main" className={full ? "flex min-h-0 flex-1 flex-col" : "mx-auto w-full max-w-[1360px] flex-1 px-4 py-7 md:px-8 xl:px-10"}>{children}</main>
      </div>
    </div>
  );
}
