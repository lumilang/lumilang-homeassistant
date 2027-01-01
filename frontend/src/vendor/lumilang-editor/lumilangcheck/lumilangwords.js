/* The words an author writes that LumiLang spells another way (written-words.json), and the fix a refusal of one
 * carries: what to write, where the key lives, or that nothing equals it. Browser-safe. schemacheck.js asks
 * explainError() once the schema has said a name or a value is wrong, so a word the table knows is never
 * guessed at from spelling. */
import { writtenWords } from "#data";
import { pointerOf, segmentsOf } from "./fixops.js";

const has = (object, key) => Object.hasOwn(object, key);
const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);

/** `fontSize` and `font_size` as `font-size`: how every key of the format is written. */
export const kebabCase = (word) => word.replace(/([a-z0-9])([A-Z])/g, "$1-$2").replace(/[_\s]+/g, "-").toLowerCase();

/** The fewest single-character edits from `a` to `b`, a swap of two neighbours counting one. */
export function editDistance(a, b) {
  const rows = [Array.from({ length: b.length + 1 }, (_, column) => column)];
  for (let row = 1; row <= a.length; row++) {
    rows[row] = [row];
    for (let column = 1; column <= b.length; column++) {
      rows[row][column] = Math.min(rows[row - 1][column] + 1, rows[row][column - 1] + 1, rows[row - 1][column - 1] + (a[row - 1] === b[column - 1] ? 0 : 1));
      if (row > 1 && column > 1 && a[row - 1] === b[column - 2] && a[row - 2] === b[column - 1]) rows[row][column] = Math.min(rows[row][column], rows[row - 2][column - 2] + 1);
    }
  }
  return rows[a.length][b.length];
}

/** How far a word may be from a suggestion that rests on spelling alone: a short word one edit, a long one a fifth of itself. */
const reach = (word) => (word.length <= 5 ? 1 : word.length <= 10 ? 2 : Math.floor(word.length / 5));

/** The pool's word nearest to `word`, or null when none is within reach. */
export function nearest(word, pool) {
  let best = null, bestDistance = Infinity;
  for (const candidate of pool) {
    if (Math.abs(candidate.length - word.length) > reach(word)) continue;
    const distance = editDistance(word, candidate);
    if (distance < bestDistance) [best, bestDistance] = [candidate, distance];
  }
  return best !== null && bestDistance <= reach(word) ? best : null;
}

// --- the table ---------------------------------------------------------------------------------

/** A table cell as an entry: a bare string or value is a safe replacement. */
const asEntry = (raw) => (isObject(raw) ? raw : { replace: raw, safe: true });

/** The table's entry for `word` in `section`, as written or in kebab-case, or null. */
export function entryFor(section, word) {
  const rows = writtenWords[section];
  if (!rows || typeof word !== "string") return null;
  for (const spelled of [word, kebabCase(word)]) if (has(rows, spelled)) return asEntry(rows[spelled]);
  return null;
}

/** The entry for the value `word` under the property `key`, or null. */
function valueEntryFor(key, word) {
  const rows = writtenWords.value[key];
  if (!rows || typeof word !== "string") return null;
  for (const spelled of [word, kebabCase(word)]) if (has(rows, spelled)) return asEntry(rows[spelled]);
  return null;
}

/** Every entry of the table, as [where, word, entry], for the test that holds each target to the format. */
export function* entries() {
  for (const section of Object.keys(writtenWords).filter((name) => !["_", "version", "value", "unit"].includes(name))) {
    for (const [word, raw] of Object.entries(writtenWords[section])) yield [section, word, asEntry(raw)];
  }
  for (const [key, rows] of Object.entries(writtenWords.value)) for (const [word, raw] of Object.entries(rows)) yield [`value.${key}`, word, asEntry(raw)];
}

/** The keys that take a flag: true or false or a value string, never a number (the engine reads a number there as not true). */
export const FLAG_KEYS = new Set(["checked", "hidden", "disabled", "pause"]);
const FLAG_WHY = "a flag is true or false or a value string";

/** What a slot says about its own unit and range, or null. */
const unitFor = (key) => (has(writtenWords.unit, key) ? writtenWords.unit[key] : null);

// --- wording ------------------------------------------------------------------------------------

const code = (word) => `\`${word}\``;
const quoted = (value) => JSON.stringify(value);
const either = (words) => (words.length > 1 ? `${words.slice(0, -1).join(", ")} or ${words.at(-1)}` : words[0]);
const withArticle = (word) => `${/^[aeiou]/.test(word) ? "an" : "a"} ${word}`;
/** The fix for a key moved to another place; a slot with a unit says it, since the value may need the unit's form too. */
const movedTo = (segments) => {
  const slot = unitFor(segments.at(-1));
  return `Move it to ${code(segments.join("."))}${slot ? `: ${slot.unit}, ${slot.limit}` : ""}`;
};

