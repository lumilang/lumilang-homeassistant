/* Hovers past the schema's words; pictures are SVG data URIs, which lsp-client and VS Code render. @req WEB-12 */
import { findNodeAtLocation, getLocation } from "jsonc-parser";
import { EXPR_RULE_NAMES, isExprFunc, isRuleName, scanExpr } from "@lumilang/check/lumiexpr";
import { TOUCH, lumilangSchema, motionData } from "@lumilang/check";
import { exprSiteAt } from "@lumilang/check/lumilangwalk";
import { CONDITION_KEYS, TIMING_KEYS, whileCondition } from "@lumilang/check/looks";
import { COLOUR_KEYS, MODES, isColour, resolve, themeOf } from "./colour.js";
import { styleHome } from "./components.js";
import { funcDoc } from "./expr.js";
import { isStyleDecl, isStyleRef, plain, strOffset } from "./tree.js";
import { UNIT_DOCS, VALUE_FUNC_DOCS, braces, isValue, valueSites, wordAt } from "./value.js";

const cubic = (u, p1, p2) => 3 * (1 - u) ** 2 * u * p1 + 3 * (1 - u) * u * u * p2 + u ** 3;
/* LVGL's lv_cubic_bezier: y at the u where x(u) = t. */
const bezier = (x1, y1, x2, y2) => (t) => {
  let lo = 0, hi = 1, u = t;
  for (let k = 0; k < 32; k++) {
    u = (lo + hi) / 2;
    if (cubic(u, x1, x2) < t) lo = u; else hi = u;
  }
  return cubic(u, y1, y2);
};

/* lv_anim_path_bounce, in floats: [end, start, rate, falling, height] per part, in 1024ths of the time. */
const BOUNCE = [[408, 0, 2500 / 1024, true, 1], [614, 408, 5, false, 1 / 20], [819, 614, 5, true, 1 / 20],
  [921, 819, 10, false, 1 / 40], [Infinity, 921, 10, true, 1 / 40]];
function bounce(t) {
  const x = t * 1024;
  const [, start, rate, falling, height] = BOUNCE.find(([end]) => x < end);
  const u = Math.min(1, Math.max(0, ((x - start) * rate) / 1024));
  const v = falling ? 1 - u : u;
  return 1 - (3 * (1 - v) ** 2 * v * (500 / 1024) + 3 * (1 - v) * v * v * (800 / 1024) + v ** 3) * height;
}

/** motion.json's curves as panel/main/lumilang_prop.inc maps them onto LVGL's paths. */
export const CURVES = {
  linear: (t) => t, "ease-in": bezier(0.42, 0, 1, 1), "ease-out": bezier(0, 0, 0.58, 1),
  "ease-in-out": bezier(0.42, 0, 0.58, 1), "step-end": (t) => (t >= 1 ? 1 : 0),
  overshoot: bezier(341 / 1024, 0, 683 / 1024, 1300 / 1024), bounce,
};
const WORDS = {
  linear: "constant speed", "ease-in": "starts slow, arrives at full speed", "ease-out": "starts fast, settles gently",
  "ease-in-out": "slow at both ends", "step-end": "holds, then jumps at the end", overshoot: "runs past the target and settles back",
  bounce: "lands and bounces twice",
};

const image = (alt, svg) => `![${alt}](data:image/svg+xml;base64,${btoa(svg)})`;
const svg = (w, h, body) => `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">${body}</svg>`;
const INK = "#e8a060", RULE = "#8a8a8a";

export function plot(name) {
  const f = CURVES[name];
  const pts = Array.from({ length: 97 }, (_, k) => k / 96)
    .map((t) => `${(8 + t * 104).toFixed(1)},${(66 - f(t) * 50).toFixed(1)}`).join(" ");
  return image(`${name} curve`, svg(120, 80, `<path d="M8 66H112M8 16H112" stroke="${RULE}" stroke-dasharray="2 3"/>`
    + `<polyline points="${pts}" fill="none" stroke="${INK}" stroke-width="2"/>`));
}

export const curveDoc = (name, ms, note = "") => `**${name}** · ${ms} ms${note}\n\n${plot(name)}\n\n${WORDS[name]}`;

function roleDoc(role, ms = motionData.roles[role].ms) {
  const r = motionData.roles[role];
  if (role === "follow") return curveDoc(r.curve, `one update interval, at most ${r.cap_ms}`, " · the `follow` role");
  return curveDoc(r.curve, ms, ` · the \`${role}\` role`);
}

