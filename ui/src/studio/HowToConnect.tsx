"use client";

// "How to connect": opens a tutorial from docs/tutorials in place (served by /api/tutorials/<name>), so a person setting
// up a platform reads the steps beside the fields they fill in.
import dynamic from "next/dynamic";
import { useState } from "react";
import { api } from "@/studio/api";

const Preview = dynamic(() => import("@/studio/files/Preview"), { ssr: false });

export default function HowToConnect({ name, label = "How to connect" }: { name: string; label?: string }) {
  const [doc, setDoc] = useState<{ title: string; text: string; path: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const open = async () => {
    setErr(null);
    try { setDoc(await api(`/api/tutorials/${name}`)); } catch (e) { setErr((e as Error).message); }
  };
  return (
    <>
      <button type="button" onClick={open} className="text-xs text-sea hover:underline">{label}</button>
      {err && <span role="alert" className="ml-2 text-xs text-signal-fail">{err}</span>}
      {doc && (
        <div className="fixed inset-0 z-50 flex items-start justify-center bg-ink/20 pt-[6vh]" onMouseDown={() => setDoc(null)}>
          <div role="dialog" aria-modal="true" aria-label={doc.title} onMouseDown={(e) => e.stopPropagation()}
            onKeyDown={(e) => { if (e.key === "Escape") setDoc(null); }}
            className="flex max-h-[86vh] w-[min(820px,94vw)] flex-col rounded-lg border border-line bg-white shadow-xl">
            <div className="flex items-center gap-3 border-b border-line px-4 py-2">
              <span className="flex-1 text-xs text-ink-muted">{doc.path}</span>
              <button autoFocus onClick={() => setDoc(null)} className="rounded border border-line px-2 py-0.5 text-sm hover:border-ink-muted">Close</button>
            </div>
            <div className="min-h-0 overflow-y-auto"><Preview path={doc.path} text={doc.text} /></div>
          </div>
        </div>
      )}
    </>
  );
}