/** Allowed values as a fix reads them: spelled out up to six, else one run so the fix stays short. */
export function optionsText(options) {
  const words = options.map(String);
  return words.length <= 6 ? words.map(quoted).join(", ") : code(words.slice(0, 20).join(", ") + (words.length > 20 ? ", ..." : ""));
}

/** The table sections that hold a slot's words when the slot is not a property with its own `value` rows. */
const SECTION_OF = { type: "type", state: "state", font: "font" };
const NOUN = { type: "a node type", font: "a font role", state: "a look state", lumilang: "the format version" };
const COLOUR_KEY = /(^|-)color$|^tint$/;
const SIZE_KEYS = new Set(["width", "height"]);
const NUMBER_TEXT = /^-?\d+(\.\d+)?$/;
/** A number written in quotes, as its patch, or null. */
const quotedNumber = (value) => (NUMBER_TEXT.test(value.trim()) ? { what: `${quoted(value)} is a string where a number goes`, fix: `Write ${Number(value)} without quotes`, replace: Number(value), safe: true } : null);
const UNIT_TEXT = /^(-?\d+(?:\.\d+)?)\s*(px|cm|mm|in|pt|dp|sp|em|rem|vh|vw|vmin|vmax|s|ms|deg|%)$/i;
const MILLIMETRES_PER = { cm: 10, in: 25.4, pt: 25.4 / 72 };
const roundTo = (value, places = 1) => Number(value.toFixed(places));

// --- a position: `at` and `points` are percent of a box, never pixels --------------------------

/** What a pointer's value is when it stands in a position: the slot (`at`, `points`, a camera's `at`, a hit shape's `radius`) and the axis it is (`x`, `y`, `radius`, `angle`; null for the whole position). */
function positionOf(segments) {
  const slot = Math.max(segments.lastIndexOf("at"), segments.lastIndexOf("points"));
  const hitRadius = segments.at(-1) === "radius" && segments.includes("hit");
  if (slot < 0 && !hitRadius) return null;
  if (slot < 0) return { slot: "hit", axis: "radius" };
  const rest = segments.slice(slot + 1), name = rest.at(-1);
  const named = name === "0" ? "x" : name === "1" ? "y" : name;
  const axis = segments[slot] === "at" ? (rest.length ? named : null) : rest.length === 2 ? named : null;
  return { slot: segments[slot] === "at" && segments.includes("camera") ? "camera" : segments[slot], axis: ["x", "y", "radius", "angle"].includes(axis) ? axis : null };
}
const BOX_WORD = { at: "the parent box", points: "the shape's box", camera: "the group's box", hit: "the box's shorter side" };
const RANGE_WORD = (axis) => (axis === "radius" ? "0 to 50, 50 the edge" : "0 to 100, 50 the middle");
const slotName = (place) => (place.slot === "camera" ? "at" : place.slot);

/** What a position is percent of, as a message says it: the box with its size in pixels when the board and the document give it exactly. */
const boxText = (place, box) => (box && place.slot === "at" ? `this box (${box[0]} x ${box[1]} px)` : BOX_WORD[place.slot]);

/** The fix for pixels written in a position: the percent they come to when the box is known, else what a position is. A refusal, never a replacement: the anchor and the edge are the author's to say. */
function pixelFix(pixels, place, box) {
  const size = box && place.slot === "at" && Number.isFinite(pixels) ? { x: box[0], y: box[1] }[place.axis] : null;
  if (!size) return `Write ${RANGE_WORD(place.axis)}; pixels need the box's size to convert`;
  const write = roundTo((pixels / size) * 100, 2);
  return write >= 0 && write <= 100 ? `If ${pixels} px is from the box's ${place.axis === "x" ? "left" : "top"} edge to the element's centre, write ${write}` : `Write 0 to 100, 50 the middle: ${pixels} px is past this box`;
}

/** Pixels or a percent sign in a position, as a refusal and never a replacement: pixels need the box and an anchor, and a unit written is meaning the author put there, which a rewrite would delete. */
function positionUnit(said, amount, unit, place, box) {
  const where = `\`${slotName(place)}\``;
  if (unit === "px") return { what: `${said} is pixels: ${where} is percent of ${boxText(place, box())}`, fix: pixelFix(amount, place, box()) };
  const top = place.axis === "radius" ? 50 : 100, fits = amount >= 0 && amount <= top && roundTo(amount, 2) === amount;
  return { what: `${said} has a percent sign: ${where} is already percent of ${BOX_WORD[place.slot]}`, fix: fits ? `Write ${amount} without the percent sign` : `Write 0 to ${top}, percent of ${BOX_WORD[place.slot]} without the sign` };
}

