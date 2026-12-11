"use client";

// The text editor of the Files view: CodeMirror 6 in Studio's colours. One editor view is reused for every tab; each
// tab's EditorState (text, cursor, undo history) is kept in `states` so switching tabs loses nothing.
import { useEffect, useRef } from "react";
import { Compartment, EditorState, Extension } from "@codemirror/state";
import {
  crosshairCursor, drawSelection, dropCursor, EditorView, highlightActiveLine, highlightActiveLineGutter,
  highlightSpecialChars, keymap, lineNumbers, rectangularSelection,
} from "@codemirror/view";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { highlightSelectionMatches, search, searchKeymap } from "@codemirror/search";
import { bracketMatching, foldGutter, foldKeymap, HighlightStyle, indentOnInput, syntaxHighlighting } from "@codemirror/language";
import { tags as t } from "@lezer/highlight";
import { markdown, markdownLanguage } from "@codemirror/lang-markdown";
import { languages } from "@codemirror/language-data";
import { yaml, yamlFrontmatter } from "@codemirror/lang-yaml";
import { json } from "@codemirror/lang-json";
import { python } from "@codemirror/lang-python";
import { javascript } from "@codemirror/lang-javascript";
import { css } from "@codemirror/lang-css";
import { html } from "@codemirror/lang-html";

export type Cursor = { line: number; col: number; selected: number; lines: number };

const ext = (p: string) => (p.toLowerCase().match(/\.([a-z0-9]+)$/) || [])[1] || "";

export function languageFor(path: string): Extension {
  const e = ext(path);
  // front matter (--- ... ---) is read as YAML, so it is not mistaken for a heading underline
  if (["md", "markdown"].includes(e)) return yamlFrontmatter({ content: markdown({ base: markdownLanguage, codeLanguages: languages }) });
  if (["yaml", "yml"].includes(e)) return yaml();
  if (e === "json") return json();
  if (e === "py") return python();
  if (["js", "mjs", "cjs", "jsx"].includes(e)) return javascript({ jsx: true });
  if (["ts", "tsx"].includes(e)) return javascript({ typescript: true, jsx: e === "tsx" });
  if (e === "css") return css();
  if (["html", "svg", "xml", "drawio"].includes(e)) return html();
  return [];
}

export const isProse = (path: string) => ["md", "markdown", "txt"].includes(ext(path));

