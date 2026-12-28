/* A model told to reply with the document only often wraps it in a Markdown code fence. A fence is not part of the
 * document: `unfence(text)` takes off exactly one wrapping fence (tagged json or untagged, blank lines around it, or a
 * single line of text outside it) and names whatever it will not take off. A document that is already bare JSON is
 * given back as it is, so a fence inside a string value is data and stays. Pure and browser-safe: the checker and its
 * commands call it wherever a document enters as text. `node test_unfence.mjs [--mutants]` */

/** A line that starts with a fence mark (three or more backticks or tildes, at most three spaces in); the rest is its tag. */
const MARK = /^ {0,3}(`{3,}|~{3,})(.*)$/;
/** A line that starts a JSON object or array. */
const OPENS = /^\s*[{[]/;
/** How many places the search for a document inside other text tries before it gives up. */
const TRIES = 64;

const isJson = (text) => {
  try { JSON.parse(text); return true; } catch { return false; }
};

/** A line of someone else's text as one short quoted name: one line, no quote marks, at most 40 characters. */
const name = (text) => {
  const one = text.trim().replace(/\s+/g, " ").replace(/['`]/g, "’");
  return one.length > 40 ? `${one.slice(0, 39)}…` : one;
};

/* Text that holds a bare document and other text: the document starts at the first line that opens an object or an
 * array and ends at the nearest line below it that closes a document that parses; the answer is the first line of
 * text outside it, or null when no document is found (JSON.parse then names the fault, as it does for any bad JSON). */
function mixed(lines) {
  const first = lines.findIndex((l) => OPENS.test(l));
  if (first < 0) return null;
  let tries = 0;
  for (let end = lines.length - 1; end >= first && tries < TRIES; end--) {
    if (!/[}\]]\s*$/.test(lines[end])) continue;
    tries++;
    if (!isJson(lines.slice(first, end + 1).join("\n"))) continue;
    const at = lines.findIndex((l, i) => (i < first || i > end) && l.trim());
    return at < 0 ? null : { kind: "text", line: at + 1, name: name(lines[at]) };
  }
  return null;
}

/**
 * `{ text, removed, line, prose, problem }`: `text` the document without its fence; `removed` true when a fence
 * was taken off; `line` the line (from 1) the fence opened on; `prose` the
 * one line of text outside it that went with it, `{ line, name }`, or null. `problem` is null, or what the text holds
 * that is neither a bare document nor exactly one wrapping fence, and `text` is then the input unchanged:
 * `{ kind: "many", count }` (more than one fence), `{ kind: "open", line }` (a fence never closed),
 * `{ kind: "tag", line, name }` (a fence marked with anything but json) or `{ kind: "text", line, name }` (text beside the document).
 */
export function unfence(text) {
  const same = { text, removed: false, line: 0, prose: null, problem: null };
  if (typeof text !== "string" || isJson(text)) return same;
  const eol = text.includes("\r\n") ? "\r\n" : "\n";
  const lines = text.split(/\r?\n/);
  const marks = [];
  lines.forEach((l, at) => {
    const m = MARK.exec(l);
    if (m) marks.push({ at, mark: m[1], rest: m[2].trim() });
  });
  if (!marks.length) return { ...same, problem: mixed(lines) };
  const refuse = (problem) => ({ ...same, problem });
  if (marks.length > 2) return refuse({ kind: "many", count: Math.ceil(marks.length / 2) });
  const [open, close] = marks;
  if (open.rest && !/^json$/i.test(open.rest)) return refuse({ kind: "tag", line: open.at + 1, name: name(open.rest) });
  if (!close) return refuse({ kind: "open", line: open.at + 1 });
  if (close.rest) return refuse(/^json$/i.test(close.rest) ? { kind: "many", count: 2 } : { kind: "tag", line: close.at + 1, name: name(close.rest) });
  if (close.mark[0] !== open.mark[0] || close.mark.length < open.mark.length) return refuse({ kind: "open", line: open.at + 1 });
  const outside = lines.flatMap((l, at) => ((at < open.at || at > close.at) && l.trim() ? [{ at, l }] : []));
  if (outside.length > 1 || (outside.length === 1 && OPENS.test(outside[0].l))) {
    return refuse({ kind: "text", line: outside[0].at + 1, name: name(outside[0].l) });
  }
  const prose = outside.length ? { line: outside[0].at + 1, name: name(outside[0].l) } : null;
  return { text: `${lines.slice(open.at + 1, close.at).join(eol)}${eol}`, removed: true, line: open.at + 1, prose, problem: null };
}