/** A unit written beside a number ("20px", "1cm", "0.3s") as a patch, or null when `text` is not one. */
function unitPatch(text, key = "width", segments = [], box = () => null) {
  const sizeKey = SIZE_KEYS.has(key), slot = unitFor(key);
  const match = UNIT_TEXT.exec(text.trim());
  if (!match) return null;
  const amount = Number(match[1]), unit = match[2].toLowerCase(), said = quoted(text);
  const place = positionOf(segments);
  if (place && place.axis !== "angle" && (unit === "px" || unit === "%")) return positionUnit(said, amount, unit, place, box);
  if (unit === "px") {
    const whole = Math.max(0, Math.round(amount));
    return { what: `${said} is not a size: a pixel size is a bare number`, fix: `Write ${whole}, or a millimetre size such as "5mm"`, replace: whole, safe: Number.isInteger(amount) && amount >= 0 };
  }
  if (unit === "mm") return /\s/.test(text.trim()) ? { what: `${said} has a space in it`, fix: `Write "${amount}mm" with no space`, replace: `${amount}mm`, safe: true } : null;
  if (unit in MILLIMETRES_PER) {
    const millimetres = roundTo(amount * MILLIMETRES_PER[unit]);
    return { what: `${said} is not a unit LumiLang reads: lengths are millimetres or pixels`, fix: `Write "${millimetres}mm"`, replace: `${millimetres}mm`, safe: true };
  }
  if (unit === "%" && !sizeKey) return { what: `${said} is not a length: a percent is a size, not a length`, fix: key === "border-radius" ? "For a circle write half the side in px; else millimetres such as \"2mm\"" : "Write millimetres such as \"2mm\", or a bare number for pixels" };
  if (unit === "%") {
    const what = `${said} is not a size: a percent is above 0, at most 100, two decimals at most`;
    const rounded = roundTo(amount, 2);
    if (!(rounded > 0)) return { what, fix: 'Remove the node, or write a share such as "10%"' };
    const near = Math.min(100, rounded);
    return { what, fix: `Write "${near}%", or "fill" so siblings share what is left`, replace: `${near}%`, safe: near === rounded };
  }
  if (unit === "vh" || unit === "vw") {
    const target = amount >= 100 ? "fill" : `${Math.round(amount)}%`;
    return { what: `${said} is not a size: LumiLang has no viewport units`, fix: `Write ${quoted(target)}`, replace: target, safe: true };
  }
  if ((unit === "s" || unit === "ms") && slot?.unit === "milliseconds") {
    const milliseconds = unit === "s" ? Math.round(amount * 1000) : Math.round(amount);
    const fits = milliseconds >= slot.min && milliseconds <= slot.max;
    return { what: `${said} is not a number: a time is whole milliseconds`, fix: fits ? `Write ${milliseconds}` : `Write whole milliseconds, ${slot.limit}`, ...(fits ? { replace: milliseconds, safe: true } : {}) };
  }
  if (unit === "deg" && slot?.unit === "degrees") {
    const degrees = Math.round(amount);
    const fits = degrees >= slot.min && degrees <= slot.max;
    return { what: `${said} is not a number: angles are degrees without a unit`, fix: fits ? `Write ${degrees}` : `Write degrees, ${slot.limit}`, ...(fits ? { replace: degrees, safe: true } : {}) };
  }
  return { what: `${said} is not a unit LumiLang reads: lengths are millimetres or pixels`, fix: "Write a bare number for pixels, or \"5mm\" for millimetres" };
}

/** The keys of a box a size says nothing else about: any other (a class, padding, a margin, a border, a limit, a size class) can change the box a child is placed in. */
const PLAIN_BOX_KEYS = new Set(["type", "id", "width", "height", "children", "at"]);

/** The size in px of the box the position at `pointer` is percent of, when the board names its screen and the document says the rest exactly: every box from the root down is a plain `box` of a fixed, percent or `fill` size
 * (the root takes the screen), nothing else on the way. Else null: layout decides, and layout is the engine's. */
export function parentBox(pointer, valueAt, manifest) {
  const [w, h] = [manifest?.panel?.w, manifest?.panel?.h];
  if (!(w > 0 && h > 0)) return null;
  const segments = segmentsOf(pointer), node = segments.slice(0, Math.max(segments.lastIndexOf("at"), segments.lastIndexOf("points")));
  if (node[0] !== "root" || node.some((segment, i) => i && (i % 2 ? segment !== "children" : !/^\d+$/.test(segment)))) return null;
  let box = [w, h];
  for (let length = 1; length <= node.length - 2; length += 2) {   // the root, then each box down to this node's parent
    const ancestor = valueAt(pointerOf(node.slice(0, length)));
    if (!isObject(ancestor) || ancestor.type !== "box" || Object.keys(ancestor).some((key) => !PLAIN_BOX_KEYS.has(key))) return null;
    const sides = ["width", "height"].map((key, axis) => {
      const size = ancestor[key], percent = typeof size === "string" ? /^(\d+(?:\.\d+)?)%$/.exec(size) : null;
      if (size === undefined) return length === 1 ? box[axis] : null;   // the root takes the screen; another box's default is layout's
      return Number.isInteger(size) && size > 0 ? size : size === "fill" ? box[axis] : percent ? Math.round((box[axis] * Number(percent[1])) / 100) : null;
    });
    if (sides.includes(null)) return null;
    box = sides;
  }
  return box;
}

