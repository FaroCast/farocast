"use client";

export const STAGES: Record<string, { label: string; cls: string; hint: string }> = {
  idea: { label: "Idea", cls: "bg-line/60 text-ink-soft", hint: "A folder or saved idea, nothing written yet" },
  research: { label: "Research", cls: "bg-signal-research-tint text-signal-research-ink", hint: "Sources collected, no posts yet" },
  drafting: { label: "Drafting", cls: "bg-signal-wait/15 text-signal-wait-ink", hint: "Posts written, none live" },
  "partly live": { label: "Partly live", cls: "bg-sea-tint text-sea-dark", hint: "Some posts live, some still drafts" },
  live: { label: "Live, record incomplete", cls: "bg-signal-live/10 text-signal-live", hint: "All live, but a PDF, image or link is missing" },
  complete: { label: "Complete", cls: "bg-signal-live text-white", hint: "All live, with PDFs, images and links on record" },
};

export function StagePill({ stage }: { stage: string }) {
  const s = STAGES[stage] || { label: stage, cls: "bg-line/60 text-ink-soft", hint: "" };
  return <span title={s.hint} className={`inline-flex whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium ${s.cls}`}>{s.label}</span>;
}

