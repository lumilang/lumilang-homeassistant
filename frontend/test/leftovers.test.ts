// @vitest-environment node
/* The old read forms are gone: a LumiLang document reads state through value strings (display-fleet FMT-29, V5.1), so no
 * code or fixture here writes `{ $: key }`, `{ expr: text }`, a compare (`eq`, `gt`...), a pick (`then`/`else`) or a
 * text part list. This scans every .ts/.tsx under src and test (the compiler API's parse trees, object literals) and
 * every JSON fixture under test and perf, and fails with `file:line` (JSON: `file: path`).
 * ALLOWED is the only way out. It may only shrink: add nothing, and an entry nothing matches fails, so delete it. */
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import * as ast from "typescript/unstable/ast";
import { API } from "typescript/unstable/sync";

const ROOT = join(__dirname, "..");

/** An object that has `$` or `expr`: its own names (spreads aside), the key it sits under, whether it is a binding's member. */
interface Site { names: string[]; parentKey: string | null; inBinding: boolean }

const bare = (s: Site) => s.names.every((n) => n === "$");
const ALLOWED: { where: string; why: string; at: (s: Site) => boolean }[] = [
  { where: "src", why: "an image's source binds a state key: `loneKey` turns an icon's read into `{ $: key }` (asMdi)", at: (s) => bare(s) && s.parentKey === "src" },
  { where: "binding member", why: "a repeat's binding names the key it reads: `bound` prefixes each member's `$` with the tile id", at: (s) => bare(s) && s.inBinding },
  { where: "min, max or ease", why: "an energy link's motion value keeps its `$` with the range it maps (energy.ts `link`)", at: (s) => s.names.some((n) => ["min", "max", "ease"].includes(n)) },
];
const uses = ALLOWED.map(() => 0);

const FORMS = ["$", "expr"];
const PICK = ["then", "else"];
const PICKED = "an object with then or else: write a pick value string (value.ts)";
const LISTED = "a text list of strings and `$` parts: write one value string (value.ts)";

/** Why an object with `$` or `expr` is a leftover, or null where an ALLOWED entry covers it (and is counted as used). */
function leftover(s: Site, count: boolean): string | null {
  const hits = ALLOWED.map((a, i) => { const hit = a.at(s); if (hit && count) uses[i]++; return hit; });
  return hits.some(Boolean) ? null : `an object with ${s.names.filter((n) => FORMS.includes(n)).join(" and ")}: write a value string (value.ts)`;
}

const files = (dir: string, ends: string[]): string[] => readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
  e.name === "node_modules" ? [] : e.isDirectory() ? files(join(dir, e.name), ends) : ends.some((x) => e.name.endsWith(x)) ? [join(dir, e.name)] : []);

// --- .ts and .tsx: the parse tree's object literals ---------------------------------------------------------------

const nameOf = (p: ast.Node): string | null => {
  const n = "name" in p ? (p.name as ast.Node | undefined) : undefined;
  if (!n) return null;
  if (ast.isIdentifier(n) || ast.isStringLiteral(n) || ast.isNumericLiteral(n) || ast.isNoSubstitutionTemplateLiteral(n)) return n.text;
  return ast.isComputedPropertyName(n) && ast.isStringLiteral(n.expression) ? n.expression.text : null;
};

/** The property an expression is the value of, through a conditional, parentheses, a cast or a list. */
function keyOf(o: ast.Node): string | null {
  let n = o.parent;
  while (n && (ast.isConditionalExpression(n) || ast.isParenthesizedExpression(n) || ast.isAsExpression(n) || ast.isArrayLiteralExpression(n))) n = n.parent;
  return n && ast.isPropertyAssignment(n) ? nameOf(n) : null;
}

/** Whether `o` sits in a `binding` object, or in a statement that writes one. */
function inBinding(o: ast.Node): boolean {
  let holder: ast.Node | undefined;
  for (let n = o.parent; n && !holder; n = n.parent) {
    if (ast.isPropertyAssignment(n) && nameOf(n) === "binding") return true;
    if (ast.isReturnStatement(n) || ast.isVariableStatement(n) || ast.isExpressionStatement(n)) holder = n;
  }
  let writes = false;
  const look = (n: ast.Node): void => {
    if ((ast.isStringLiteral(n) && n.text === "binding") || (ast.isPropertyAssignment(n) && nameOf(n) === "binding")) writes = true;
    n.forEachChild(look);
  };
  if (holder) look(holder);
  return writes;
}

const isText = (n: ast.Node) => ast.isStringLiteral(n) || ast.isNoSubstitutionTemplateLiteral(n) || ast.isTemplateExpression(n);

