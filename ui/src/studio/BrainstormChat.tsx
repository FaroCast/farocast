"use client";

// Thinking out loud with the local model; any answer can be sent on to research.
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { Button, Notice } from "./ui";

type Msg = { role: "user" | "assistant"; content: string; model?: string };
const KEY = "farocast.ideas.chat";

export default function BrainstormChat({ onResearch }: { onResearch: (idea: string, notes: string) => void }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { try { setMsgs(JSON.parse(localStorage.getItem(KEY) || "[]")); } catch { /* fresh start */ } }, []);
  useEffect(() => { localStorage.setItem(KEY, JSON.stringify(msgs.slice(-40))); end.current?.scrollIntoView({ block: "end" }); }, [msgs]);

  const send = async () => {
    const text = input.trim();
    if (!text || busy) return;
    const next = [...msgs, { role: "user" as const, content: text }];
    setMsgs(next); setInput(""); setBusy(true); setErr(null);
    try {
      const r = await api<{ text: string; model: string }>("/api/ideas/chat", {
        method: "POST", body: JSON.stringify({ messages: next.map(({ role, content }) => ({ role, content })) }) });
      setMsgs([...next, { role: "assistant", content: r.text, model: r.model }]);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <section aria-label="Talk it through" className="flex h-[calc(100vh-15rem)] min-h-[26rem] flex-col rounded-xl border border-line bg-white">
      <div className="flex items-center justify-between border-b border-line px-5 py-2.5">
        <p className="text-sm text-ink-muted">The model knows your writing rules and recent projects, and says which facts need checking.</p>
        {msgs.length > 0 && <button onClick={() => setMsgs([])} className="text-[13px] text-ink-muted hover:text-ink">Start over</button>}
      </div>
      <div className="flex-1 space-y-4 overflow-y-auto p-5" aria-live="polite">
        {msgs.length === 0 && (
          <div className="flex flex-wrap gap-2">
            {["What should I write about next week?", "Three angles on my latest article", "Which of my drafts is closest to ready?"].map((q) => (
              <button key={q} onClick={() => setInput(q)} className="rounded-full border border-line bg-paper px-3 py-1 text-[13px] text-ink-soft hover:border-sea hover:text-ink">{q}</button>
            ))}
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={m.role === "user" ? "ml-auto max-w-[75%]" : "max-w-[85%]"}>
            <div className={`whitespace-pre-wrap rounded-2xl px-3.5 py-2.5 text-[14.5px] leading-relaxed ${m.role === "user" ? "rounded-br-sm bg-sea text-white" : "rounded-bl-sm bg-paper text-ink"}`}>{m.content}</div>
            {m.role === "assistant" && (
              <div className="mt-1 flex items-center gap-3 text-xs text-ink-muted">
                <span>{m.model}</span>
                <button onClick={() => {
                  const first = m.content.split("\n").find((l) => l.trim()) || "";
                  onResearch(first.replace(/^[\d.)*#\s-]+/, "").replace(/\*\*/g, "").slice(0, 160), m.content);
                }} className="font-medium text-sea-dark hover:underline">Research this</button>
              </div>
            )}
          </div>
        ))}
        {busy && <p className="text-sm text-ink-muted">Thinking, usually 10 to 30 seconds</p>}
        {err && <Notice kind="error">{err}</Notice>}
        <div ref={end} />
      </div>
      <form onSubmit={(e) => { e.preventDefault(); send(); }} className="flex gap-2 border-t border-line p-3">
        <label htmlFor="ask" className="sr-only">Message</label>
        <textarea id="ask" value={input} onChange={(e) => setInput(e.target.value)} rows={2}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
          placeholder="Ask for angles, a reaction to the news, or what to write next"
          className="min-w-0 flex-1 resize-none rounded-md border border-line px-3 py-2 text-sm focus:border-sea focus:outline-none" />
        <Button type="submit" disabled={busy || !input.trim()}>Send</Button>
      </form>
    </section>
  );
}
