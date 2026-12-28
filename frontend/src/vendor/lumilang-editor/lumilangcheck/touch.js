/* TOUCH.md rules 1 and 3 on what a document states without drawing it: a touch area (the box grown by the engine's or
 * the stated pad) under the floor, and tap targets a stated gap or `at` puts too close. Percent, `fill`, hugging text
 * and scrolling are laid out by the renderer and left to it (its checks use touch.json's numbers too). @req UI-2 */
import { classConditions, walkDoc } from "./lumilangwalk.js";
import { touchData } from "#data";

export const TOUCH = touchData;

const UNKNOWN = { value: undefined };
const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const MILLIMETRES = /^([0-9]+(?:\.[0-9]+)?)mm$/;

/** Millimetres as device pixels, rounded up with the floor's tolerance. */
const pixelsOf = (millimetres, dpi) => Math.ceil((millimetres * dpi) / 25.4 - TOUCH.round_slack_px);
/* Rounded down to a tenth, so a length under the floor never reads as the floor. */
const millimetresOf = (pixels, dpi) => Math.floor(((pixels * 25.4) / dpi) * 10) / 10;

/* The key's one stated value and where it was written: the node itself, else the one plain class naming it; null where
 * it is stated nowhere. A size-class patch, a conditional class, or two classes with different values make it unknown (`undefined`). */
function stated(node, key, classes) {
  const patched = (body) => Object.values(isObj(body.when) ? body.when : {}).some((patch) => isObj(patch) && key in patch);
  if (patched(node)) return UNKNOWN;
  const own = key in node ? { value: node[key], from: null } : null;
  if (node.class === undefined) return own;
  const plain = [], conditional = [];
  const flat = (ref, into) => (typeof ref === "string" ? into.push(ref) : Array.isArray(ref) && ref.forEach((item) => flat(item, into)));
  flat(node.class, plain);
  for (const [condition] of classConditions(node.class)) flat([condition.then, condition.else], conditional);
  const bodies = [...plain, ...conditional].filter((name) => isObj(classes[name]));
  if (bodies.some((name) => patched(classes[name]) || (conditional.includes(name) && key in classes[name]))) return UNKNOWN;
  const setting = bodies.filter((name) => key in classes[name]);
  if (own || !setting.length) return own;
  const values = new Set(setting.map((name) => JSON.stringify(classes[name][key])));
  return values.size > 1 ? UNKNOWN : { value: classes[setting[0]][key], from: setting[0] };
}

const PRESSES = ["tap", "hold", "repeat", "change"];
const isTarget = (node) => isObj(node) && ((isObj(node.on) && PRESSES.some((press) => press in node.on)) || isObj(node.drag));
/* A target the document has not excused (a `note`, TOUCH.md 17) and nothing may take away: a bound `hidden` or `disabled` might. */
const counted = (node) => isTarget(node) && (node.hidden ?? false) === false && (node.disabled ?? false) === false && !("note" in node);
const name = (node, fallback) => (typeof node.id === "string" ? `'${node.id}'` : fallback);
/* Millimetres to two decimals, rounded up, so a shortfall never reads as none. */
const hundredthsUp = (millimetres) => Math.ceil(millimetres * 100 - 1e-9) / 100;

/* A node's stated `zone.pad` (`drag.zone.pad` on a drag): undefined where none is, null where it cannot be known here. */
function statedPad(node, classes, dpi) {
  const zone = stated(node, "zone", classes), own = isObj(node.drag) ? node.drag.zone : undefined;
  if (zone === UNKNOWN) return null;
  const pad = isObj(zone?.value) && "pad" in zone.value ? zone.value.pad : isObj(own) && "pad" in own ? own.pad : undefined;
  return pad === undefined ? undefined : extent(pad, dpi);
}

/* A side's stated length, its minimum counted, in extent()'s unit; null where it is not stated or cannot be known. */
function side(node, key, classes, dpi) {
  const found = stated(node, key, classes), minimum = stated(node, `min-${key}`, classes);
  if (!found || found === UNKNOWN || minimum === UNKNOWN) return null;
  const own = extent(found.value, dpi), lower = minimum ? extent(minimum.value, dpi) : 0;
  return own === null || lower === null || own === 0 ? null : Math.max(own, lower);
}

/* A slider's knob adds lv_dpx(6) to its area above and below (lumilang_tree_input_zone.inc tree_knob_reach()). */
const knobOf = (node, dpi) => (node.type !== "slider" ? 0 : dpi ? Math.floor((6 * dpi + 80) / 160) : (6 * 25.4) / 160);
/* The engine never grows a shape or 3D items. */
const shaped = (node) => "hit" in node || "hit-items" in node;

/* The least the touch area reaches past the drawn box, sideways (x) and up and down (y): the stated pad, else the engine's,
 * which grows the shorter side to the floor (lumilang_zone_math.h zone_pad_auto(); a stated side is at least the shorter one). */