// Colours are the Studio tokens (tailwind.config.ts): ink, sea, signal, line, paper.
const theme = EditorView.theme({
  "&": { height: "100%", fontSize: "13.5px", backgroundColor: "#FFFFFF", color: "#13243A" },
  "&.cm-focused": { outline: "none" },
  ".cm-scroller": { fontFamily: "var(--font-code), ui-monospace, SFMono-Regular, Menlo, monospace", lineHeight: "1.7" },
  ".cm-content": { padding: "18px 0 40vh", caretColor: "#0E7470" },
  ".cm-line": { padding: "0 24px 0 14px" },
  ".cm-gutters": { backgroundColor: "#F7F9FA", color: "#93A1B0", border: "none", borderRight: "1px solid #E6EAEE" },
  ".cm-lineNumbers .cm-gutterElement": { padding: "0 10px 0 14px", minWidth: "44px" },
  ".cm-foldGutter .cm-gutterElement": { padding: "0 4px", color: "#B4BFCA" },
  ".cm-activeLine": { backgroundColor: "#F3F9F8" },
  ".cm-activeLineGutter": { backgroundColor: "#E3F1F0", color: "#0A5956" },
  "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection":
    { backgroundColor: "#CBE4E1" },
  ".cm-cursor, .cm-dropCursor": { borderLeftColor: "#0E7470", borderLeftWidth: "2px" },
  ".cm-selectionMatch": { backgroundColor: "#E8F1EF" },
  ".cm-searchMatch": { backgroundColor: "#FBE7B5", outline: "1px solid #E9C46A" },
  ".cm-searchMatch.cm-searchMatch-selected": { backgroundColor: "#F2CD6B" },
  ".cm-matchingBracket": { backgroundColor: "#E3F1F0", outline: "1px solid #9CCBC7" },
  ".cm-foldPlaceholder": { backgroundColor: "#E3F1F0", border: "none", color: "#0A5956", padding: "0 6px" },
  ".cm-panels": { backgroundColor: "#F7F9FA", color: "#13243A", fontFamily: "var(--font-studio), system-ui, sans-serif" },
  ".cm-panels.cm-panels-top": { borderBottom: "1px solid #D8DEE5" },
  ".cm-search": { padding: "8px 12px", fontSize: "13px", display: "flex", flexWrap: "wrap", gap: "6px", alignItems: "center" },
  ".cm-search label": { display: "inline-flex", alignItems: "center", gap: "4px", color: "#2A3B52" },
  ".cm-textfield": { border: "1px solid #D8DEE5", borderRadius: "6px", padding: "3px 8px", fontSize: "13px", backgroundColor: "#fff" },
  ".cm-textfield:focus": { outline: "2px solid #0E7470", outlineOffset: "0" },
  ".cm-button": { backgroundImage: "none", backgroundColor: "#fff", border: "1px solid #D8DEE5", borderRadius: "6px",
    padding: "3px 10px", fontSize: "13px", color: "#13243A" },
  ".cm-button:hover": { borderColor: "#5B6B7F" },
  ".cm-panel button[name=close]": { fontSize: "18px", color: "#5B6B7F", right: "10px" },
  ".cm-tooltip": { border: "1px solid #D8DEE5", borderRadius: "6px", backgroundColor: "#fff" },
});

const highlight = HighlightStyle.define([
  { tag: t.heading1, fontWeight: "700", color: "#13243A", fontSize: "1.08em" },
  { tag: [t.heading2, t.heading3], fontWeight: "700", color: "#13243A" },
  { tag: [t.heading4, t.heading5, t.heading6], fontWeight: "600", color: "#2A3B52" },
  { tag: t.strong, fontWeight: "700" },
  { tag: t.emphasis, fontStyle: "italic" },
  { tag: t.strikethrough, textDecoration: "line-through" },
  { tag: [t.link, t.url], color: "#0E7470" },
  { tag: t.quote, color: "#4C5D72", fontStyle: "italic" },
  { tag: [t.monospace], color: "#7B3F1D", backgroundColor: "#F6EFE9" },
  { tag: [t.processingInstruction, t.contentSeparator, t.meta], color: "#8796A7" },
  { tag: [t.list], color: "#0E7470" },
  { tag: [t.comment, t.lineComment, t.blockComment], color: "#8796A7", fontStyle: "italic" },
  { tag: [t.keyword, t.modifier, t.controlKeyword, t.operatorKeyword], color: "#0A5956", fontWeight: "600" },
  { tag: [t.propertyName, t.attributeName, t.definition(t.propertyName)], color: "#0A5956" },
  { tag: [t.string, t.special(t.string), t.attributeValue], color: "#2D5B8A" },
  { tag: [t.number, t.bool, t.null, t.atom], color: "#9A5B00" },
  { tag: [t.function(t.variableName), t.function(t.propertyName)], color: "#13243A", fontWeight: "600" },
  { tag: [t.typeName, t.className, t.tagName], color: "#8A3A2E" },
  { tag: t.invalid, color: "#B5342B" },
]);

type Props = {
  path: string;
  /** bumped when the tab's text was replaced from disk, so the kept state is dropped */
  version: number;
  initial: string;
  wrap: boolean;
  states: Map<string, EditorState>;
  onChange: (path: string, text: string) => void;
  onCursor: (c: Cursor) => void;
  onSave: () => void;
  onQuickOpen: () => void;
  /** move the cursor to this line (from a search result); n changes for every new jump */
  jump?: { line: number; n: number } | null;
};

