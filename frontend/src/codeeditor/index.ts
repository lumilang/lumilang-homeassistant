/* The code editor of the assistant's screens: CodeMirror with LumiLang's own language server functions (checker, completion,
 * hover), bundled, so it works with no network. Built apart as editor.js (vite.editor.config.ts) and fetched when first opened. */
import { autocompletion, closeBrackets, closeBracketsKeymap, completionKeymap, type CompletionContext, type CompletionResult } from "@codemirror/autocomplete";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { json } from "@codemirror/lang-json";
import { HighlightStyle, bracketMatching, foldGutter, foldKeymap, indentOnInput, syntaxHighlighting } from "@codemirror/language";
import { lintGutter, lintKeymap, linter, forceLinting, type Diagnostic } from "@codemirror/lint";
import { highlightSelectionMatches, searchKeymap } from "@codemirror/search";
import { EditorState, type Extension } from "@codemirror/state";
import { EditorView, highlightActiveLine, hoverTooltip, keymap, lineNumbers } from "@codemirror/view";
import { tags } from "@lezer/highlight";
import { findNodeAtLocation, parseTree } from "jsonc-parser";
import { TextDocument } from "vscode-languageserver-textdocument";
import { complete, diagnose, hover } from "../vendor/lumilang-editor/lumilang-lsp/lsp.js";

/** A finding Home Assistant made of the document: `path` is a JSON pointer ("#/root/..."), a "line n, column m" or "". */
export interface Finding { path: string; message: string; severity: string }

export interface Options {
  parent: HTMLElement;
  text: string;
  label: string;
  /** "document" is checked, completed and explained as a LumiLang document; "state" is highlighted JSON. */
  kind: "document" | "state";
  /** The values the document reads, for completion and hover. */
  state: () => Record<string, unknown>;
  onChange: (text: string) => void;
  /** How many errors are marked, after each check. */
  onMarks?: (errors: number) => void;
}

export interface Handle {
  set(text: string): void;
  findings(found: Finding[]): void;
  destroy(): void;
}

const colours = HighlightStyle.define([
  { tag: tags.propertyName, color: "var(--primary-color)" },
  { tag: tags.string, color: "var(--success-color)" },
  { tag: [tags.number, tags.bool, tags.null], color: "var(--accent-color)" },
  { tag: [tags.punctuation, tags.bracket], color: "var(--secondary-text-color)" },
]);

const look = EditorView.theme({
  "&": { border: "1px solid var(--divider-color)", borderRadius: "8px", fontSize: "13px", color: "var(--primary-text-color)", background: "var(--card-background-color)" },
  ".cm-scroller": { fontFamily: "var(--code-font-family, ui-monospace, monospace)", maxHeight: "55vh", minHeight: "320px" },
  ".cm-gutters": { background: "var(--secondary-background-color)", color: "var(--secondary-text-color)", border: "none" },
  ".cm-activeLine": { background: "color-mix(in srgb, var(--primary-text-color) 6%, transparent)" },
  "&.cm-focused .cm-cursor": { borderLeftColor: "var(--primary-text-color)" },
  ".cm-tooltip": { background: "var(--card-background-color)", color: "var(--primary-text-color)", border: "1px solid var(--divider-color)", borderRadius: "6px", maxWidth: "420px" },
  ".cm-tooltip-hover, .cm-diagnostic": { padding: "6px 10px", whiteSpace: "pre-wrap" },
});

const textDoc = (s: string) => TextDocument.create("file:///screen.lumi.json", "json", 0, s);
const severity = (s: unknown): Diagnostic["severity"] => (s === 1 || s === "error" ? "error" : s === 2 || s === "warning" ? "warning" : "info");