function padOf(node, classes, dpi) {
  if (shaped(node)) return { x: 0, y: 0 };
  const knob = knobOf(node, dpi), grown = (pad) => ({ x: pad, y: pad + knob });
  const pad = statedPad(node, classes, dpi);
  if (pad !== undefined) return grown(pad ?? 0);
  if (node.type === "polygon") return grown(0);
  const sides = ["width", "height"].flatMap((key) => {
    const length = side(node, key, classes, dpi);
    return length === null ? [] : [key === "height" ? length + 2 * knob : length];
  });
  if (!sides.length) return grown(0);
  const short = Math.min(...sides), floor = dpi ? pixelsOf(TOUCH.min_target_mm, dpi) : TOUCH.min_target_mm;
  if (short >= floor) return grown(0);
  return grown(dpi ? Math.floor((floor - short + 1) / 2) : (floor - short) / 2);
}

/* Where a finding sits: the node's own key, or the class that holds it. */
function placed(path, key, found) {
  if (!found.from) return { path, property: [key] };
  return found.from.endsWith("/style") ? { path: found.from.slice(0, -"/style".length), property: ["style", key] } : { style: found.from };
}

/* Only an area the engine does not grow can be under the floor: a polygon's, or one with a stated pad. */
function sizeFaults(path, node, classes, dpi, out) {
  if (!counted(node) || shaped(node)) return;
  const pad = statedPad(node, classes, dpi);
  if (pad === null || (pad === undefined && node.type !== "polygon")) return;
  const floor = TOUCH.min_target_mm, knob = knobOf(node, dpi), need = dpi ? pixelsOf(floor, dpi) : floor;
  const under = [];
  for (const key of ["width", "height"]) {
    const length = side(node, key, classes, dpi);
    const grown = 2 * ((pad ?? 0) + (key === "height" ? knob : 0));
    if (length === null || length + grown >= need - 1e-9) continue;
    under.push({ key, found: stated(node, key, classes), millimetres: dpi ? millimetresOf(length + grown, dpi) : length + grown });
  }
  if (!under.length) return;
  const sides = under.map(({ key, millimetres }) => `${millimetres} mm ${key === "width" ? "wide" : "high"}`).join(" and ");
  out.push({ rule: "touch-size", ...placed(path, under[0].key, under[0].found), data: { code: "touch-size", id: node.id ?? null, sides: under.map(({ key, millimetres }) => ({ side: key, millimetres })), required_millimetres: floor },
    what: `${name(node, `this ${node.type}`)}'s touch area is ${sides}`, why: `a finger misses a target under ${floor} mm`,
    fix: `Grow the box or its \`zone.pad\` to ${floor} mm`, ref: "TOUCH.md 1" });
}

/* The gap between two siblings is the stated `gap` unless free space is spread (`space-between`) or wrapped (`columns`, `wrap`). */
const KEEPS_GAP = new Set(["start", "center", "end"]);
/* The margins that face the next sibling and the previous one, along a row or a col. */
const FACING = { row: ["margin-right", "margin-left"], col: ["margin-bottom", "margin-top"] };

/** A length in whole pixels where the dpi is known, else millimetres; 0 unstated, null where it cannot be known here. */
function extent(value, dpi) {
  if (value === undefined || value === 0) return 0;
  if (typeof value === "string" && MILLIMETRES.test(value)) return dpi ? pixelsOf(Number(MILLIMETRES.exec(value)[1]), dpi) : Number(MILLIMETRES.exec(value)[1]);
  return Number.isInteger(value) && dpi ? value : null;
}

/** What `side`'s margin adds beside a node, its own side beating `margin`, in extent()'s unit; null where unknown. */
function marginBeside(node, side, classes, dpi) {
  const found = stated(node, side, classes) ?? stated(node, "margin", classes);
  if (!found) return 0;
  return found === UNKNOWN ? null : extent(found.value, dpi);
}