export default function CodeEditor(p: Props) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const cb = useRef(p);
  cb.current = p;
  const wrapC = useRef(new Compartment());
  const shown = useRef<{ path: string; version: number } | null>(null);

  const make = (path: string, text: string, wrap: boolean) => EditorState.create({
    doc: text,
    extensions: [
      lineNumbers(), foldGutter(), highlightSpecialChars(), history(), drawSelection(), dropCursor(),
      EditorState.allowMultipleSelections.of(true), indentOnInput(), bracketMatching(), rectangularSelection(),
      crosshairCursor(), highlightActiveLine(), highlightActiveLineGutter(), highlightSelectionMatches(),
      search({ top: true }), syntaxHighlighting(highlight), theme, languageFor(path),
      wrapC.current.of(wrap ? EditorView.lineWrapping : []),
      keymap.of([
        { key: "Mod-s", preventDefault: true, run: () => { cb.current.onSave(); return true; } },
        { key: "Mod-p", preventDefault: true, run: () => { cb.current.onQuickOpen(); return true; } },
        indentWithTab, ...defaultKeymap, ...historyKeymap, ...searchKeymap, ...foldKeymap,
      ]),
      EditorView.updateListener.of((u) => {
        if (u.docChanged) cb.current.onChange(path, u.state.doc.toString());
        if (u.docChanged || u.selectionSet) {
          const r = u.state.selection.main;
          const line = u.state.doc.lineAt(r.head);
          cb.current.onCursor({ line: line.number, col: r.head - line.from + 1, selected: Math.abs(r.to - r.from), lines: u.state.doc.lines });
        }
      }),
      EditorView.contentAttributes.of({ "aria-label": `Text of ${path}`, spellcheck: isProse(path) ? "true" : "false" }),
    ],
  });

  useEffect(() => {
    if (!host.current) return;
    view.current = new EditorView({ parent: host.current, state: make(p.path, p.initial, p.wrap) });
    shown.current = { path: p.path, version: p.version };
    return () => {
      if (view.current && shown.current) p.states.set(shown.current.path, view.current.state);
      view.current?.destroy();
      view.current = null;
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // switching tabs: keep the old tab's state, show the new tab's kept state (or a fresh one)
  useEffect(() => {
    const v = view.current;
    if (!v || !shown.current) return;
    if (shown.current.path === p.path && shown.current.version === p.version) return;
    // A tab reloaded from disk has its kept state removed by the page; the same tab with a new version starts fresh.
    const samePath = shown.current.path === p.path;
    if (!samePath) p.states.set(shown.current.path, v.state);
    const kept = samePath ? undefined : p.states.get(p.path);
    v.setState(kept || make(p.path, p.initial, p.wrap));
    v.dispatch({ effects: wrapC.current.reconfigure(p.wrap ? EditorView.lineWrapping : []) });
    shown.current = { path: p.path, version: p.version };
    const r = v.state.selection.main;
    const line = v.state.doc.lineAt(r.head);
    p.onCursor({ line: line.number, col: r.head - line.from + 1, selected: Math.abs(r.to - r.from), lines: v.state.doc.lines });
    v.focus();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.path, p.version]);

  useEffect(() => {
    view.current?.dispatch({ effects: wrapC.current.reconfigure(p.wrap ? EditorView.lineWrapping : []) });
  }, [p.wrap]);

  useEffect(() => {
    const v = view.current;
    if (!v || !p.jump) return;
    // wait a frame so a tab that was just switched to has its own text in the view
    const h = requestAnimationFrame(() => {
      const n = Math.max(1, Math.min(v.state.doc.lines, p.jump!.line));
      const line = v.state.doc.line(n);
      v.dispatch({ selection: { anchor: line.from, head: line.to }, effects: EditorView.scrollIntoView(line.from, { y: "center" }) });
      v.focus();
    });
    return () => cancelAnimationFrame(h);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.jump?.n, p.path]);

  return <div ref={host} className="h-full min-h-0 overflow-hidden" />;
}
