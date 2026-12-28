/* Theme tokens are names a firmware's theme contract provides, not words of the format (display-fleet
 * #1440, FMT-8, FMT-9). theme-contract.json is the panel's; lumilang.schema.json's colour and font enums are
 * its names, and schemaFor() swaps in another firmware's. */

import * as jsonSchemaLibrary from "json-schema-library";
import { contractShape, themeContract, themeContractShape } from "#data";
import { entryFor, nearest, optionsText } from "./lumilangwords.js";
import { pointerOfPath } from "./fixops.js";

const Draft07 = jsonSchemaLibrary.Draft07 || jsonSchemaLibrary.default.Draft07;

/* The schema's keys whose value is a colour or a font, read off the schema itself, once per schema. */
const slotCache = new WeakMap();
function slotKeys(schema) {
  if (slotCache.has(schema)) return slotCache.get(schema);
  const keys = { color: new Set(), font: new Set() };
  const refs = (n, d = 0) => (!n || typeof n !== "object" || d > 6 ? []
    : [n.$ref, ...["oneOf", "anyOf", "allOf"].flatMap((k) => (n[k] || []).flatMap((a) => refs(a, d + 1)))].filter(Boolean));
  const walk = (n) => {
    if (Array.isArray(n)) return n.forEach(walk);
    if (!n || typeof n !== "object") return;
    for (const [k, v] of Object.entries(n.properties || {})) {
      for (const r of refs(v)) {
        if (r === "#/$defs/colour" || r === "#/$defs/fixed_colour") keys.color.add(k);
        if (r === "#/$defs/font") keys.font.add(k);
      }
    }
    Object.values(n).forEach(walk);
  };
  walk(schema);
  slotCache.set(schema, keys);
  return keys;
}

/** The token names of `type` a contract provides, aliases included. */
export function names(contract, type) {
  const own = Object.keys(contract.tokens).filter((k) => contract.tokens[k].type === type);
  return [...own, ...Object.keys(contract.aliases || {}).filter((a) => contract.tokens[contract.aliases[a]]?.type === type)];
}

const swapped = new WeakMap();
/** lumilang.schema.json with its colour and font enums the contract's names; the same object for the panel's. */
export function schemaFor(schema, contract) {
  const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
  const colour = schema.$defs.colour.oneOf.find((a) => a.enum);
  if (same(colour.enum, names(contract, "color")) && same(schema.$defs.font.enum, names(contract, "font"))) return schema;
  if (!swapped.has(contract)) {
    const s = structuredClone(schema);
    for (const kind of ["colour", "fixed_colour"]) s.$defs[kind].oneOf.find((a) => a.enum).enum = names(contract, "color");
    s.$defs.font.enum = names(contract, "font");
    swapped.set(contract, s);
  }
  return swapped.get(contract);
}

let shape = null;
/** What is wrong with a contract file, as messages; [] for a sound one: theme-contract.schema.json's
 * shape, then what a schema cannot say. */
export function contractProblems(c) {
  if (!shape) {
    shape = new Draft07(themeContractShape);
    shape.addRemoteSchema("contract.schema.json", contractShape);
  }
  const out = shape.validate(c).map((e) => `${e.data?.pointer ?? ""} ${e.message}`.trim());
  if (out.length) return out;
  if (!c.changelog.some((e) => e.version === c.version)) out.push(`version ${c.version} has no changelog entry`);
  for (const [k, t] of Object.entries(c.tokens)) {
    if (t.since > c.version) out.push(`'${k}': since ${t.since} is past version ${c.version}`);
    if (!c.contracts[t.contract]) out.push(`'${k}': no contracts group '${t.contract}'`);
  }
  for (const [a, to] of Object.entries(c.aliases || {})) {
    if (!c.tokens[to]) out.push(`alias '${a}' names '${to}', which is no token`);
    if (c.tokens[a]) out.push(`alias '${a}' is a token too`);
  }
  return out;
}

