"use client";

// Reading view of a Markdown file: front matter as a small table, then the article set in the reading face.
// The HTML is sanitised; relative image paths are resolved against the file's folder and served by the Files API.
import DOMPurify from "dompurify";
import { marked } from "marked";
import { useMemo } from "react";
import { fileRawUrl } from "@/studio/api";

export function splitFrontMatter(text: string): { fields: [string, string][]; body: string } {
  const m = /^---\r?\n([\s\S]*?)\r?\n---\r?\n?/.exec(text);
  if (!m) return { fields: [], body: text };
  const fields: [string, string][] = [];
  for (const ln of m[1].split(/\r?\n/)) {
    const kv = /^([A-Za-z0-9_.-]+):\s*(.*)$/.exec(ln);
    if (kv) fields.push([kv[1], kv[2].replace(/^["']|["']$/g, "")]);
    else if (fields.length && /^\s+/.test(ln)) fields[fields.length - 1][1] += ` ${ln.trim()}`;
  }
  return { fields, body: text.slice(m[0].length) };
}

const join = (dir: string, rel: string) => {
  const parts = (dir ? dir.split("/") : []).concat(rel.split("/"));
  const out: string[] = [];
  for (const s of parts) {
    if (!s || s === ".") continue;
    if (s === "..") out.pop(); else out.push(s);
  }
  return out.join("/");
};

export default function Preview({ path, text }: { path: string; text: string }) {
  const { fields, html } = useMemo(() => {
    const { fields, body } = splitFrontMatter(text);
    const raw = marked.parse(body, { async: false, gfm: true }) as string;
    const clean = DOMPurify.sanitize(raw, { USE_PROFILES: { html: true } });
    const dir = path.split("/").slice(0, -1).join("/");
    const doc = new DOMParser().parseFromString(`<div>${clean}</div>`, "text/html");
    doc.querySelectorAll("img").forEach((img) => {
      const src = img.getAttribute("src") || "";
      if (src && !/^(https?:|data:)/.test(src)) img.setAttribute("src", fileRawUrl(join(dir, decodeURIComponent(src))));
      img.setAttribute("loading", "lazy");
    });
    doc.querySelectorAll("a[href]").forEach((a) => { a.setAttribute("target", "_blank"); a.setAttribute("rel", "noreferrer"); });
    return { fields, html: doc.body.firstElementChild?.innerHTML || "" };
  }, [path, text]);

  return (
    <article className="mx-auto max-w-[68ch] px-8 py-8">
      {fields.length > 0 && (
        <dl className="mb-8 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 rounded-md border border-line bg-paper/60 px-4 py-3 text-[12.5px]">
          {fields.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-ink-muted">{k}</dt>
              <dd className="min-w-0 break-words text-ink">{/^https?:\/\//.test(v)
                ? <a href={v} target="_blank" rel="noreferrer" className="text-sea underline-offset-2 hover:underline">{v.replace(/^https?:\/\//, "")}</a>
                : v || <span className="text-ink-muted">empty</span>}</dd>
            </div>
          ))}
        </dl>
      )}
      <div className="cf-prose" dangerouslySetInnerHTML={{ __html: html }} />
    </article>
  );
}
