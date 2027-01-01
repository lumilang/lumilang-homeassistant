/* The checker the code editor carries (vendor/lumilang-editor): the designs this repository keeps as fixtures get the findings
 * recorded in editorchecker.json, and a colour picked by the state on a 3D solid is no error. A new pin that changes a
 * finding fails here: look at it, then rewrite the file with `UPDATE_FINDINGS=1 npx vitest run editorchecker`. */
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { TextDocument } from "vscode-languageserver-textdocument";
import { describe, expect, it } from "vitest";
import { diagnose } from "../src/vendor/lumilang-editor/lumilang-lsp/lsp.js";

const FIXTURES = "../tests/fixtures", RECORD = "test/editorchecker.json";

const findings = (document: unknown, state: Record<string, unknown> = {}): string[] => {
  const text = JSON.stringify(document, null, 1);
  return diagnose(TextDocument.create("file:///screen.lumi.json", "json", 0, text), { state })
    .map((d: any) => `${d.severity} ${d.code ?? ""} ${d.range.start.line}:${d.range.start.character}`).sort();
};

/** Every LumiLang document anywhere inside the fixtures, named by file and path. */
function designs(): [string, any, any][] {
  const out: [string, any, any][] = [];
  const walk = (name: string, value: any, state: any) => {
    if (!value || typeof value !== "object") return;
    if (value.lumilang !== undefined && value.root) { out.push([name, value, state]); return; }
    for (const [key, each] of Object.entries(value)) walk(`${name}/${key}`, each, (value as any).state ?? state);
  };
  for (const file of (readdirSync(FIXTURES, { recursive: true }) as string[]).filter((f) => f.endsWith(".json")).sort()) {
    walk(file, JSON.parse(readFileSync(`${FIXTURES}/${file}`, "utf8")), {});
  }
  return out;
}

describe("the editor's checker", () => {
  it("gives the designs kept here the findings it gave before", { timeout: 120_000 }, () => {
    const now = Object.fromEntries(designs().map(([name, document, state]) => [name, findings(document, state)]));
    expect(Object.keys(now).length).toBeGreaterThan(0);
    if (process.env.UPDATE_FINDINGS) writeFileSync(RECORD, `${JSON.stringify(now, null, 1)}\n`);
    expect(now).toEqual(JSON.parse(readFileSync(RECORD, "utf8")));
  });

  it("takes a colour picked by the state on a 3D solid", () => {
    const document = { lumilang: 1, id: "room", root: { type: "box", width: "fill", height: "fill", children: [
      { type: "shapes", at: [50, 50], width: "100%", height: "100%", camera: { angle: 25, pitch: 45, scale: [8, 8], at: [50, 50] }, children: [
        { type: "cuboid", id: "floor", position: [0, 0, 0], size: [6, 4, 0.3], style: { "fill-color": "{bath == 1 ? '#f2b84b' : '#2a3344'}" } }] }] } };
    expect(findings(document, { bath: 0 }).filter((f) => f.startsWith("1 ") || f.startsWith("error "))).toEqual([]);
  });
});