/* What a colour key paints: text, a ground under other things, or a line; null when the key names none of these. */
function colourRole(key) {
  if (key === "color" || key.endsWith("text-color")) return "text";
  if (key.startsWith("background") || key === "gradient-to") return "ground";
  if (/border|outline|stroke|divider/.test(key)) return "line";
  return null;
}

/* A colour word's fix for the role its key paints, and for text the token that reads on the ground beneath it (the
 * nearest `background-color` up the document): white text on an accent button is on-accent, not fg. */
function colourByRole(entry, slot, doc, segs, pool) {
  const role = colourRole(slot);
  if (!entry?.by_role || !role) return null;
  if (role === "text" && entry.on_ground) {
    for (let depth = segs.length - 1; depth >= 0; depth--) {
      const holder = at(doc, segs.slice(0, depth).join("/"));
      const ground = holder && typeof holder === "object" ? holder["background-color"] ?? holder.style?.["background-color"] : undefined;
      if (typeof ground !== "string") continue;
      const on = entry.on_ground[ground];
      if (on && pool.includes(on)) return `Write "${on}": the text colour that reads on ${ground}`;
      break;
    }
  }
  return entry.by_role[role] ?? null;
}

const at = (doc, path) => path.split("/").reduce((o, k) => (o && typeof o === "object" ? o[k] : undefined), doc);
const PARTS = new Set(["to", "from", "then", "else"]);

/** Words the schema's "matches none" at a colour or font slot holding a name as what the contract
 * says about the name: another type's token, or none, with the nearest one. */
export function explainTokens(schema, contract, doc, problems) {
  const slots = slotKeys(schema);
  const known = (v, type) => contract.tokens[contract.aliases?.[v] ?? v]?.type === type;
  for (const f of problems) {
    if (f.rule !== "schema" || typeof f.path !== "string") continue;
    const segs = f.path.split("/");
    const [key, up] = [segs[segs.length - 1], segs[segs.length - 2]];
    const type = slots.font.has(key) ? "font" : slots.color.has(key) || (PARTS.has(key) && slots.color.has(up)) ? "color" : null;
    const v = at(doc, f.path);
    /* A look's or a tint's parts: the finding sits on the whole value. */
    const name = [v, ...(v && typeof v === "object" ? [...PARTS].map((p) => v[p]) : [])]
      .find((x) => typeof x === "string" && !x.startsWith("#") && !known(x, type));
    if (!type || !name) continue;
    const other = contract.tokens[contract.aliases?.[name] ?? name]?.type;
    const pool = names(contract, type);
    const entry = entryFor(type === "color" ? "colour" : "font", name);
    const written = entry?.replace !== undefined && pool.includes(entry.replace) ? entry.replace : null;
    const named = contract === themeContract ? "" : ` (${contract.name} v${contract.version})`;   // another firmware's contract is named, the panel's is the default
    const roleFix = type === "color" ? colourByRole(entry, PARTS.has(key) ? up : key, doc, segs, pool) : null;
    const what = other ? `'${name}' is a ${other} name in the theme${named}, not a ${type === "color" ? "colour" : type}` : `'${name}' is not a ${type === "color" ? "colour" : "font"} in the theme${named}`;
    f.message = `${what}: ${f.message.slice(f.message.indexOf(": ") + 2)}`;
    const near = written || entry?.use ? null : nearest(name, pool);
    f.fix = written ? `Write '${written}'` : roleFix ?? entry?.use ?? (near ? `Did you mean '${near}'?` : type === "color" ? `Use a #rrggbb value or one of ${optionsText(pool)}` : `Use one of ${optionsText(pool)}`);
    const pointer = written && v === name ? pointerOfPath(doc, f.path) : null;
    if (pointer) Object.assign(f, { fix_ops: [{ op: "replace", path: pointer, value: written }], fix_safe: entry.safe === true });
  }
}
