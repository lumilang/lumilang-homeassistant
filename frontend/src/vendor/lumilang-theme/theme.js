/* LumiLang's colour derivation (display-fleet UI-11, UI-61): one seed becomes the panel's colour tokens.
 *
 * The third implementation of display-fleet's lumilang/theme.py and panel/main/theme/lumilang_theme.c,
 * for a browser or node: OKLCH placement, the walk onto the RGB565 lattice against the APCA/WCAG
 * floors, the surface ladder, and a server's colours walked as the panel walks them. It shares their
 * numbers (data.js, generated from display-fleet's lumilang/theme.json) and is held to theme.py's bytes
 * by test/fixture.json; no code is shared, so a mistake has to be made twice to pass.
 *
 * Pure: no DOM, no node module, no dependency. The colour display class only; a grey, mono or palette
 * panel ignores a theme message's colours. @req UI-46 */

import { CONTRACT, TABLES, THEME } from "./data.js";

/** The token names, in the panel's order. */
export const TOKENS = Object.freeze([...THEME.tokens]);
/** The modes a theme message may name. */
export const MODES = Object.freeze([...CONTRACT.keys.mode]);
/** The directions, each with its display name and its own seed. */
export const DIRECTIONS = Object.freeze(Object.entries(THEME.directions)
  .map(([id, d]) => Object.freeze({ id, name: d.name, seed: d.seed })));
/** What a panel wears before anybody sets a theme. */
export const DEFAULT = Object.freeze({ direction: THEME.default.direction, mode: THEME.default.mode,
  seed: THEME.directions[THEME.default.direction].seed });
/** The firmware's theme contract (lumilangcheck's theme-contract.json), its colour tokens and dn/lumilang/theme's keys. */
export { CONTRACT as contract };

const HEX = /^#[0-9a-fA-F]{6}$/;
const isHex = (v) => typeof v === "string" && HEX.test(v);
const LAT = THEME.lattice;
const SURFACES = ["bg", "surface-1", "surface-2", "surface-3"];

/* ------------------------------------------------------------- python --- */
// theme.py's arithmetic where JavaScript's differs: round() halves to even.

function pround(x) {
  return Math.abs(x - Math.trunc(x)) === 0.5 ? 2 * Math.round(x / 2) : Math.round(x);
}

/* -------------------------------------------------------- fixed point --- */
// theme.py's integer derivation, step for step, so the two agree by construction (display-fleet #3301): lightness,
// chroma, OKLab and linear light Q28, a hue degrees in Q20. BigInt, since a Q28 product needs 64 bits and BigInt's
// >> floors as Python's does; its / truncates, so it only ever divides values >= 0. APCA is Q30 (below); WCAG's
// ratio stays a Number.

const Q = 28n, ONE = 1n << Q, HALF = 1n << (Q - 1n), HQ = 20n, DEG = 1n << HQ, TURN = 360n << HQ;
const q = (x) => BigInt(pround(x * 2 ** 28));
const qh = (degrees) => BigInt(pround(degrees * 2 ** 20));
const mul = (a, b) => (a * b + HALF) >> Q;
const dot = (k0, x0, k1, x1, k2 = 0n, x2 = 0n) => (k0 * x0 + k1 * x1 + k2 * x2 + HALF) >> Q;
const hmod = (h) => ((h % TURN) + TURN) % TURN;
const [LIN_Q, ENC_Q, SIN, ATAN] = ["lin", "enc", "sin", "atan"].map((k) => TABLES[k].map(BigInt));
const DEG2RAD = BigInt(TABLES.deg2rad);
const matrix = (rows) => rows.map((r) => r.map(q));
const OKLAB_LMS = matrix([[0.3963377774, 0.2158037573], [-0.1055613458, -0.0638541728], [-0.0894841775, -1.2914855480]]);
const LMS_LIN = matrix([[4.0767416621, -3.3077115913, 0.2309699292], [-1.2684380046, 2.6097574011, -0.3413193965],
  [-0.0041960863, -0.7034186147, 1.7076147010]]);
const LIN_LMS = matrix([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566],
  [0.0883024619, 0.2817188376, 0.6299787005]]);
const LMS_OKLAB = matrix([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
  [0.0259040371, 0.7827717662, -0.8086757660]]);
const GAMUT_LO = q(-0.0005), GAMUT_HI = q(1.0005), SHRINK = q(0.92);