// --- an unknown key -----------------------------------------------------------------------------

/** The fix for a key whose place is taken. */
const alreadySet = (name) => ({ fix: `Remove it, since ${code(name)} is already set`, safe: false });

/** What to say when a table's rename cannot be done here: the target is already set, or belongs to other node types. */
function renameFallback(target, { kinds, parent }) {
  if (!target) return null;
  if (has(parent, target)) return alreadySet(target);
  const owners = kinds.get(target) ?? [];
  return owners.length && owners.length <= 4 ? { fix: `Set ${code(target)} on ${either(owners.map(withArticle))}`, safe: false } : null;
}

/** What to say when a table's move cannot be done: its place is already set. */
function setFallback(segments, parent) {
  if (!segments) return null;
  const [container, name] = segments;
  return isObject(parent[container]) && has(parent[container], name) ? alreadySet(segments.join(".")) : null;
}

/** The pixels a position key holds: a number, or "40px"; else null. */
const pixelsOf = (value) => (Number.isFinite(value) ? value : typeof value === "string" && /^\d+(\.\d+)?\s*px$/i.test(value.trim()) ? Number.parseFloat(value) : null);

/** The fix for a node-level `x`, `left`, `cy` ... written in pixels: the percent for `at` when the box and the node's size are exact, else null. The anchor is assumed (an edge is the node's top-left corner, a centre its middle) and said. */
function pixelKeyFix(entry, key, parent, box) {
  const pixels = pixelsOf(parent[key]), size = box && { x: box[0], y: box[1] }[entry.axis];
  if (pixels === null || !size) return null;
  const own = parent[entry.axis === "x" ? "width" : "height"], percent = typeof own === "string" ? /^(\d+(?:\.\d+)?)%$/.exec(own) : null;
  const length = Number.isInteger(own) ? own : percent ? (size * Number(percent[1])) / 100 : null;
  if (entry.anchor === "edge" && length === null) return null;
  const write = roundTo(((pixels + (entry.anchor === "edge" ? length / 2 : 0)) / size) * 100, 2), side = entry.axis === "x" ? "left" : "top";
  if (!(write >= 0 && write <= 100)) return null;
  return entry.anchor === "edge" ? `If ${pixels} px is the element's ${side} edge in this box, write ${write}` : `If ${pixels} px is from the box's ${side} edge to the centre, write ${write}`;
}

/** A table entry as a patch for this position, or null when what it names does not fit here. */
function patchFromEntry(entry, { key, valid, styleKeys, kinds, parent, inNode, outer, box }) {
  const say = entry.by_type?.[parent.type] ?? entry.use;
  const polar = entry.polar;
  if (polar?.with.some((word) => has(parent, word))) return { fix: polar.use, safe: false };   // a distance beside an angle is a polar position, not a corner
  const safe = entry.safe === true && !polar?.unsafe_with.some((word) => has(parent, word));
  if (entry.axis) {
    const written = pixelKeyFix(entry, key, parent, box?.());
    if (written) return { fix: written, safe: false };
  }
  const fallback = say ? { fix: say, safe: false } : renameFallback(entry.rename, { kinds, parent }) ?? setFallback(entry.moveTo, parent);
  if (entry.rename) return valid.has(entry.rename) && !has(parent, entry.rename) ? { fix: `Write ${code(entry.rename)}`, safe, rename: entry.rename } : fallback;
  if (entry.moveTo?.[0] === "style" && inNode && styleKeys.has(entry.moveTo[1]) && !has(parent, entry.moveTo[1]) && !(isObject(parent.style) && has(parent.style, entry.moveTo[1]))) {   /* paint goes on the node (paintonnode) */
    return { fix: `Write ${code(entry.moveTo[1])}`, safe, rename: entry.moveTo[1] };
  }
  if (entry.moveTo) {
    const [container, name] = entry.moveTo, holder = parent[container];
    const roomIn = holder === undefined || (isObject(holder) && !has(holder, name));
    const fits = container === "style" ? inNode && styleKeys.has(name) : valid.has(container);
    return fits && roomIn ? { fix: movedTo(entry.moveTo), safe, moveTo: entry.moveTo } : fallback;
  }
  if (entry.moveOut) {
    const holder = ("$" in parent || "expr" in parent) && outer ? outer() : null;   // a binding's node
    if (!holder || !isObject(holder.node) || !holder.valid.has(key)) return fallback;
    return has(holder.node, key) ? alreadySet(key) : { fix: entry.use, safe, moveOut: true };
  }
  if (entry.moveInto) return isObject(parent[entry.moveInto]) && !has(parent[entry.moveInto], key) ? { fix: movedTo([entry.moveInto, key]), safe, moveInto: entry.moveInto } : fallback;
  return fallback;
}