const swatch = (hex) => image(hex, svg(14, 14, `<rect x="0.5" y="0.5" width="13" height="13" rx="2" fill="${hex}" stroke="${RULE}"/>`));

function colourDoc(value, theme) {
  if (value.startsWith("#")) return `${swatch(value)} \`${value}\` in every theme`;
  const rows = MODES.map((m) => {
    const hex = resolve(value, theme.dir, m);
    return `${swatch(hex)} ${m === theme.mode ? `**${m}**` : m} \`${hex}\``;
  });
  return `**${value}** in ${theme.dir}\n\n${rows.join("  \n")}`;
}

const propLine = (theme, prefix = "") => ([k, v]) => {
  const hex = COLOUR_KEYS.has(k) && resolve(v, theme.dir, theme.mode);
  return hex ? `- \`${prefix}${k}\`: ${v} ${swatch(hex)} \`${hex}\`` : `- \`${prefix}${k}\`: ${JSON.stringify(v)}`;
};

const CONDITION = new Set(CONDITION_KEYS);
const TIMING = new Set(TIMING_KEYS);

/* `owner`: the component defining the style, null the document, undefined an inline style. */
function styleDoc(name, body, theme, owner) {
  if (!body || typeof body !== "object") return null;
  const where = owner === undefined ? "" : owner === null ? " · defined in the document" : ` · defined in component \`${owner}\``;
  const own = Object.entries(body).filter(([k]) => k !== "when" && k !== "while").map(propLine(theme));
  const looks = (Array.isArray(body.while) ? body.while : []).flatMap((en) => Object.entries(en || {})
    .filter(([k]) => !CONDITION.has(k) && !TIMING.has(k)).map(propLine(theme, `while ${whileCondition(en)}: `)));
  const when = Object.entries(body.when || {}).map(([cls, p]) => `- when \`${cls}\`: ${Object.entries(p).map(([k, v]) => `${k} ${JSON.stringify(v)}`).join(", ")}`);
  return [`**class \`${name}\`** (${theme.dir} ${theme.mode})${where}`, "", ...own, ...looks, ...when].join("\n");
}

/* @req UI-66 - one `while` entry: how it layers, its timing, and its look beside the base it covers. */
const STILL = Object.entries(motionData.classes).filter(([k, v]) => k !== "_" && !v.animate).map(([k]) => k).join(", ");
function whileDoc(en, owner, theme) {
  const r = motionData.roles;
  const ms = Number.isInteger(en.duration) ? `${en.duration} ms` : null;
  const timing = en.state === "pressed" && !ms
    ? `press_down ${r.press_down.ms} ms in, press_up ${r.press_up.ms} ms ${r.press_up.curve} out`
    : `${ms ?? `the state role, ${r.state.ms} ms ${r.state.curve},`} in and out`;
  const loop = Number.isInteger(en.repeat) ? (en.repeat === -1 ? "; repeats while it holds" : `; ${en.repeat} passes, then held`) : "";
  const body = Object.entries(en).filter(([k]) => !CONDITION.has(k) && !TIMING.has(k));
  const base = body.filter(([k]) => owner && k in owner).map(([k]) => [k, owner[k]]);
  return [`**while \`${whileCondition(en)}\`** · layered in list order: a later entry wins the properties it names`, "",
    `${timing}${loop}; snaps on ${STILL}.`, "",
    ...body.map(propLine(theme)), ...(base.length ? ["", "beneath:", ...base.map(propLine(theme))] : [])].join("\n");
}

const polar = (deg, r) => [40 + r * Math.cos((deg * Math.PI) / 180), 40 + r * Math.sin((deg * Math.PI) / 180)].map((v) => v.toFixed(1));

function angleDoc(deg) {
  const [x, y] = polar(deg, 30);
  const large = ((deg % 360) + 360) % 360 > 180 ? 1 : 0;
  return `**${deg}°**, clockwise from three o'clock\n\n${image(`${deg} degrees`, svg(80, 80,
    `<circle cx="40" cy="40" r="30" fill="none" stroke="${RULE}"/><path d="M40 40H70" stroke="${RULE}" stroke-dasharray="2 3"/>`
    + `<path d="M70 40A30 30 0 ${large} 1 ${x} ${y}" fill="none" stroke="${INK}" stroke-width="1.5"/>`
    + `<path d="M40 40L${x} ${y}" stroke="${INK}" stroke-width="2"/>`))}`;
}