/* cos and sin of a Q20 hue: sin at its whole degree from the table, turned through the fraction by its series. */
function cosSin(h) {
  h = hmod(h);
  const deg = Number(h >> HQ), frac = h & (DEG - 1n), quad = Math.floor(deg / 90), r = deg % 90;
  const d = (frac * DEG2RAD + (DEG >> 1n)) >> HQ, d2 = mul(d, d);
  const cd = ONE - (d2 >> 1n), sd = d - mul(d2, d) / 6n;
  const s0 = SIN[r], c0 = SIN[90 - r], s = dot(s0, cd, c0, sd), c = dot(c0, cd, -s0, sd);
  return [[c, s], [-s, c], [-c, -s], [s, -c]][quad];
}

/* The cube root of x >= 0: x scaled by 8^k to at least 2^-3, Newton from 2 down until it stops falling. */
function cbrt(x) {
  if (x <= 0n) return 0n;
  const k = BigInt(Math.max(0, Math.floor((28 - x.toString(2).length) / 3)));
  const v = x << (3n * k);
  let y = 2n << Q;
  for (;;) {
    const n = (2n * y + (((v << Q) / y) << Q) / y) / 3n;
    if (n >= y) return (y + ((1n << k) >> 1n)) >> k;
    y = n;
  }
}

function isqrt(n) {
  let x = BigInt(Math.floor(Math.sqrt(Number(n))));
  while (x * x > n) x--;
  while ((x + 1n) * (x + 1n) <= n) x++;
  return x;
}

/* atan2(b, a) as a Q20 hue in [0, 360): CORDIC, vectoring, in the right half-plane. */
function hueOf(a, b) {
  if (a === 0n && b === 0n) return 0n;
  let x = a << 30n, y = b << 30n, z = 0n;
  if (x < 0n) [x, y, z] = [-x, -y, 180n << HQ];
  for (let i = 0n; i < ATAN.length; i++) {
    const xs = x >> i, ys = y >> i, t = ATAN[Number(i)];
    if (y < 0n) [x, y, z] = [x - ys, y + xs, z - t];
    else [x, y, z] = [x + ys, y - xs, z + t];
  }
  return hmod(z);
}

function oklabToLin(L, C, [cos, sin]) {
  const a = mul(C, cos), b = mul(C, sin);
  const [l, m, s] = OKLAB_LMS.map(([ka, kb]) => {
    const v = L + dot(ka, a, kb, b);
    return mul(mul(v, v), v);
  });
  return LMS_LIN.map(([k0, k1, k2]) => dot(k0, l, k1, m, k2, s));
}

/* Gamut map by shrinking chroma, never lightness: lightness is what every floor is stated in. Q28 in. */
function oklchToRgb(L, C, cs) {
  let lin;
  for (let i = 0; i < 40; i++) {
    lin = oklabToLin(L, C, cs);
    if (lin.every((v) => v >= GAMUT_LO && v <= GAMUT_HI)) break;
    C = mul(C, SHRINK);
  }
  return lin.map((v) => {   // the count of thresholds at or below v
    let lo = 0, hi = ENC_Q.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (v >= ENC_Q[mid]) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  });
}

const LAB = new Map();

/* OKLab of an 8-bit colour, Q28. */
function oklab(rgb) {
  const key = (rgb[0] << 16) | (rgb[1] << 8) | rgb[2];
  let k = LAB.get(key);
  if (!k) {
    const [r, g, b] = rgb.map((v) => LIN_Q[v]);
    const [l, m, s] = LIN_LMS.map(([k0, k1, k2]) => cbrt(dot(k0, r, k1, g, k2, b)));
    LAB.set(key, (k = LMS_OKLAB.map(([k0, k1, k2]) => dot(k0, l, k1, m, k2, s))));
  }
  return k;
}

/* (L, C, h): L and C Q28, h a Q20 hue. */
function rgbToOklch(rgb) {
  const [L, a, b] = oklab(rgb);
  return [L, isqrt(a * a + b * b), hueOf(a, b)];
}

const srgbToLin = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const hexs = (rgb) => "#" + rgb.map((v) => v.toString(16).padStart(2, "0")).join("");
const unhex = (s) => [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16));
const same = (a, b) => a[0] === b[0] && a[1] === b[1] && a[2] === b[2];

/* What RGB565 glass shows. */
function snap565([r, g, b]) {
  const r5 = r >> 3, g6 = g >> 2, b5 = b >> 3;
  return [(r5 << 3) | (r5 >> 2), (g6 << 2) | (g6 >> 4), (b5 << 3) | (b5 >> 2)];
}