/** The patch for the unknown `key`, from the table, its kebab-case form, the schema, then spelling; or null. */
function keyPatch(context) {
  const { key, section, valid, styleKeys, kinds, parent } = context;
  const inNode = section === "key" && typeof parent.type === "string";
  const spelled = kebabCase(key);
  const entry = entryFor(section, key);
  const tabled = entry ? patchFromEntry(entry, { ...context, inNode }) : null;
  if (tabled) return tabled;
  if (spelled !== key && valid.has(spelled)) return has(parent, spelled) ? alreadySet(spelled) : { fix: `Write ${code(spelled)}`, safe: true, rename: spelled };
  const owners = inNode ? (kinds.get(spelled) ?? []) : [];
  if (owners.length && owners.length <= 4) return { fix: `Set ${code(spelled)} on ${either(owners.map(withArticle))}`, safe: false };
  const style = parent.style;
  if (inNode && !owners.length && styleKeys.has(spelled) && !valid.has(spelled) && (style === undefined || (isObject(style) && !has(style, spelled)))) {
    return { fix: movedTo(["style", spelled]), safe: true, moveTo: ["style", spelled] };
  }
  const near = nearest(spelled, [...valid]);
  if (near && has(parent, near)) return alreadySet(near);
  return near ? { fix: `Did you mean ${quoted(near)}?`, safe: false, rename: near } : null;
}

// --- a wrong value ------------------------------------------------------------------------------

/* CSS's margin shorthand: two to four lengths, top first, clockwise. */
const SHORTHAND_SIDES = { 2: [0, 1, 0, 1], 3: [0, 1, 2, 1], 4: [0, 1, 2, 3] };
const SIDE_NAMES = ["margin-top", "margin-right", "margin-bottom", "margin-left"];

/** `"margin": "2mm 4mm"` as the four sides it stands for, each a length LumiLang reads, or null. */
function marginShorthand(value, segments) {
  const parts = value.trim().split(/\s+/);
  const lengths = parts.map((part) => (/^[0-9]+(\.[0-9]+)?mm$/.test(part) ? part : /^[0-9]+(px)?$/.test(part) ? parseInt(part, 10) : null));
  if (!SHORTHAND_SIDES[parts.length] || lengths.includes(null)) return null;
  const sides = SHORTHAND_SIDES[parts.length].map((at) => lengths[at]);
  const parent = segments.slice(0, -1);
  const ops = [{ op: "remove", path: pointerOf(segments) }, ...SIDE_NAMES.map((name, at) => ({ op: "add", path: pointerOf([...parent, name]), value: sides[at] })).filter((op) => op.value !== 0)];
  return { what: `${quoted(value)} is CSS's shorthand, not one length`, fix: `Write ${SIDE_NAMES.map((name, at) => `\`${name}: ${quoted(sides[at])}\``).join(", ")}`, ops, safe: true };
}

/** Whether `value` is a value string as the checks read it (valuesyntax.js): a shape its author never wrote, so no message may quote it. */
const readsState = (value) => isObject(value) && ("$" in value || "expr" in value);

/** The members such a shape has; any other member of it was written by the author. */
const VALUE_PARTS = new Set(["$", "expr", "then", "else"]);

/** The patch for a value string where nothing reads state. */
function fixedPatch(key) {
  if (COLOUR_KEY.test(key)) return { what: "a colour cannot follow state here", fix: "Pick a class by state: \"class\": [\"dot\", \"{on ? 'lit' : ''}\"]" };
  if (key === "at") return { what: "`at` takes a list of two, not one value", fix: "Write [across, down]; each may read state, such as [\"{10 + i * 8}\", 50]" };
  return { what: `\`${key}\` takes a fixed value, not state`, fix: "Write the value itself: this key does not read state" };
}