function radiusDoc(r) {
  return `**${r}** of 50: ${Math.round(r * 2)}% of the way from the box's centre to its edge\n\n${image(`radius ${r}`, svg(80, 80,
    `<rect x="4" y="4" width="72" height="72" fill="none" stroke="${RULE}"/>`
    + `<circle cx="40" cy="40" r="${(r * 0.72).toFixed(1)}" fill="none" stroke="${INK}" stroke-width="1.5"/><circle cx="40" cy="40" r="1.5" fill="${RULE}"/>`))}`;
}

function rotateDoc(deg) {
  return `**${deg}°**, turned clockwise about the centre of the shape's box\n\n${image(`turned ${deg} degrees`, svg(80, 80,
    `<rect x="4" y="4" width="72" height="72" fill="none" stroke="${RULE}"/><path d="M16 40H64" stroke="${RULE}" stroke-dasharray="2 3"/>`
    + `<path d="M16 40H64M54 32L64 40L54 48" fill="none" stroke="${INK}" stroke-width="2" transform="rotate(${deg} 40 40)"/>`))}`;
}

function bindingOf(data, name) {
  let found;
  JSON.stringify(data, (k, v) => {
    if (k === "binding" && v && typeof v === "object" && v[name]?.$) found ??= v[name].$;
    return v;
  });
  return found;
}

/* The value the innermost `shapes` group on `path` computes by this name, or undefined. @req UI-59 */
function groupValueAt(data, path, name) {
  let node = data, found;
  for (const seg of path) {
    node = node?.[seg];
    const b = node?.type === "shapes" ? node.binding : null;
    if (b && typeof b === "object" && Object.hasOwn(b, name)) found = b[name];
  }
  return found;
}

/* `asKey`: a word of a value string that is no call, so a key by the name of a function is a key. */
function valueDoc(c, name, group, asKey = false) {
  if (isRuleName(name)) return `\`${name}\`: ${EXPR_RULE_NAMES[name]}`;
  if (!asKey && isExprFunc(name)) return funcDoc(name);
  if (group) return `**${name}**: computed once per update by its \`shapes\` group from \`${typeof group === "string" ? group : group.expr ?? group.$ ?? JSON.stringify(group)}\`${group.ease ? ", eased" : ""}`;
  const shown = (v) => { const s = JSON.stringify(v); return s.length > 120 ? `${s.slice(0, 117)}...` : s; };
  const over = bindingOf(c.data, name);
  if (over) return `**${name}**: a repeat binding over \`${over}\`${c.state && over in c.state ? ` = \`${shown(c.state[over])}\`` : ""}`;
  if (!c.state) return `**${name}**: no state is known for this document`;
  return name in c.state ? `**${name}** = \`${shown(c.state[name])}\`` : `**${name}** is not in the state`;
}

/* The word of a value string under the cursor: a key, a function, a unit, or the class a quoted text names. */
function valueStringDoc(h) {
  const s = h.value;
  let k = 0;
  while (k < s.length && strOffset(h.c.text, h.node, k + 1) <= h.offset) k++;
  const w = braces(s).map((b) => wordAt(b, k)).find(Boolean);
  if (!w) return null;
  const word = s.slice(w.at, w.end);
  if (w.type === "call") return Object.hasOwn(VALUE_FUNC_DOCS, word) ? funcDoc(word, VALUE_FUNC_DOCS) : null;
  if (w.type === "name") {
    const group = valueSites(h.c.data).get(JSON.stringify(h.path))?.scope.shapes?.has(word) ? groupValueAt(h.c.data, h.path, word) : undefined;
    return valueDoc(h.c, word, group, true);
  }
  if (w.type === "number") {
    const [, amount, unit] = /^([\d.]*)(.*)$/.exec(word);
    if (!Object.hasOwn(UNIT_DOCS, unit)) return null;
    const dpi = unit === "mm" && h.c.board?.dpi;
    return dpi ? `**${amount} mm** = ${Math.round((parseFloat(amount) * dpi) / 25.4)} px on this board (${dpi} dpi)` : `**${word}**: ${UNIT_DOCS[unit]}`;
  }
  if (w.type === "string" && isStyleRef(h.path)) {
    const name = word.slice(1, -1), home = h.c.data && styleHome(h.c.data, h.path, name);
    return home && styleDoc(name, home.body, themeOf(h.c.theme), home.owner);
  }
  return null;
}