/* A grey a server gave, onto the lattice's neutral axis: G6 is R5 scaled to 63. @req UI-61 */
function snap565Axis([r, g, b]) {
  const r5 = Math.floor((r + g + b + 1) / 3) >> 3;
  const g6 = Math.floor((r5 * 126 + 31) / 62);
  const v = (r5 << 3) | (r5 >> 2);
  return [v, (g6 << 2) | (g6 >> 4), v];
}

/* ----------------------------------------------------------- contrast --- */

function lum(rgb) {
  const [r, g, b] = rgb.map((v) => srgbToLin(v / 255));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function wcagRgb(a, b) {
  const la = lum(a), lb = lum(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

/* APCA 0.0.98G-4g in Q30 integers, theme.py's apca_fixed() step for step: a power is 2^(p log2 x), log2 from 32
 * reciprocals and the series of ln(1 + t), 2^x from 2^(j/32) and the series of e^u. */
const CONTRAST_BITS = 30n, CONTRAST_ONE = 1n << CONTRAST_BITS, CONTRAST_HALF = 1n << (CONTRAST_BITS - 1n), STEP_BITS = 5n;
const contrastFixed = (x) => BigInt(pround(x * 2 ** 30));
const contrastMultiply = (left, right) => (left * right + CONTRAST_HALF) >> CONTRAST_BITS;
const [APCA_CHANNEL, LOG_RECIPROCAL, LOG_STEP, POWER_STEP] = ["apca", "logReciprocal", "logStep", "powerStep"].map((name) => TABLES[name].map(BigInt));
const LOGARITHM_SERIES = [1, 2, 3, 4, 5, 6].map((denominator) => contrastFixed(1 / denominator));
const EXPONENTIAL_SERIES = [1, 1, 2, 6, 24].map((factorial) => contrastFixed(1 / factorial));
const NATURAL_TO_BINARY_LOG = contrastFixed(1.4426950408889634), BINARY_TO_NATURAL_LOG = contrastFixed(0.6931471805599453);
const APCA_RGB = [0.2126729, 0.7151522, 0.0721750].map(contrastFixed);
const [BLACK, CLAMP, SCALE, CLIP, OFFSET] = [0.022, 1.414, 1.14, 0.1, 0.027].map(contrastFixed);
const [NORMAL_GROUND, NORMAL_TEXT, REVERSE_GROUND, REVERSE_TEXT] = [0.56, 0.57, 0.65, 0.62].map(contrastFixed);

function log2Fixed(value) {   // 0 < value < 2^31
  const bits = BigInt(value.toString(2).length), mantissa = value << (31n - bits);
  const step = Number((mantissa >> (CONTRAST_BITS - STEP_BITS)) & 31n);
  const rest = ((mantissa * LOG_RECIPROCAL[step] + CONTRAST_HALF) >> CONTRAST_BITS) - CONTRAST_ONE;
  let series = LOGARITHM_SERIES[5];
  for (const coefficient of LOGARITHM_SERIES.slice(0, 5).reverse()) series = coefficient - contrastMultiply(rest, series);
  return ((bits - 31n) << CONTRAST_BITS) + LOG_STEP[step] + contrastMultiply(contrastMultiply(rest, series), NATURAL_TO_BINARY_LOG);
}

function powerOfTwoFixed(power) {   // power < 1
  const whole = power >> CONTRAST_BITS, fraction = power - (whole << CONTRAST_BITS);
  const rest = contrastMultiply(fraction & ((1n << (CONTRAST_BITS - STEP_BITS)) - 1n), BINARY_TO_NATURAL_LOG);
  let series = EXPONENTIAL_SERIES[4];
  for (const coefficient of EXPONENTIAL_SERIES.slice(0, 4).reverse()) series = coefficient + contrastMultiply(rest, series);
  const value = contrastMultiply(POWER_STEP[Number(fraction >> (CONTRAST_BITS - STEP_BITS))], series);
  return whole >= 0n ? value : whole < -62n ? 0n : (value + (1n << (-whole - 1n))) >> -whole;
}

function powerFixed(value, exponent) {
  const log = log2Fixed(value);
  return powerOfTwoFixed(exponent * (log >> CONTRAST_BITS) + contrastMultiply(exponent, log & (CONTRAST_ONE - 1n)));
}

const LUMINANCE = new Map();

/* APCA's screen luminance Y, Q30, with its soft clamp near black. */
function apcaLuminance(rgb) {
  const key = (rgb[0] << 16) | (rgb[1] << 8) | rgb[2];
  let y = LUMINANCE.get(key);
  if (y === undefined) {
    const [red, green, blue] = rgb.map((channel) => APCA_CHANNEL[channel]);
    y = (APCA_RGB[0] * red + APCA_RGB[1] * green + APCA_RGB[2] * blue + CONTRAST_HALF) >> CONTRAST_BITS;
    if (y < BLACK) y += powerFixed(BLACK - y, CLAMP);
    LUMINANCE.set(key, y);
  }
  return y;
}

/* Lc; negative is light text on a dark ground. Exactly the Q30 value, as theme.py's apca() returns it. */
function apcaRgb(txt, bg) {
  const text = apcaLuminance(txt), ground = apcaLuminance(bg);
  let lc;
  if (ground > text) {
    const contrast = contrastMultiply(powerFixed(ground, NORMAL_GROUND) - powerFixed(text, NORMAL_TEXT), SCALE);
    lc = contrast < CLIP ? 0n : (contrast - OFFSET) * 100n;
  } else {
    const contrast = contrastMultiply(powerFixed(ground, REVERSE_GROUND) - powerFixed(text, REVERSE_TEXT), SCALE);
    lc = contrast > -CLIP ? 0n : (contrast + OFFSET) * 100n;
  }
  return Number(lc) / 2 ** 30;
}

/**
 * APCA Lc (signed) and the WCAG 2 ratio of text `fg` on `bg`.
 * @param {string} fg `#rrggbb`
 * @param {string} bg `#rrggbb`
 * @returns {{lc: number, wcag: number}}
 */
export function contrast(fg, bg) {
  return { lc: apcaRgb(unhex(fg), unhex(bg)), wcag: wcagRgb(unhex(fg), unhex(bg)) };
}

const floorsFor = (mode) => (mode === "night" ? THEME.floors.night : THEME.floors.colour);
const pairFloor = (fl, a, b) => fl[`${a}/${b}`] ?? fl["*"] ?? [30, 3.0];

/**
 * Each graded pair `[text, ground]` with its `[Lc, WCAG]` floor in `mode`.
 * @param {string} [mode]
 * @returns {Array<{pair: [string, string], floor: [number, number]}>}
 */
export function floors(mode = "dark") {
  const fl = floorsFor(mode);
  return THEME.pairs.map(([a, b]) => ({ pair: [a, b], floor: pairFloor(fl, a, b) }));
}

/* ------------------------------------------------------------ lattice --- */
// theme.py's _bindings/_unmet/_walk: a pair binds when the later of its two tokens is placed, and a
// token walks its lightness in fixed steps, nearest first, + before -, until its snapped value holds.

function bindings(name, placed, fl, ladder, tint) {
  const out = [];
  for (const [a, b] of THEME.pairs) {
    const [flc, fw] = pairFloor(fl, a, b);
    if (a === name && b in placed) out.push({ kind: "apca", label: `${a}/${b}`, other: placed[b], sense: true, flc, fw });
    else if (b === name && a in placed) out.push({ kind: "apca", label: `${a}/${b}`, other: placed[a], sense: false, flc, fw });
  }
  if (name in ladder) {
    const [prev, flc, sense] = ladder[name];
    out.push({ kind: "ladder", label: `${prev}->${name}`, other: placed[prev], sense, flc });
    for (const other of SURFACES) {
      if (other === name) break;
      out.push({ kind: "distinct", label: `${other}!=${name}`, other: placed[other], flc });
    }
  }
  if (name === "accent" && tint) {
    const [flc, fw] = pairFloor(fl, "on-accent", "accent");
    out.push({ kind: "legible", label: "on-accent/accent", tint, flc, fw });
  }
  return out;
}

/* Near-black and near-white at the theme's own tint, which `on-accent` is chosen between. */
const poles = (tint) => [[q(0.16), tint], [q(0.985), mul(tint, q(0.5))]];

/* Whether pole `i`'s extreme reaches the floor on this accent at all. */
function poleReaches(accent, i, [tint, nh], snap, flc, fw) {
  const c = snap(oklchToRgb(i === 0 ? 0n : ONE, poles(tint)[i][1], cosSin(nh)));
  return Math.abs(apcaRgb(c, accent)) >= flc && wcagRgb(c, accent) >= fw;
}

/* The first binding `c` misses, or null. */
function unmet(c, binds, snap) {
  for (const b of binds) {
    let miss;
    if (b.kind === "apca") {
      const [txt, bg] = b.sense ? [c, b.other] : [b.other, c];
      miss = Math.abs(apcaRgb(txt, bg)) < b.flc || wcagRgb(txt, bg) < b.fw;
    } else if (b.kind === "distinct") {
      miss = same(c, b.other);
    } else if (b.kind === "legible") {
      miss = !(poleReaches(c, 0, b.tint, snap, b.flc, b.fw) || poleReaches(c, 1, b.tint, snap, b.flc, b.fw));
    } else {
      miss = same(c, b.other) || b.sense * (oklab(c)[0] - oklab(b.other)[0]) < q(b.flc);
    }
    if (miss) return b;
  }
  return null;
}

const STEP_Q36 = BigInt(pround(LAT.step_L * 2 ** 36));   // finer than Q28: k steps land within a unit of k * step_L

function walk(L0, C, h, snap, binds) {
  const failed = new Set(), clamped = new Set();   // unmet() depends on the colour alone; past 0 or 1 a side repeats
  const cs = cosSin(h);
  for (let k = 0; k <= LAT.max_steps; k++) {
    for (const sgn of k === 0 ? [0n] : [1n, -1n]) {
      if (clamped.has(sgn)) continue;
      const raw = L0 + sgn * ((BigInt(k) * STEP_Q36 + (1n << 7n)) >> 8n), L = raw > ONE ? ONE : raw < 0n ? 0n : raw;
      if (raw !== L) clamped.add(sgn);
      const c = snap(oklchToRgb(L, C, cs)), key = (c[0] << 16) | (c[1] << 8) | c[2];
      if (failed.has(key)) continue;
      if (!unmet(c, binds, snap)) return [c, k];
      failed.add(key);
    }
  }
  return [null, -1];
}

/* No representable colour holds a floor: theme.py's Unsatisfiable, worded as the panel words it. */
class Unsatisfiable extends Error {
  constructor(token, L0, C, h, snap, binds) {
    const got = hexs(snap(oklchToRgb(L0, C, cosSin(h))));
    const b = unmet(unhex(got), binds, snap);
    super(`colour: token \`${token}\` cannot be placed - no representable colour satisfies ${b.label} at floor ${b.flc} (closest miss ${got})`);
    Object.assign(this, { token, constraint: b.label, floor: b.flc, display: "colour", got });
  }
}

/* --------------------------------------------------------- derivation --- */

/* Each token's ideal (L, C, h), the ladder's signed steps, and the tint and hue the accent's poles use. */
function plan(direction, seed, mode) {
  const d = THEME.directions[direction];
  const [, Cs, hs] = rgbToOklch(unhex(seed));
  const grey = Cs < q(THEME.grey_seed_chroma);
  const hue = grey ? qh(d.default_hue) : hs;
  const [lo, hi] = d.accent_c.map(q);
  const accC = grey ? q(THEME.grey_seed_accent_c) : Cs < lo ? lo : Cs > hi ? hi : Cs;
  const ramp = (L) => Object.fromEntries(Object.entries(L).map(([k, v]) => [k, q(v)]));
  let r, tint, nh, mutedK, semC, acc, fg;
  if (mode === "night") {
    const n = THEME.night;
    [r, nh, tint, mutedK, semC] = [ramp(n.L), qh(n.hue), q(n.tint), q(2.2), q(n.semantic_chroma)];
    const m = qh(n.hue_pull_max), pull = hmod(hue - nh + (540n << HQ)) - (180n << HQ);
    const ah = hmod(nh + mul(pull > m ? m : pull < -m ? -m : pull, q(n.hue_pull_factor)));
    acc = [["accent", r.accent, q(0.09), ah], ["accent-container", r.acc_c, q(0.05), ah],
      ["on-accent-container", r.on_acc_c, q(0.06), ah]];
    fg = ["fg", r.fg, q(0.045), qh(75.0)];
  } else {
    [r, tint, nh, mutedK, semC] = [ramp(d[mode]), q(d.tint), hue, q(2.0), ONE];
    acc = [["accent", r.accent, accC, hue], ["accent-container", r.acc_c, mul(accC, q(0.5)), hue],
      ["on-accent-container", r.on_acc_c, mul(accC, q(0.6)), hue]];
    fg = ["fg", r.fg, mul(tint, q(0.6)), hue];
  }
  const ladder = {};
  for (const [prev, cur, pk, ck] of [["bg", "surface-1", "bg", "s1"], ["surface-1", "surface-2", "s1", "s2"],
    ["surface-2", "surface-3", "s2", "s3"]]) {
    ladder[cur] = [prev, THEME.ladder.colour_dL, r[ck] >= r[pk] ? 1n : -1n];
  }
  const specs = [["bg", r.bg, tint, nh], ["surface-1", r.s1, tint, nh], ["surface-2", r.s2, tint, nh],
    ["surface-3", r.s3, tint, nh], fg, ["muted", r.muted, mul(tint, mutedK), nh],
    ["outline", r.outline, mul(tint, q(1.6)), nh], acc[0], ["on-accent"], acc[1], acc[2]];
  for (const [k, sm] of Object.entries(THEME.semantic)) {
    if (!k.startsWith("_")) specs.push([k, q(sm.L[mode]), mul(q(sm.c), semC), qh(sm.h)]);
  }
  return { specs, ladder, tint, nh };
}

/* A server's colour as an ideal (L, C, h) and the lattice it walks on: a grey keeps to the neutral axis. @req UI-61 */
function givenPoint(g) {
  const [L, C, h] = rgbToOklch(g);
  return g[0] === g[1] && g[1] === g[2] ? [[L, 0n, 0n], snap565Axis] : [[L, C, h], snap565];
}

/* A given token walks from the server's colour and answers to no ladder floor. */
function givenSpec(spec, given, ladder) {
  const name = spec[0];
  if (!(name in given)) return [spec, snap565, ladder];
  const lad = { ...ladder };
  delete lad[name];
  const [point, snap] = givenPoint(given[name]);
  return [[name, ...point], snap, lad];
}

/* on-accent is decided: the pole reading better on the snapped accent, else the other, walked outward. */
function placeOnAccent(t, fl, ladder, tint, nh) {
  const p = poles(tint);
  const c0 = snap565(oklchToRgb(p[0][0], p[0][1], cosSin(nh))), c1 = snap565(oklchToRgb(p[1][0], p[1][1], cosSin(nh)));
  const [flc, fw] = pairFloor(fl, "on-accent", "accent");
  const reach = [0, 1].map((i) => poleReaches(t.accent, i, [tint, nh], snap565, flc, fw));
  let first = Math.abs(apcaRgb(c1, t.accent)) > Math.abs(apcaRgb(c0, t.accent)) ? 1 : 0;
  if (!reach[first]) first = 1 - first;
  const binds = bindings("on-accent", t, fl, ladder);
  const [c, k] = reach[first] ? walk(p[first][0], p[first][1], nh, snap565, binds) : [null, -1];
  if (!c) throw new Unsatisfiable("on-accent", p[first][0], p[first][1], nh, snap565, binds);
  return [c, k];
}

/* theme.py's _colour_tokens on RGB565: every token placed against partners already on the lattice. */
function place(direction, seed, mode, given) {
  const { specs, ladder, tint, nh } = plan(direction, seed, mode);
  const fl = floorsFor(mode);
  const t = {}, steps = {};
  for (const raw of specs) {
    const [spec, snap, lad] = givenSpec(raw, given, ladder);
    if (spec.length === 1) {
      [t["on-accent"], steps["on-accent"]] = placeOnAccent(t, fl, ladder, tint, nh);
      continue;
    }
    const [name, L, C, h] = spec;
    const binds = bindings(name, t, fl, lad, [tint, nh]);
    const [c, k] = walk(L, C, h, snap, binds);
    if (!c) throw new Unsatisfiable(name, L, C, h, snap, binds);
    [t[name], steps[name]] = [c, k];
  }
  return { t, steps };
}

/* ------------------------------------------------------------ message --- */
// panel/main/plug_view.c's read_theme(): what a panel takes from dn/lumilang/theme and what it refuses.

const REFUSED_MAX = 8;

function refuse(refused, key, why) {
  if (Object.keys(refused).length < REFUSED_MAX) refused[String(key).slice(0, 23).replace(/[^A-Za-z0-9_-]/g, "?")] = why;
}

function takeColors(colors, refused) {
  const given = {};
  for (const [k, v] of Object.entries(colors)) {
    if (!TOKENS.includes(k)) refuse(refused, k, "not a token");
    else if (!isHex(v)) refuse(refused, k, "not #rrggbb");
    else given[k] = v.toLowerCase();
  }
  return given;
}

const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/**
 * What a panel takes from a dn/lumilang/theme message, and what it refuses, as plug_view.c reads it.
 * @param {unknown} msg the message, parsed
 * @returns {{seed?: string, mode?: string, colors: Record<string, string>, refused: Record<string, string>}}
 */
export function checkMessage(msg) {
  const out = { colors: {}, refused: {} };
  if (!isObject(msg)) return out;
  for (const [k, v] of Object.entries(msg)) {
    if (k === "seed") {
      if (isHex(v)) out.seed = v.toLowerCase();
      else refuse(out.refused, k, "not #rrggbb");
    } else if (k === "mode") {
      if (MODES.includes(v)) out.mode = v;
      else refuse(out.refused, k, "not dark, light or night");
    } else if (k === "colors" && isObject(v)) {
      out.colors = takeColors(v, out.refused);
    } else {
      refuse(out.refused, k, "not seed, mode or colors");
    }
  }
  return out;
}

/* ------------------------------------------------------------- public --- */

/** `direction-mode`, as the panel names its theme on up/lumilang/theme. @type {(direction: string, mode: string) => string} */
export const themeId = (direction, mode) => `${direction}-${mode}`;

/**
 * A panel's theme id (up/lumilang/theme's `theme`) as its direction, mode and display class; null if it is none.
 * @param {string} id
 * @returns {{direction: string, mode: string, display: string} | null}
 */
export function parseThemeId(id) {
  const [direction, mode, display = "colour", ...rest] = String(id).split("-");
  return THEME.directions[direction] && MODES.includes(mode) && !rest.length ? { direction, mode, display } : null;
}

/**
 * Every token for a seed, a direction and a mode, with a server's colours walked onto the floors - what
 * lumilang/theme.py's derive() and the panel's lumilang_theme_give() produce on the colour display class.
 *
 * `walked`, `refused` and `ignored` are what the panel reports on up/lumilang/theme: each given colour the
 * floors moved, `[given, shown]`; each key it could not take, with why; `"night"` when the colours were
 * ignored at night. When no representable colour holds a floor, `tokens` is null and `error` says which
 * token, pair and floor, worded as the panel's `{"theme", "error"}` answer; the panel keeps its old theme.
 *
 * @param {{seed?: string, direction?: string, mode?: string, overrides?: Record<string, string>}} [theme]
 * @returns {{theme: string, tokens: Record<string, string> | null, walked: Record<string, [string, string]>,
 *   refused: Record<string, string>, ignored?: string,
 *   error?: {message: string, token: string, constraint: string, floor: number, got: string}}}
 */
export function derive({ seed, direction = DEFAULT.direction, mode = DEFAULT.mode, overrides = {} } = {}) {
  if (!THEME.directions[direction]) throw new TypeError(`no such direction: ${direction}`);
  if (!MODES.includes(mode)) throw new TypeError(`no such mode: ${mode}`);
  const refused = {};
  if (seed !== undefined && !isHex(seed)) {
    refuse(refused, "seed", "not #rrggbb");
    seed = undefined;
  }
  const valid = takeColors(isObject(overrides) ? overrides : {}, refused);
  const any = Object.keys(valid).length > 0;
  const given = mode === "night" ? {} : Object.fromEntries(Object.entries(valid).map(([k, v]) => [k, unhex(v)]));
  const out = { theme: themeId(direction, mode), tokens: null, walked: {}, refused };
  if (any && mode === "night") out.ignored = "night";
  let placed;
  try {
    placed = place(direction, (seed ?? THEME.directions[direction].seed).toLowerCase(), mode, given);
  } catch (e) {
    if (!(e instanceof Unsatisfiable)) throw e;
    const { message, token, constraint, floor, got } = e;
    return { ...out, error: { message, token, constraint, floor, got } };
  }
  out.tokens = Object.fromEntries(TOKENS.map((k) => [k, hexs(placed.t[k])]));
  for (const k of TOKENS) {
    if (k in given && placed.steps[k] > 0) out.walked[k] = [hexs(given[k]), out.tokens[k]];
  }
  return out;
}

/* The order the panel places tokens in: a pair binds the later of its two. */
const ORDER = plan(DEFAULT.direction, DEFAULT.seed, DEFAULT.mode).specs.map(([name]) => name);

/**
 * Per overridden token, what the panel shows before any walk (a grey on the neutral axis) and each floor it
 * answers to - a pair whose other token the panel places first, taken from `tokens`, and for `accent` that
 * some `on-accent` can be read on it - as the panel grades it. `ok: false` is exactly a token derive() walks;
 * cheap enough for every keystroke. Night ignores given colours, so it is graded as dark.
 * @param {{seed?: string, direction?: string, mode?: string}} theme the theme the overrides are laid over
 * @param {Record<string, string>} tokens the panel's tokens, such as derive({...theme, overrides}).tokens
 * @param {Record<string, string>} overrides token -> `#rrggbb`
 * @returns {Record<string, {ok: boolean, refused?: string, shown?: string, floors: Array<{pair: string,
 *   lc?: number, wcag?: number, floor: [number, number], ok: boolean}>}>}
 */
export function checkOverrides({ seed, direction = DEFAULT.direction, mode = DEFAULT.mode } = {}, tokens, overrides) {
  const graded = mode === "night" ? "dark" : mode;
  const { tint, nh } = plan(direction, isHex(seed) ? seed : THEME.directions[direction].seed, graded);
  const fl = floorsFor(graded);
  const out = {};
  for (const [k, v] of Object.entries(overrides)) {
    if (!TOKENS.includes(k) || !isHex(v)) {
      out[k] = { ok: false, refused: TOKENS.includes(k) ? "not #rrggbb" : "not a token", floors: [] };
      continue;
    }
    const [[L, C, h], snap] = givenPoint(unhex(v));
    const shown = snap(oklchToRgb(L, C, cosSin(h)));
    const first = Object.fromEntries(ORDER.slice(0, ORDER.indexOf(k)).map((t) => [t, unhex(tokens[t])]));
    const floors = bindings(k, first, fl, {}, [tint, nh]).map((b) => {
      const ok = !unmet(shown, [b], snap);
      if (b.kind !== "apca") return { pair: b.label, floor: [b.flc, b.fw], ok };
      const [txt, bg] = b.sense ? [shown, b.other] : [b.other, shown];
      return { pair: b.label, lc: apcaRgb(txt, bg), wcag: wcagRgb(txt, bg), floor: [b.flc, b.fw], ok };
    });
    out[k] = { ok: floors.every((f) => f.ok), shown: hexs(shown), floors };
  }
  return out;
}

/**
 * A random seed, `#rrggbb`: any hue, at a chroma and lightness that read as a colour. Deterministic for a given `rng`.
 * @param {() => number} [rng] uniform in [0, 1)
 * @returns {string}
 */
export function randomSeed(rng = Math.random) {
  const h = rng() * 360, C = 0.10 + rng() * 0.12, L = 0.55 + rng() * 0.2;
  return hexs(oklchToRgb(q(L), q(C), cosSin(qh(h))));
}

/**
 * A random theme for a "surprise me" button: a random seed in a random direction (or the one given), in
 * `mode` (a person's light or dark is theirs, not chance's). Every one derives; one that would not is drawn again.
 * @param {{rng?: () => number, direction?: string, mode?: string}} [opts]
 * @returns {{seed: string, direction: string, mode: string}}
 */
export function randomTheme({ rng = Math.random, direction, mode = DEFAULT.mode } = {}) {
  for (;;) {
    const theme = { seed: randomSeed(rng), direction: direction ?? DIRECTIONS[Math.floor(rng() * DIRECTIONS.length)].id, mode };
    if (derive(theme).tokens) return theme;
  }
}

/**
 * The dn/lumilang/theme message that puts this theme on a panel, with no firmware change. The message names no
 * direction, so a theme with one goes as all its colours, which a panel in any direction takes unwalked; one
 * without goes as its overrides over the panel's own direction. At night a panel ignores colours, so none
 * are sent. Throws on a key the panel would refuse, or a theme no colour satisfies.
 * @param {{seed?: string, direction?: string, mode?: string, overrides?: Record<string, string>}} theme
 * @returns {{seed?: string, mode?: string, colors?: Record<string, string>}}
 */
export function toThemeMessage({ seed, direction, mode, overrides = {} }) {
  const msg = {};
  if (seed !== undefined || direction !== undefined) msg.seed = seed ?? THEME.directions[direction]?.seed;
  if (mode !== undefined || direction !== undefined) msg.mode = mode ?? DEFAULT.mode;
  if (msg.mode !== "night") msg.colors = overrides;
  const took = checkMessage(msg);
  if (Object.keys(took.refused).length) throw new TypeError(`a panel refuses ${JSON.stringify(took.refused)}`);
  const out = { seed: took.seed, mode: took.mode, colors: took.colors };
  if (msg.colors && direction !== undefined) {
    const d = derive({ seed: out.seed, direction, mode: out.mode, overrides });
    if (d.error) throw new RangeError(d.error.message);
    out.colors = d.tokens;
  }
  for (const k of ["seed", "mode"]) if (out[k] === undefined) delete out[k];
  if (!Object.keys(out.colors).length) delete out.colors;
  return out;
}
