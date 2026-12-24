/* ICU MessageFormat, the subset the catalogues use: {arg}, {n, plural, one {…} other {…}} with # and =N,
 * {x, select, a {…} other {…}}, and ICU's apostrophe quoting. Mirrors scripts/i18n.py's parser (the CI checks). */

export type Node = string | { arg: string } | { hash: true } | { arg: string; kind: "plural" | "select" | "selectordinal"; cases: Record<string, Node[]> };

const ARG = /\s*([A-Za-z_]\w*)\s*(?:,\s*(plural|select|selectordinal|number|date|time)\s*)?(,|})/y;
const CASE = /\s*(?:offset:\d+\s*)?([^\s{}]+)\s*\{/y;

export function parse(s: string): Node[] {
  const [nodes, i] = seq(s, 0, false);
  if (i !== s.length) throw new SyntaxError(`unbalanced } at ${i}`);
  return nodes;
}

function seq(s: string, i: number, inPlural: boolean): [Node[], number] {
  const out: Node[] = [];
  let buf = "";
  while (i < s.length) {
    const c = s[i];
    if (c === "'") {
      if (s.startsWith("''", i)) { buf += "'"; i += 2; continue; }
      const next = s[i + 1];
      if (next === "{" || next === "}" || (inPlural && next === "#")) {
        let end = s.indexOf("'", i + 1);
        while (end !== -1 && s.startsWith("''", end)) end = s.indexOf("'", end + 2);
        if (end === -1) throw new SyntaxError(`unterminated quote at ${i}`);
        buf += s.slice(i + 1, end).replace(/''/g, "'");
        i = end + 1;
        continue;
      }
      buf += c; i++;
    } else if (c === "#" && inPlural) {
      if (buf) out.push(buf);
      out.push({ hash: true });
      buf = ""; i++;
    } else if (c === "}") break;
    else if (c === "{") {
      if (buf) out.push(buf);
      buf = "";
      const [node, j] = arg(s, i);
      out.push(node);
      i = j;
    } else { buf += c; i++; }
  }
  if (buf) out.push(buf);
  return [out, i];
}

function arg(s: string, i: number): [Node, number] {
  ARG.lastIndex = i + 1;
  const m = ARG.exec(s);
  if (!m) throw new SyntaxError(`bad argument at ${i}`);
  const [, name, kind, end] = m;
  i = ARG.lastIndex;
  if (end === "}") return [{ arg: name }, i];
  if (kind === "number" || kind === "date" || kind === "time") {
    const close = s.indexOf("}", i);
    if (close < 0) throw new SyntaxError(`unclosed {${name}`);
    return [{ arg: name }, close + 1];
  }
  if (!kind) throw new SyntaxError(`{${name}, …} is no ICU argument type`);
  const cases: Record<string, Node[]> = {};
  for (;;) {
    CASE.lastIndex = i;
    const c = CASE.exec(s);
    if (!c) break;
    const [body, j] = seq(s, CASE.lastIndex, kind !== "select");
    if (s[j] !== "}") throw new SyntaxError(`${name}: case ${c[1]} is not closed`);
    cases[c[1]] = body;
    i = j + 1;
  }
  while (s[i] === " " || s[i] === "\n") i++;
  if (s[i] !== "}") throw new SyntaxError(`${name}: not closed`);
  if (!cases.other) throw new SyntaxError(`${name}: ${kind} without an other case`);
  return [{ arg: name, kind: kind as "plural", cases }, i + 1];
}

const cache = new Map<string, Node[]>();
const plurals = new Map<string, Intl.PluralRules>();
const numbers = new Map<string, Intl.NumberFormat>();

function num(n: number, locale: string): string {
  let f = numbers.get(locale);
  if (!f) numbers.set(locale, (f = new Intl.NumberFormat(locale, { maximumFractionDigits: 2, useGrouping: false })));
  return f.format(n);
}

/** `message` filled with `vars` in `locale`: numbers through Intl, plural categories by Intl.PluralRules. */
export function format(message: string, vars: Record<string, string | number>, locale: string): string {
  let nodes = cache.get(message);
  if (!nodes) cache.set(message, (nodes = parse(message)));
  return render(nodes, vars, locale, null);
}

function render(nodes: Node[], vars: Record<string, string | number>, locale: string, n: number | null): string {
  let out = "";
  for (const node of nodes) {
    if (typeof node === "string") out += node;
    else if ("hash" in node) out += n == null ? "#" : num(n, locale);
    else if (!("kind" in node)) {
      const v = vars[node.arg];
      out += v == null ? `{${node.arg}}` : typeof v === "number" ? num(v, locale) : v;
    } else if (node.kind === "select") {
      const v = String(vars[node.arg] ?? "");
      out += render(node.cases[v] ?? node.cases.other, vars, locale, n);
    } else {
      const v = Number(vars[node.arg]);
      let rules = plurals.get(locale + node.kind);
      if (!rules) plurals.set(locale + node.kind, (rules = new Intl.PluralRules(locale, { type: node.kind === "plural" ? "cardinal" : "ordinal" })));
      out += render(node.cases[`=${v}`] ?? node.cases[rules.select(v)] ?? node.cases.other, vars, locale, v);
    }
  }
  return out;
}