function exprName(c, str, offset, points) {
  let k = 0;
  while (k < str.value.length && strOffset(c.text, str, k + 1) <= offset) k++;
  return scanExpr(str.value, points).refs.find((r) => r.at <= k && k < r.end)?.name;
}

const ANGLES = new Set(["angle", "from", "to", "min-angle", "max-angle"]);

const DRAG_AXIS = {
  x: ["the finger's travel across the box", "to-right"], y: ["the finger's travel down the box", "to-bottom"],
  angle: ["the finger's angle round the box's centre", "clockwise"], radius: ["the finger's distance from the centre", "outward"],
};

/* An angle part is a knob, dragged up and down, unless it circles or a radius part is beside it. @req UI-68 */
const isKnob = (part, p, drag) => part === "angle" && p?.gesture !== "circle" && !("radius" in drag);

/* The gesture range a drag part reads over, in words. */
function dragRange(part, p, drag) {
  const ring = drag.zone?.ring;
  if (isKnob(part, p, drag)) return `${p.travel ?? "40mm (default)"}`;
  if (p.travel && drag.mode === "relative") return `${p.travel} of finger travel`;
  if (part === "radius") return `radius ${ring?.inner ?? drag["min-radius"] ?? DEAD_ZONE} to ${ring?.outer ?? drag["max-radius"] ?? (ring ? "the box's edge" : 50)}`;
  if (part !== "angle") return "the box";
  const full = p["min-angle"] === undefined || p["min-angle"] === p["max-angle"];
  if (full) return drag.mode === "relative" ? "270° of turn" : "a full turn";
  return `${p["min-angle"]}° to ${p["max-angle"]}°, clockwise`;
}

// panel/main/lumilang_drag.inc's defaults, stated in SPEC.md section 6's table.
const DEAD_ZONE = "max(3mm, 25% of the outer radius)";
const mmOf = (v) => (typeof v === "string" && /^\d+(\.\d+)?mm$/.test(v) ? parseFloat(v) : null);

/* Where a drag node reads the finger: its slop, grab area and dead zone, stated or default. @req UI-57 */
function dragZoneDoc(node) {
  const drag = node.drag;
  const [w, h] = [mmOf(node.width), mmOf(node.height)];
  const side = w !== null && h !== null ? Math.min(w, h) : null;
  const pad = drag.zone?.pad ?? (side === null ? `enough to make the shorter side ${TOUCH.min_target_mm}mm (default)`
    : `${Math.max(0, (TOUCH.min_target_mm - side) / 2).toFixed(1)}mm (default: the shorter side to ${TOUCH.min_target_mm}mm)`);
  const out = [`**drag** slop ${drag.slop ?? "2mm (default)"}`, "", `grab area: the box plus ${pad}`];
  if ("radius" in drag || ("angle" in drag && !isKnob("angle", drag.angle, drag))) {
    const ring = drag.zone?.ring;
    const outer = mmOf(ring?.outer) ?? (side === null ? null : side / 2);
    const dflt = outer === null ? DEAD_ZONE : `${Math.max(3, outer / 4).toFixed(1)}mm (default: ${DEAD_ZONE})`;
    const inner = ring?.inner ?? (drag["min-radius"] !== undefined ? `radius ${drag["min-radius"]} of 50` : dflt);
    out.push("", `centre dead zone: ${inner}`);
  }
  return out.join("\n");
}

/* The value at 0, 50 and 100% of a drag part's gesture, snapped as a release is. */
function dragValues(p, flip) {
  const snap = (v) => (p.step ? Math.round((v - p.min) / p.step) * p.step + p.min : v);
  const at = (f) => snap(p.min + (flip ? 1 - f : f) * (p.max - p.min));
  const step = p.step ? ` (snapped to ${p.step} on release)` : "";
  return `0% → ${at(0)}, 50% → ${at(0.5)}, 100% → ${at(1)}${step}`;
}

/* A drag part: what it reads, over what, and where its value lands. @req UI-57 */
function dragDoc(part, p, drag) {
  if (typeof p?.min !== "number" || typeof p.max !== "number") return null;
  const knob = isKnob(part, p, drag), [reads, dflt] = knob ? ["the finger's height, up to raise", undefined] : DRAG_AXIS[part];
  const head = `**drag.${part}** writes \`${p.set}\` from ${reads} (${knob ? "relative" : drag.mode ?? "absolute"}), over ${dragRange(part, p, drag)}`;
  return [head, "", dragValues(p, !knob && (p.direction ?? dflt) !== dflt)].join("\n");
}