/** Where a finding of Home Assistant's stands in the text; the first character where it names no place. */
export function placeOf(text: string, path: string): { from: number; to: number } {
  const line = /line (\d+), column (\d+)/.exec(path);
  if (line) {
    const starts = text.split("\n").slice(0, +line[1] - 1).join("\n").length + (+line[1] > 1 ? 1 : 0);
    const from = Math.min(text.length, starts + +line[2] - 1);
    return { from, to: Math.min(text.length, from + 1) };
  }
  const tree = parseTree(text);
  const parts = path.replace(/^[^/]*\//, "").split("/").filter(Boolean).map((p) => (/^\d+$/.test(p) ? +p : p.replace(/~1/g, "/").replace(/~0/g, "~")));
  if (tree && path.includes("/")) {
    for (let n = parts.length; n > 0; n--) {
      const node = findNodeAtLocation(tree, parts.slice(0, n));
      if (node) {
        const key = node.parent?.type === "property" ? node.parent.children![0] : node;
        return { from: key.offset, to: key.offset + key.length };
      }
    }
  }
  return { from: 0, to: Math.min(1, text.length) };
}

function marks(view: EditorView, extra: Finding[], kind: Options["kind"], state: Record<string, unknown>): Diagnostic[] {
  const text = view.state.doc.toString(), out: Diagnostic[] = [];
  if (kind !== "document") return out;
  const doc = textDoc(text);
  try {
    for (const d of diagnose(doc, { state })) {
      const from = doc.offsetAt(d.range.start), to = Math.max(from, doc.offsetAt(d.range.end));
      out.push({ from, to, severity: severity(d.severity), message: d.message });
    }
  } catch (e) { out.push({ from: 0, to: 0, severity: "info", message: `The checker stopped: ${(e as Error).message}` }); }
  for (const f of extra) {
    const at = placeOf(text, f.path);
    if (!out.some((d) => d.from === at.from && d.message === f.message)) out.push({ ...at, severity: severity(f.severity), message: f.message });
  }
  return out;
}

/* A JSON value the language server offers, as CodeMirror's completion. */
function completions(state: () => Record<string, unknown>) {
  return (cx: CompletionContext): CompletionResult | null => {
    const word = cx.matchBefore(/"?[\w.\-$]*"?/);
    if (!cx.explicit && (!word || word.from === word.to)) return null;
    const doc = textDoc(cx.state.doc.toString());
    const items = complete(doc, doc.positionAt(cx.pos), { state: state() });
    if (!items?.length) return null;
    const range = items[0].textEdit?.range;
    const from = range ? doc.offsetAt(range.start) : cx.pos;
    const to = range ? Math.max(cx.pos, doc.offsetAt(range.end)) : cx.pos;
    return {
      from, to, filter: true,
      options: items.map((i: any) => ({
        label: i.textEdit?.newText ?? i.label, displayLabel: i.label, detail: i.detail,
        info: typeof i.documentation === "string" ? i.documentation : i.documentation?.value,
      })),
    };
  };
}

export function mount(o: Options): Handle {
  let extra: Finding[] = [];
  const ext: Extension[] = [
    lineNumbers(), history(), foldGutter(), indentOnInput(), bracketMatching(), closeBrackets(), highlightActiveLine(), highlightSelectionMatches(),
    json(), syntaxHighlighting(colours), look, EditorView.contentAttributes.of({ "aria-label": o.label, spellcheck: "false" }),
    keymap.of([...closeBracketsKeymap, ...defaultKeymap, ...searchKeymap, ...historyKeymap, ...foldKeymap, ...completionKeymap, ...lintKeymap, indentWithTab]),
    EditorView.updateListener.of((u) => { if (u.docChanged) o.onChange(u.state.doc.toString()); }),
    lintGutter(), linter((view) => {
      const found = marks(view, extra, o.kind, o.state());
      o.onMarks?.(found.filter((d) => d.severity === "error").length);
      return found;
    }, { delay: 400 }),
  ];
  if (o.kind === "document") {
    ext.push(autocompletion({ override: [completions(o.state)] }), hoverTooltip((view, pos) => {
      const doc = textDoc(view.state.doc.toString());
      const h = hover(doc, doc.positionAt(pos), { state: o.state() });
      if (!h) return null;
      return { pos: doc.offsetAt(h.range.start), end: doc.offsetAt(h.range.end), create: () => {
        const dom = document.createElement("div");
        dom.textContent = String(h.contents.value).replace(/\*\*|`/g, "").replace(/\n\n---\n\n/g, "\n\n");
        return { dom };
      } };
    }));
  }
  const root = o.parent.getRootNode() as ShadowRoot | Document;
  const view = new EditorView({ parent: o.parent, root, state: EditorState.create({ doc: o.text, extensions: ext }) });
  // Home Assistant opens its search and Assist on a plain letter unless it sees a text box, and this is none.
  view.dom.addEventListener("keydown", (e) => { if (!e.ctrlKey && !e.metaKey && e.key.length === 1) e.stopPropagation(); });
  return {
    set: (text) => { if (text !== view.state.doc.toString()) view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text } }); },
    findings: (found) => { extra = found; forceLinting(view); },
    destroy: () => view.destroy(),
  };
}