/** The patch for a value that matched none of the forms its slot takes. */
function formPatch({ key, value, segments, box }) {
  if (typeof value === "string" && key === "margin" && /\s/.test(value.trim())) {
    const sides = marginShorthand(value, segments);
    if (sides) return sides;
  }
  if (typeof value === "string") {
    const word = valueEntryFor(key, value);
    if (word && word.replace !== undefined) return { what: `${quoted(value)} is not ${typeof word.replace === "boolean" ? "true or false" : "a value this takes"}`, fix: `Write ${quoted(word.replace)}`, replace: word.replace, safe: word.safe === true };
    if (FLAG_KEYS.has(key)) return { what: `${quoted(value)} is not a flag: ${FLAG_WHY}`, fix: "Write true or false, or a value string such as {x == 1}" };
    const unit = unitPatch(value, key, segments, box);
    if (unit) return unit;
    const number = quotedNumber(value);
    if (number) return number;
    const short = /^#([0-9a-f])([0-9a-f])([0-9a-f])$/i.exec(value);   // #fff is #ffffff: the same colour, written in full
    if (short) { const full = `#${short[1]}${short[1]}${short[2]}${short[2]}${short[3]}${short[3]}`.toLowerCase(); return { what: `${quoted(value)} is not a colour`, fix: `Write ${quoted(full)}`, replace: full, safe: true }; }
    if (/^#/.test(value)) return { what: `${quoted(value)} is not a colour`, fix: "Write # and six hex digits, such as \"#1a2b3c\"" };
    if (SIZE_KEYS.has(key)) {
      const word = entryFor("size", value.replace(/\(.*$/, ""));
      if (word) return { what: `${quoted(value)} is not a size`, fix: word.replace === undefined ? word.use : `Write ${quoted(word.replace)}`, replace: word.replace, safe: word.safe === true };
      if (/[?<>*+()]/.test(value)) return { what: `${quoted(value)} is not a size`, fix: `Write ${quoted(`{${value}}`)} for a size that follows state`, replace: `{${value}}` };
    }
    if (/\s/.test(value.trim()) && !/[?<>*+()]/.test(value)) return { what: `${quoted(value)} is not one length`, fix: key === "padding" ? "Write one length: padding is the same on every side" : "Write one length, such as \"2mm\"" };
  }
  if (typeof value === "number" && FLAG_KEYS.has(key)) return { what: `${value} is a number, and ${FLAG_WHY}`, fix: "Write true or false, or a value string such as {x == 1}" };
  return readsState(value) ? fixedPatch(key) : null;
}

/** The patch for a value of the wrong JSON type. */
function typePatch({ key, value, want, segments, box }) {
  const unit = unitFor(key);
  const numberWanted = want.some((type) => type === "number" || type === "integer");
  if (numberWanted && typeof value === "number" && unit && unit.unit === "milliseconds") {
    const guess = value > 0 && value < 10 ? Math.round(value * 1000) : null;
    const fromSeconds = guess !== null && guess >= unit.min && guess <= unit.max ? guess : null;
    return { what: `${value} is not a whole number of milliseconds`, fix: `Write ${fromSeconds ?? unit.example}: milliseconds, ${unit.limit}`, ...(fromSeconds === null ? {} : { replace: fromSeconds }) };
  }
  if (numberWanted && typeof value === "boolean") return { what: `this is ${value}, a boolean where a number goes`, fix: `Write ${value ? 1 : 0}: 1 stands for true and 0 for false`, replace: value ? 1 : 0, safe: true };
  if (numberWanted && typeof value === "string") {
    const unitText = unitPatch(value, key, segments, box);
    if (unitText) return unitText;
    const number = quotedNumber(value);
    if (number) return number;
  }
  const container = { array: "a list", object: "an object" }[want[0]];
  if (container && readsState(value)) return { what: `\`${key}\` takes ${container}, not a text`, fix: `Write ${container}` };
  if (numberWanted && readsState(value) && key === "count") {
    return { what: "`count` is a state value where a fixed number goes", fix: "Write a fixed number, and hide the extra copies with `hidden`" };
  }
  if (numberWanted && readsState(value)) {
    return { what: `\`${key}\` is a state value where a fixed number goes`, fix: "Write the number itself: this key does not read state" };
  }
  return null;
}

/* The route past an edge, by slot (a coordinate, a radius): a node may be larger than its parent, which clips it. */
const PAST_EDGE = {
  at: ["Keep `at` 0 to 100 in a holder box larger than the parent; it clips", "Keep radius 0 to 50 in a larger holder box; its parent clips it"],
  points: ["Keep points 0 to 100 and make the shape's box larger; its parent clips it"],
};

/** The patch for a number outside the least or greatest value its slot takes. */
function rangePatch({ key, value, limit, side, segments, box }) {
  const place = positionOf(segments);
  if (place && PAST_EDGE[place.slot] && (place.axis === "x" || place.axis === "y" || place.axis === "radius")) {
    const top = place.axis === "radius" ? 50 : 100;
    const edge = place.axis === "radius" ? ", and 50 is the edge" : "";
    /* Just past an edge is a reach past it, which a larger box gives; far past is pixels written as percent. */
    const what = `${value} is ${side === "min" ? "below 0" : `above ${top}`}: \`${slotName(place)}\` is percent of ${boxText(place, box())}${edge}`;
    if (place.axis === "radius" && side === "min") return { what, fix: "Write 0 to 50; add 180 to the angle for the opposite side" };
    const past = side === "min" ? value > -top * 0.5 : value < top * 1.5;
    return { what, fix: past ? PAST_EDGE[place.slot][place.axis === "radius" ? 1 : 0] : pixelFix(value, place, box()) };
  }
  const unit = segments.includes("camera") ? null : unitFor(key);
  if (!unit) return null;
  if (unit.unit === "degrees") {
    const wrapped = ((Math.round(value) % 360) + 360) % 360;
    return { what: `${value} is outside the 0 to 360 degrees of a circle`, fix: `Write ${wrapped}: degrees run clockwise from three o'clock`, replace: wrapped };
  }
  const bound = side === "min" ? "least" : "greatest";
  return { what: `${value} is ${side === "min" ? "below" : "above"} the ${bound} \`${key}\` takes, ${limit}`, fix: `Use ${limit} ${side === "min" ? "or more" : "or less"}, in ${unit.unit}` };
}

/** The patch for a value outside a closed list: the table's word, a near word, or the list. */
function enumPatch({ key, value, options, doc, parent }) {
  const noun = NOUN[key];
  const said = quoted(value);
  const base = noun ? { what: `${said} is not ${noun}` } : {};
  const entry = typeof value === "string" ? (valueEntryFor(key, value) ?? (SECTION_OF[key] ? entryFor(SECTION_OF[key], value) : null)) : null;
  if (entry?.renameKey) {
    return isObject(parent) && has(parent, entry.renameKey) ? { ...base, ...alreadySet(entry.renameKey) } : { ...base, fix: entry.use, rename: entry.renameKey, safe: entry.safe === true };
  }
  if (entry) {
    const target = entry.replace;
    if (target !== undefined && (typeof target !== "string" || options.includes(target))) return { ...base, fix: `Write ${quoted(target)}`, replace: target, safe: entry.safe === true };
    if (entry.use) return { ...base, fix: entry.use };
  }
  const near = typeof value === "string" ? nearest(kebabCase(value), options.filter((option) => typeof option === "string")) : null;
  if (near) return { ...base, fix: `Did you mean ${quoted(near)}?`, replace: near };
  if (key === "type" && typeof value === "string" && /^[a-z][a-z0-9_]*$/.test(value) && !(isObject(doc?.components) && has(doc.components, value))) {
    return { what: `${code(value)} is not a node type, and no component of that name is defined`, fix: `Define it under \`components\`, or use ${optionsText(options)}` };
  }
  return { ...base, fix: `Use one of ${optionsText(options)}` };
}

const ARITHMETIC = new Set(["mul", "add", "sub", "div", "plus", "minus", "times", "multiply", "divide"]);
const NAME_PATTERN = "^[a-z][a-z0-9_.]{0,31}$";

/** The patch for a required key a value lacks, when what is there says what was meant. */
/** What other languages call the parts of a position, and the word LumiLang has for each. */
const POSITION_WORDS = { r: "radius", distance: "radius", theta: "angle", left: "x", top: "y", cx: "x", cy: "y" };
/** A position object that names its parts in another language (`r`, `theta`, `left`, `cx`): the words to write. No rename is made: the unit and the anchor are the author's to say. */
function positionWords(value, place) {
  const found = Object.keys(value).filter((word) => has(POSITION_WORDS, word));
  if (!found.length) return null;
  const clauses = found.map((word) => `${code(POSITION_WORDS[word])} for ${code(word)}${POSITION_WORDS[word] === "radius" ? " (0 to 50)" : ""}`);
  const onlyXY = found.every((word) => ["x", "y"].includes(POSITION_WORDS[word]));
  return { what: `${found.map(code).join(", ")} ${found.length > 1 ? "are" : "is"} not read by ${code(slotName(place))}: a position is x and y, or radius and angle`, fix: `Write ${clauses.join(" and ")}${onlyXY ? " (percent, not pixels)" : ""}` };
}

function requiredPatch({ key, value, name, segments }) {
  if (!isObject(value)) return null;
  const place = positionOf(segments);
  if (place && !place.axis) {
    const words = positionWords(value, place);
    if (words) return words;
  }
  const parent = segments.at(-2);
  if (name === "$" && key === "emit") return { what: "`emit` takes a verb string, not an object", fix: "Write the verb alone: \"emit\": \"lamp.off\"; values travel as state" };
  if (name === "expr" && parent === "set" && typeof value.$ === "string" && Object.keys(value).length === 1) {
    return { what: "`set` cannot copy a state key with `$`", fix: `Write ${quoted(`{${value.$}}`)} to copy a state key`, replace: `{${value.$}}`, safe: true };
  }
  if (name === "id" && segments.length === 0) return { what: "the document has no `id`", fix: "Add \"id\": \"my_screen\" beside \"lumilang\"", ops: [{ op: "add", path: "/id", value: "my_screen" }] };
  if (name === "$" && Object.keys(value).some((word) => ARITHMETIC.has(word))) {
    return key === "value"
      ? { what: "a value is not computed with `mul`, `add` and the like", fix: "Bind one state key: \"{level}\"; the server sends the computed one" }
      : { what: "a value is not computed with `mul`, `add` and the like", fix: "Write an expression: \"{level * 2}\"" };
  }
  return null;
}

/** An id that is not a name: the nearest name that is. */
function namePatch({ value, pattern }) {
  if (pattern !== NAME_PATTERN || typeof value !== "string") return null;
  const cleaned = value.toLowerCase().replace(/[^a-z0-9_.]+/g, "_").replace(/^[^a-z]+/, "").slice(0, 32);
  return cleaned ? { what: `${quoted(value)} is not a valid name`, fix: `Write ${quoted(cleaned)}: lower case, digits, _ and ., up to 32 characters`, replace: cleaned } : null;
}

// --- the entry point ----------------------------------------------------------------------------

/** The operations that make `patch` real at the pointer's value, in doc_patch's words (RFC 6902), or []. */
function operations(segments, patch) {
  const at = pointerOf(segments), parent = segments.slice(0, -1);
  if (patch.replace !== undefined) return [{ op: "replace", path: at, value: patch.replace }];
  if (patch.rename) return [{ op: "move", from: at, path: pointerOf([...parent, patch.rename]) }];
  if (patch.moveInto) return [{ op: "move", from: at, path: pointerOf([...parent, patch.moveInto, segments.at(-1)]) }];
  if (patch.moveOut) return [{ op: "move", from: at, path: pointerOf([...parent.slice(0, -1), segments.at(-1)]) }];
  if (patch.moveTo) {
    const [container, name] = patch.moveTo;
    return [...(patch.makeContainer ? [{ op: "add", path: pointerOf([...parent, container]), value: {} }] : []), { op: "move", from: at, path: pointerOf([...parent, container, name]) }];
  }
  return [];
}

/**
 * A schema error with its words and a ready fix, or the error itself. `error.meta` says what kind it is;
 * `context`: `doc`, `valueAt(pointer)`, `valid(pointer)` (the keys a position takes), `styleKeys`, `kinds`.
 */
export function explainError(error, context) {
  const meta = error.meta;
  if (!meta) return error;
  const segments = segmentsOf(error.pointer);
  const keyOf = (path) => [...path].reverse().find((segment) => !/^\d+$/.test(segment)) ?? "";
  const key = keyOf(segments);
  const parentPointer = error.pointer.slice(0, error.pointer.lastIndexOf("/"));
  const value = meta.code === "unknown-property" ? undefined : context.valueAt(error.pointer);
  const box = () => context.box?.(error.pointer) ?? null;   // the box a position is percent of, when the board and the document say it exactly
  /* a part not read in a value string is a complaint about the string, which stands one step up */
  const inside = VALUE_PARTS.has(meta.name) && readsState(context.valueAt(parentPointer));
  let patch = null;
  if (inside || (readsState(value) && !["form", "type", "required"].includes(meta.code))) patch = fixedPatch(inside ? keyOf(segments.slice(0, -1)) : key);
  else switch (meta.code) {
    case "unknown-property": {
      const parent = context.valueAt(parentPointer);
      const section = parentPointer === "#" || parentPointer === "" ? "document" : segments.at(-2) === "on" ? "on" : "key";
      if (isObject(parent)) {
        const outerPointer = parentPointer.slice(0, parentPointer.lastIndexOf("/"));
        const outer = () => ({ node: context.valueAt(outerPointer), valid: new Set(context.valid(outerPointer)) });
        patch = keyPatch({ key: meta.name, section, valid: new Set(context.valid(parentPointer)), styleKeys: context.styleKeys, kinds: context.kinds, parent, outer, box: () => context.box?.(`${parentPointer}/at`) ?? null });
        if (patch?.moveTo && parent[patch.moveTo[0]] === undefined) patch.makeContainer = true;
        const takes = context.valid(parentPointer).filter((name) => name !== "type");
        if (!patch && section === "key" && takes.length && takes.length <= 16) patch = { fix: `Remove it; ${typeof parent.type === "string" ? withArticle(parent.type) : "this"} takes ${takes.map(code).join(", ")}${parent.type === "repeat" ? "; its children read the index as `i`, 0 first, and the count as `total`" : ""}` };
      }
      break;
    }
    case "enum": patch = enumPatch({ key, value: meta.value, options: meta.options, doc: context.doc, parent: context.valueAt(parentPointer) }); break;
    case "form": patch = formPatch({ key, value, segments, box }); break;
    case "type": patch = typePatch({ key, value, want: meta.want, segments, box }); break;
    case "range": patch = rangePatch({ key, value, limit: meta.limit, side: meta.side, segments, box }); break;
    case "required": patch = requiredPatch({ key, value, name: meta.name, segments }); break;
    case "pattern": patch = namePatch({ value, pattern: meta.pattern }); break;
    case "maxLength": patch = typeof value === "string" && value.length > 40 ? { what: `this text is ${[...value].length} characters`, fix: `Shorten it to ${meta.limit} characters, or split it over labels` } : null; break;
    case "key-name": patch = segments.at(-2) === "when" ? { what: `${code(meta.name)} is not a size class`, fix: (entryFor("when", "media") ?? {}).use } : null; break;
    case "const": patch = meta.value !== undefined && valueEntryFor(key, value) ? { fix: `Write ${quoted(meta.value)}`, replace: meta.value, safe: true } : null; break;
    default: break;
  }
  if (!patch && readsState(value)) patch = fixedPatch(key);
  if (!patch) return error;
  const what = patch.what ?? error.what;
  const ops = patch.ops ?? operations(segments, patch);
  return { ...error, what, fix: patch.fix ?? error.fix, message: `${what}: ${error.why}`, ...(ops.length ? { fix_ops: ops, fix_safe: patch.safe === true } : {}) };
}
