"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";

const TABS = [
  { href: "/studio/compose", label: "One post", hint: "You type a post, pick where it goes, check it and send it for approval." },
  { href: "/studio/write", label: "From an article", hint: "Studio drafts posts from a finished article for each platform you turned on, for you to edit." },
];

/** The two ways to write, shown as tabs at the top of both pages. */
export default function WriteTabs() {
  const path = usePathname();
  const topic = useSearchParams().get("topic");
  return (
    <div className="mb-6">
      <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-ink">Write</h1>
      <div role="tablist" aria-label="How to write" className="mt-3 flex gap-1 border-b border-line cf-noscroll overflow-x-auto sm:overflow-visible">
        {TABS.map((t) => {
          const on = path?.startsWith(t.href);
          return (
            <Link key={t.href} role="tab" aria-selected={on} href={topic ? `${t.href}?topic=${topic}` : t.href}
              className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-sm ${on ? "border-sea font-medium text-ink" : "border-transparent text-ink-soft hover:text-ink"}`}>
              {t.label}
            </Link>
          );
        })}
      </div>
      <p className="mt-2 max-w-[70ch] text-sm text-ink-muted">{TABS.find((t) => path?.startsWith(t.href))?.hint}</p>
    </div>
  );
}
