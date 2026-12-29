// @vitest-environment node
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(__dirname, "..", "src");
const files = (dir: string): string[] => readdirSync(dir).flatMap((f) => (statSync(join(dir, f)).isDirectory() ? files(join(dir, f)) : [join(dir, f)]));

describe("look.md acceptance", () => {
  it("has no hex colours: every colour comes from an HA variable (or is mixed from them)", () => {
    // src/compile is the panel's compiler (theme.py's built-ins for a panel's document), src/vendor lumilang-theme's, and
    // src/setup/remix.ts the seeds of the panel themes the setup's swatches make, src/connect/scarf-hare.lumi.json the waiting game's
    // own document (art, not a role: LumiLang's hex literal).
    const panels = [...["compile", "vendor"].map((d) => join("src", d) + "/"), join("src", "setup", "remix.ts"), join("src", "connect", "scarf-hare.lumi.json")];
    for (const f of files(SRC).filter((x) => !panels.some((d) => x.includes(d)))) {
      const text = readFileSync(f, "utf-8");
      const hex = text.match(/#[0-9a-fA-F]{3,8}\b/g);
      expect(hex, f).toBeNull();
    }
  });
  it("names no font family: type is HA's", () => {
    for (const f of files(SRC)) {
      const text = readFileSync(f, "utf-8");
      for (const m of text.matchAll(/font-family:\s*([^;"`]+)/g)) expect(m[1].trim(), f).toBe("inherit");
    }
  });
  it("shows no English that bypasses the translations", () => {
    // Words in JSX text, and in labels a person reads, must come from t(); symbols and units may stay.
    const words = /[A-Za-z]{2,}/;
    for (const f of files(SRC).filter((x) => x.endsWith(".tsx"))) {
      const text = readFileSync(f, "utf-8").replace(/\{\/\*[\s\S]*?\*\/\}/g, "");
      for (const m of text.matchAll(/\b(aria-label|title|placeholder|alt)="([^"]*)"/g)) expect(words.test(m[2]) ? `${m[1]}="${m[2]}"` : "", f).toBe("");
      for (const m of text.matchAll(/(?<![=-])>\s*([A-Za-z][A-Za-z ,'’!?:-]*[A-Za-z!?])\s*</g)) expect(m[1], f).toBe("");
    }
  });
});