const VALUE_HOVERS = [
  [(h) => h.key === "timing-function" && CURVES[h.value], (h) => curveDoc(h.value, h.parent?.duration ?? 300)],
  [(h) => h.key === "ease" && h.value === "follow", () => roleDoc("follow")],
  [(h) => h.key === "kind" && h.value === "reveal", () => roleDoc("reveal")],
  [(h) => h.key === "$" && typeof h.value === "string" && !h.value.startsWith("."), (h) => valueDoc(h.c, h.value)],
  [(h) => h.key === "expr" && typeof h.value === "string", (h) => {
    const name = exprName(h.c, h.node, h.offset, h.path.includes("points"));
    const site = name && h.c.data && exprSiteAt(h.c.data, h.path.slice(0, -1));
    return name && valueDoc(h.c, name, site?.scope.shapes?.has(name) ? groupValueAt(h.c.data, h.path, name) : undefined);
  }],
  [(h) => h.key !== "expr" && isValue(h.value), valueStringDoc],
  [(h) => COLOUR_KEYS.has(h.key) && isColour(h.value), (h) => colourDoc(h.value, themeOf(h.c.theme))],
  [(h) => isStyleRef(h.path) && typeof h.value === "string", (h) => {
    const home = h.c.data && styleHome(h.c.data, h.path, h.value);
    return home && styleDoc(h.value, home.body, themeOf(h.c.theme), home.owner);
  }],
  [(h) => ANGLES.has(h.key) && typeof h.value === "number", (h) => angleDoc(h.value)],
  [(h) => h.key === "radius" && typeof h.value === "number", (h) => radiusDoc(h.value)],
  [(h) => h.key === "rotate" && typeof h.value === "number", (h) => rotateDoc(h.value)],
  [(h) => h.c.board?.dpi && /^\d+(\.\d+)?mm$/.test(h.value), (h) => {
    const mm = parseFloat(h.value);
    return `**${mm} mm** = ${Math.round((mm * h.c.board.dpi) / 25.4)} px on this board (${h.c.board.dpi} dpi)`;
  }],
];

/* On a `while` entry's condition key: its doc, beside the base of the class (or node) holding it. */
function whileHover(h) {
  const i = h.path.length - 3;
  if (i < 0 || h.path[i] !== "while" || !CONDITION.has(h.key)) return null;
  let owner = h.c.data;
  for (const k of h.path.slice(0, i)) owner = owner?.[k];
  const en = owner?.while?.[h.path[i + 1]];
  return en && typeof en === "object" ? whileDoc(en, owner, themeOf(h.c.theme)) : null;
}

const KEY_HOVERS = [
  [(h) => h.key === "drag" && typeof h.parent?.drag === "object", (h) => dragZoneDoc(h.parent)],
  [(h) => h.path[h.path.length - 2] === "drag" && h.key in DRAG_AXIS, (h) => dragDoc(h.key, h.parent?.[h.key], h.parent)],
  [(h) => h.key === "transition-property", (h) => roleDoc("state", h.parent?.["transition-duration"])],
  [() => true, whileHover],
  [(h) => isStyleDecl(h.path), (h) => styleDoc(h.key, h.parent?.[h.key], themeOf(h.c.theme), h.path.length === 4 ? h.path[1] : null)],
  [(h) => h.key === "style" && typeof h.parent?.type === "string", (h) => styleDoc("inline", h.parent.style, themeOf(h.c.theme))],
];

export function richHover(c, offset) {
  const loc = getLocation(c.text, offset);
  if (!loc.previousNode) return null;
  const path = loc.path;
  const parentNode = c.tree && findNodeAtLocation(c.tree, path.slice(0, -1));
  const h = { c, path, offset, key: path[path.length - 1], node: loc.previousNode, value: loc.previousNode.value, parent: plain(parentNode) };
  for (const [test, doc] of loc.isAtPropertyKey ? KEY_HOVERS : VALUE_HOVERS) {
    const md = test(h) && doc(h);
    if (md) return { markdown: md, node: loc.previousNode };
  }
  return null;
}
