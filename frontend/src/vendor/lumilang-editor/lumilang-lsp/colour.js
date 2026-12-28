/* Colour tokens as theme.py derives them, and contrast as theme.py grades it. @req WEB-12 */
import { DiagnosticSeverity } from "vscode-languageserver";
import { lumilangSchema } from "@lumilang/check";
import TOKENS from "./tokens.js";
import { prop, span, val } from "./tree.js";

export const COLOUR_KEYS = new Set(Object.entries(lumilangSchema.$defs.style.properties)
  .filter(([, p]) => p.$ref === "#/$defs/colour").map(([k]) => k));
export const MODES = ["dark", "light", "night"];
const HEX = /^#[0-9a-fA-F]{6}$/;

export const themeOf = (t) => ({
  dir: TOKENS.themes[t?.dir] ? t.dir : TOKENS.default.direction,
  mode: MODES.includes(t?.mode) ? t.mode : TOKENS.default.mode,
});

export const isColour = (v) => typeof v === "string" && (HEX.test(v) || v in TOKENS.themes[TOKENS.default.direction].dark);

export function resolve(value, dir, mode) {
  if (typeof value !== "string") return null;
  return HEX.test(value) ? value.toLowerCase() : TOKENS.themes[dir]?.[mode]?.[value] ?? null;
}

export const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));

/** theme.py's apca(): Lc, negative for light text on a dark ground. */
export function apca(txt, bg) {
  const Y = (hex) => {
    const [r, g, b] = rgb(hex).map((v) => (v / 255) ** 2.4);
    const y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b;
    return y < 0.022 ? y + (0.022 - y) ** 1.414 : y;
  };
  const yt = Y(txt), yb = Y(bg);
  if (yb > yt) {
    const s = (yb ** 0.56 - yt ** 0.57) * 1.14;
    return s < 0.1 ? 0 : (s - 0.027) * 100;
  }
  const s = (yb ** 0.65 - yt ** 0.62) * 1.14;
  return s > -0.1 ? 0 : (s + 0.027) * 100;
}

// An ungraded pair takes the lowest floor the model sets this colour, else its catch-all or text-on-fill floor.
const floorOf = (txt, bg, mode) => {
  const table = TOKENS.floors[mode === "night" ? "night" : "colour"];
  const [a, b] = [txt, bg];
  if (table[`${a}/${b}`]) return table[`${a}/${b}`][0];
  const own = Object.entries(table).filter(([p]) => p.startsWith(`${a}/`)).map(([, f]) => f[0]);
  return own.length ? Math.min(...own) : (table["*"] || table["on-accent/accent"])[0];
};

function worst(txt, bg) {
  let low = null;
  for (const dir of Object.keys(TOKENS.themes)) {
    for (const mode of MODES) {
      const a = resolve(txt, dir, mode), b = resolve(bg, dir, mode);
      if (!a || !b) continue;
      const lc = Math.abs(apca(a, b)), floor = floorOf(txt, bg, mode);
      if (lc < floor && (!low || floor - lc > low.floor - low.lc)) low = { dir, mode, lc, floor };
    }
  }
  return low;
}

const plainRefs = (s) => (s?.type === "string" ? [s.value]
  : s?.type === "array" ? s.children.filter((x) => x.type === "string").map((x) => x.value) : []);

export function styled(classes, node, key) {
  const own = val(node, key) ?? val(val(node, "style"), key);
  if (own?.type === "string") return own.value;
  return plainRefs(val(node, "class")).reduce((v, r) => (typeof classes?.[r]?.[key] === "string" ? classes[r][key] : v), null);
}

export function contrast(c, node, scope) {
  const text = prop(node, "text");
  if (!text) return null;
  const classes = c.data?.classes;
  const [own, colour] = [styled(classes, node, "background-color"), styled(classes, node, "color")];
  if (val(node, "type")?.value === "button" && !(own && colour)) return null;
  if (scope.parents.some((p) => val(p, "camera"))) return null;   // a camera group's own 3D shading, not a background chain
  const behind = own || scope.parents.map((p) => styled(classes, p, "background-color")).filter(Boolean).pop();
  if (!behind && scope.body) return null;   // what lies behind a body is its instance's parent
  const bg = behind || "bg";
  const txt = colour || "fg";
  const low = worst(txt, bg);
  if (!low) return null;
  return {
    range: span(c.doc, val(node, "class") || text.children[0]), severity: DiagnosticSeverity.Warning, source: "lumilang-lsp", code: "contrast",
    message: `'${txt}' text on '${bg}' has contrast Lc ${low.lc.toFixed(1)} in ${low.dir} ${low.mode}, under the theme's ${low.floor}: it is hard to read. Use a text colour the theme pairs with '${bg}'.`,
  };
}