function scanFile(sf: ast.SourceFile, where: string, out: string[]) {
  const at = (n: ast.Node, why: string) => out.push(`${where}:${sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1}: ${why}`);
  const visit = (n: ast.Node): void => {
    if (ast.isObjectLiteralExpression(n)) {
      const names = n.properties.map(nameOf).filter((x): x is string => x !== null);
      if (names.some((x) => PICK.includes(x))) at(n, PICKED);
      if (names.some((x) => FORMS.includes(x))) {
        const why = leftover({ names, parentKey: keyOf(n), inBinding: inBinding(n) }, true);
        if (why) at(n, why);
      }
      for (const p of n.properties) {
        if (!ast.isPropertyAssignment(p) || nameOf(p) !== "text" || !ast.isArrayLiteralExpression(p.initializer)) continue;
        const parts = p.initializer.elements;
        if (parts.some(isText) && parts.some((e) => ast.isObjectLiteralExpression(e) && e.properties.some((q) => nameOf(q) === "$"))) at(p, LISTED);
      }
    }
    n.forEachChild(visit);
  };
  visit(sf);
}

// --- JSON fixtures: the same, by path ----------------------------------------------------------------------------

const isObj = (v: unknown): v is Record<string, unknown> => v !== null && typeof v === "object" && !Array.isArray(v);

function scanJson(v: unknown, path: (string | number)[], where: string, out: string[], count: boolean) {
  const say = (why: string) => out.push(`${where}: ${path.join(".") || "(root)"}: ${why}`);
  if (Array.isArray(v)) return v.forEach((x, i) => scanJson(x, [...path, i], where, out, count));
  if (!isObj(v)) return;
  const names = Object.keys(v);
  if (names.some((x) => PICK.includes(x))) say(PICKED);
  if (names.some((x) => FORMS.includes(x))) {
    const keys = path.filter((x): x is string => typeof x === "string");
    const why = leftover({ names, parentKey: keys.at(-1) ?? null, inBinding: keys.at(-2) === "binding" }, count);
    if (why) say(why);
  }
  if (Array.isArray(v.text) && v.text.some((e) => typeof e === "string") && v.text.some((e) => isObj(e) && "$" in e)) say(LISTED);
  for (const [k, x] of Object.entries(v)) scanJson(x, [...path, k], where, out, count);
}

// -----------------------------------------------------------------------------------------------------------------

const found: string[] = [];
const foundJson: string[] = [];
let api: API | undefined;

beforeAll(() => {
  api = new API({ cwd: ROOT });
  const project = api.updateSnapshot({ openProject: join(ROOT, "tsconfig.json") }).getProjects()[0];
  for (const file of [...files(join(ROOT, "src"), [".ts", ".tsx"]), ...files(join(ROOT, "test"), [".ts", ".tsx"])]) {
    const sf = project.program.getSourceFile(file);
    if (sf) scanFile(sf, relative(ROOT, file), found);
    else found.push(`${relative(ROOT, file)}: not in tsconfig.json, so not scanned`);
  }
  for (const file of [...files(join(ROOT, "test"), [".json"]), ...files(join(ROOT, "perf"), [".json"])]) {
    scanJson(JSON.parse(readFileSync(file, "utf8")), [], relative(ROOT, file), foundJson, true);
  }
}, 60_000);
afterAll(() => api?.close());

describe("the old read forms are gone", () => {
  it("from every .ts and .tsx under src and test", () => expect(found).toEqual([]));

  it("from every JSON fixture under test and perf", () => expect(foundJson).toEqual([]));

  it("is told of each one that is left (the JSON walk, which shares the rules, on a sample)", () => {
    const sample = `[{"a": {"$": "k", "eq": 1}}, {"b": {"x": 1, "then": "y"}}, {"text": ["a ", {"$": "k"}]},
      {"binding": {"v": {"$": "k"}}, "src": {"$": "k"}, "motion": {"value": {"$": "k", "min": 0}}}, {"hidden": {"expr": "x"}}]`;
    const out: string[] = [];
    scanJson(JSON.parse(sample), [], "sample", out, false);
    expect(out).toEqual([
      "sample: 0.a: an object with $: write a value string (value.ts)",
      `sample: 1.b: ${PICKED}`,
      `sample: 2: ${LISTED}`,
      "sample: 2.text.1: an object with $: write a value string (value.ts)",
      "sample: 4.hidden: an object with expr: write a value string (value.ts)",
    ]);
  });

  it("keeps no allowance nothing uses", () => expect(ALLOWED.filter((_, i) => !uses[i]).map((a) => a.where)).toEqual([]));
});