function gapFaults(path, node, classes, dpi, out) {
  const kids = Array.isArray(node.children) ? node.children : [];
  if ((node.type !== "row" && node.type !== "col") || kids.length < 2) return;
  const found = stated(node, "gap", classes);
  const spread = ["justify", "columns", "wrap"].map((key) => stated(node, key, classes));
  if (!found || found === UNKNOWN || spread.some((entry) => entry && !KEEPS_GAP.has(entry.value))) return;
  const gap = extent(found.value, dpi);
  if (gap === null) return;
  const [after, before] = FACING[node.type], floor = dpi ? pixelsOf(TOUCH.min_gap_mm, dpi) : TOUCH.min_gap_mm;
  const inMillimetres = (length) => (dpi ? millimetresOf(length, dpi) : hundredthsUp(length));
  const close = [];
  for (let index = 1; index < kids.length; index++) {
    const pair = [kids[index - 1], kids[index]];
    if (!pair.every((kid) => counted(kid) && !("at" in kid))) continue;
    // A margin between the two widens the gap a finger sees; one this check cannot size is left to the renderer's check.
    const room = [marginBeside(pair[0], after, classes, dpi), marginBeside(pair[1], before, classes, dpi)];
    if (room.includes(null)) continue;
    const axis = node.type === "row" ? "x" : "y", pads = padOf(pair[0], classes, dpi)[axis] + padOf(pair[1], classes, dpi)[axis], apart = gap + room[0] + room[1] - pads;
    if (apart >= floor - 1e-9) continue;
    close.push({ pair, apart, pads, wanted: floor + pads - room[0] - room[1] });
  }
  if (!close.length) return;
  const worst = close.reduce((least, entry) => (entry.apart < least.apart ? entry : least));
  const millimetres = worst.apart > 0 ? inMillimetres(worst.apart) : 0;
  const apart = worst.apart < 0 ? "overlapping" : millimetres === 0 ? "touching" : `${millimetres} mm apart`;
  const who = close.length === 1 ? `the touch areas of ${name(worst.pair[0], "a target")} and ${name(worst.pair[1], "the next")} are`
    : `${close.length} pairs of touch areas in ${name(node, `this ${node.type}`)} are`;
  const wanted = hundredthsUp(dpi ? (worst.wanted * 25.4) / dpi : worst.wanted);
  out.push({ rule: "touch-gap", ...placed(path, "gap", found), data: { code: "touch-gap", pairs: close.length, millimetres, required_millimetres: TOUCH.min_gap_mm },
    what: `${who} ${apart}`, why: `under ${TOUCH.min_gap_mm} mm a finger presses the wrong one`,
    fix: worst.pads ? `Write gap as "${wanted}mm" or more, or draw the targets ${TOUCH.min_target_mm} mm` : `Write gap as "${wanted}mm" or more`, ref: "TOUCH.md 3" });
}

const literalPixels = (node, key, classes) => {
  const found = stated(node, key, classes);
  return Number.isFinite(found?.value) ? found.value : null;
};

/* Hotspots placed with `at` in a box whose size is stated in pixels: each is a literal rectangle, `at` its centre in percent. */
function hotspotFaults(path, node, classes, dpi, out) {
  const padding = stated(node, "padding", classes);
  if (node.type !== "box" || !dpi || !Array.isArray(node.children) || (padding && padding.value !== 0)) return;
  const box = ["width", "height"].map((key) => literalPixels(node, key, classes));
  if (box.includes(null)) return;
  const spots = [];
  for (const kid of node.children.filter((child) => counted(child) && !["hit", "rotate", "min-width", "min-height"].some((key) => key in child) && Array.isArray(child.at) && child.at.length === 2 && child.at.every(Number.isFinite))) {
    const [width, height] = ["width", "height"].map((key) => literalPixels(kid, key, classes));
    if (width === null || height === null) continue;
    const pad = padOf(kid, classes, dpi);
    spots.push({ kid, left: (kid.at[0] / 100) * box[0] - width / 2 - pad.x, top: (kid.at[1] / 100) * box[1] - height / 2 - pad.y, width: width + 2 * pad.x, height: height + 2 * pad.y, drawn: { width, height, at: kid.at } });
  }
  const need = pixelsOf(TOUCH.min_gap_mm, dpi);
  const drawn = (spot) => ({ left: (spot.drawn.at[0] / 100) * box[0] - spot.drawn.width / 2, top: (spot.drawn.at[1] / 100) * box[1] - spot.drawn.height / 2, ...spot.drawn });
  const contains = (a, b) => a.left <= b.left && a.top <= b.top && a.left + a.width >= b.left + b.width && a.top + a.height >= b.top + b.height;
  for (const [index, first] of spots.entries()) {
    for (const second of spots.slice(index + 1)) {
      if (contains(drawn(first), drawn(second)) || contains(drawn(second), drawn(first))) continue;
      const across = Math.max(0, first.left - (second.left + second.width), second.left - (first.left + first.width));
      const down = Math.max(0, first.top - (second.top + second.height), second.top - (first.top + first.height));
      const distance = across > 0 && down > 0 ? Math.hypot(across, down) : Math.max(across, down);
      if (distance >= need) continue;
      const millimetres = millimetresOf(distance, dpi);
      out.push({ rule: "touch-gap", path, property: ["children"], data: { code: "touch-gap", pairs: 1, millimetres, required_millimetres: TOUCH.min_gap_mm },
        what: `the touch areas of ${name(first.kid, "a hotspot")} and ${name(second.kid, "a hotspot")} are ${millimetres === 0 ? "touching or overlapping" : `${millimetres} mm apart`}`,
        why: `under ${TOUCH.min_gap_mm} mm a finger presses the wrong one`, fix: `Move their \`at\` ${TOUCH.min_gap_mm} mm apart`, ref: "TOUCH.md 3" });
    }
  }
}

/** The touch findings a document's own numbers prove, as plain records for lumilangcheck to word. `dpi` null: only `Nmm` lengths count. */
export function touchFaults(doc, dpi) {
  const classes = isObj(doc.classes) ? doc.classes : {};
  const out = [];
  for (const [path, node, scope] of walkDoc(doc)) {
    if (scope.inShapes) continue;
    sizeFaults(path, node, classes, dpi, out);
    gapFaults(path, node, classes, dpi, out);
    hotspotFaults(path, node, classes, dpi, out);
  }
  return out;
}
