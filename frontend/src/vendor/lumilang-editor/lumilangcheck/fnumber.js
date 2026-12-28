/* The value language's arithmetic (FMT-30), a mirror of the engine's lumilang_value_number.inc: IEEE-754 single precision, so a
 * JavaScript number here is always a float32 and every operator rounds once (Math.fround of the double result is that one rounding
 * for + - * / and the remainder). A result past +-3.4028235e38 is held there, a /0 and a %0 are 0, nothing is NaN or infinite.
 * The kernels the engine runs in integers (the square root, log2, 2^x, the CORDIC arctangent, the sine table, the decimal reader
 * and writer) are the same integers here, on BigInt where the engine uses wide words, so a result matches bit for bit.
 * A departure from the C is a bug here; test_value_v5.mjs holds both to the engine's corpus and its probe.
 * @req FMT-30 @req UI-42 */

const f = Math.fround;
const F32 = new Float32Array(1), U32 = new Uint32Array(F32.buffer);
const bitsOf = (x) => { F32[0] = x; return U32[0]; };
const ofBits = (b) => { U32[0] = b; return F32[0]; };

/** The largest float the engine holds a result at. */
const NUMBER_MAX = ofBits(0x7f7fffff);
/** The float32 bits of `x`, and the float32 of bits. */
export const floatBits = bitsOf, floatOf = ofBits;
/** An operator's result kept finite: past the range it is held, a NaN reads 0. */
export const hold = (x) => (x > NUMBER_MAX ? NUMBER_MAX : x < -NUMBER_MAX ? -NUMBER_MAX : x !== x ? 0 : x);
const held = (negative) => (negative ? -NUMBER_MAX : NUMBER_MAX);
const bitLength = (x) => (x ? x.toString(2).length : 0);

/** `mantissa` (24 bits, the leading one at bit 23, or 0) x 2^`exponent` as a float; held past the range, 0 under 2^-126. */
function build(mantissa, exponent, negative) {
  if (!mantissa) return 0;
  const biased = exponent + 23 + 127;
  if (biased >= 255) return held(negative);
  if (biased <= 0) return 0;
  return ofBits(((negative ? 0x80000000 : 0) | (biased << 23) | (mantissa & 0x7fffff)) >>> 0);
}

/** `x` x 2^`exponent` as a float, rounded once to nearest, ties to even; `inexact`: a part already dropped below `x`. */
function bigFloat(x, exponent, inexact, negative) {
  let top = bitLength(x), mantissa, guard = 0;
  if (!top) return 0;
  if (top >= 24) {
    mantissa = Number(x >> BigInt(top - 24));
    if (top >= 25) {
      guard = Number((x >> BigInt(top - 25)) & 1n);
      inexact = inexact || (x & ((1n << BigInt(top - 25)) - 1n)) !== 0n;
    }
  } else {
    mantissa = Number(x << BigInt(24 - top));
  }
  if (guard && (inexact || mantissa & 1) && ++mantissa >> 24) { mantissa >>= 1; top++; }
  return build(mantissa, top - 24 + exponent, negative);
}

/** `raw` (digits and at most one point) as the float nearest it, rounded once, in integers: 27 digits decide, a later one only a tie. Held past 3.4e38, 0 under 1.2e-38. */
export function numberOfDigits(raw) {
  let x = 0n, point = false, inexact = false, scale = 0, digits = 0;
  for (const c of raw) {
    if (c === ".") { point = true; continue; }
    if (digits < 27) {
      if (digits || c !== "0") { digits++; x = x * 10n + BigInt(c); }
      scale -= point;
    } else {
      inexact = inexact || c !== "0";
      scale += !point;
    }
  }
  if (!x) return 0;
  if (scale > 39) return NUMBER_MAX;
  if (scale < -80) return 0;
  let shift = 0;
  if (scale >= 0) {
    x *= 10n ** BigInt(scale);
  } else {
    shift = 320 - bitLength(x);   // the top bit at the top, as the engine's 320 bits have it
    x <<= BigInt(shift);
    const divisor = 10n ** BigInt(-scale);
    inexact = inexact || x % divisor !== 0n;
    x /= divisor;
  }
  return bigFloat(x, -shift, inexact, false);
}

/** `value` as text at `decimals` places (0..6), the whole part zero-filled to `pad` digits: the float's exact value at 7 significant digits (12345.6, not its 12345.599609), then half away from zero at `decimals` (2.675 shows 2.68). */
function numberText(value, decimals, pad) {
  const bits = bitsOf(value), magnitude = value < 0 ? -value : value;
  let first = 7;
  for (let power = 1; first > 0 && magnitude >= power; power *= 10) first--;
  let exponent = (bits >>> 23) & 0xff;
  let x = BigInt((bits & 0x7fffff) | (exponent ? 0x800000 : 0));
  exponent = (exponent || 1) - 127 - 23;
  for (let place = 0; place < first; place++) x *= 10n;
  if (exponent >= 0) x <<= BigInt(exponent);
  else if (-exponent <= 318) x = (x + (1n << BigInt(-exponent - 1))) >> BigInt(-exponent);   // a half up, then the fraction dropped
  else x = 0n;
  const digits = new Array(72);
  let end = 64, at = end, written = 0, whole = 0;
  do {
    digits[--at] = String(Number(x % 10n));
    x /= 10n;
    if (++written === first) digits[--at] = ".";
    else if (written > first) whole++;
  } while ((written <= first || x || whole < pad) && at > 3);
  if (decimals < first) {   // the dropped digits' first decides, a carry walking left
    const point = end - first - 1;
    let up = digits[point + 1 + decimals] >= "5";
    end = decimals ? point + 1 + decimals : point;
    for (let back = end - 1; up && back >= at; back--) {
      if (digits[back] === ".") continue;
      up = digits[back] === "9";
      digits[back] = up ? "0" : String(Number(digits[back]) + 1);
    }
    if (up) digits[--at] = "1";
  }
  for (let place = first; place < decimals; place++) {
    if (place === 0) digits[end++] = ".";
    digits[end++] = "0";
  }
  let zero = true;
  for (let scan = at; scan < end; scan++) zero = zero && (digits[scan] === "0" || digits[scan] === ".");
  if (bits >>> 31 && !zero) digits[--at] = "-";
  return digits.slice(at, end).join("");
}

/** A value as a label writes it: `decimals` < 0 up to 4 places with trailing zeros dropped; `pad` zero-fills the whole part to that many digits and never cuts a wider one. */
export function formatNumber(value, decimals, pad) {
  let text = numberText(value, decimals < 0 ? 4 : decimals, pad);
  if (decimals < 0 && text.includes(".")) {
    text = text.replace(/0+$/, "").replace(/\.$/, "");
    if (text === "-0") text = "0";
  }
  return text;
}

/** A float's mantissa (24 bits, the leading one at bit 23) and the power of two it is scaled by; null for 0. */
function parts(value) {
  const bits = bitsOf(value) & 0x7fffffff;
  if (bits < 0x800000) return null;
  return { m: (bits & 0x7fffff) | 0x800000, e: (bits >>> 23) - 127 - 23 };
}

const isqrt = (w) => {
  let s = BigInt(Math.floor(Math.sqrt(Number(w))));
  while (s * s > w) s--;
  while ((s + 1n) * (s + 1n) <= w) s++;
  return s;
};

/** sqrt(value), rounded once from the mantissa's own root; 0 for 0 or less. */
function squareRoot(value) {
  const p = value > 0 ? parts(value) : null;
  if (!p) return 0;
  let { m, e } = p;
  if (e & 1) { m *= 2; e--; }
  const w = BigInt(m) << 38n, s = isqrt(w);
  let root = s + (w - s * s > s ? 1n : 0n);   // round(sqrt(m x 2^38)): 31 or 32 bits
  let shift = bitLength(root) - 24;
  root = (root + (1n << BigInt(shift - 1))) >> BigInt(shift);
  if (root >> 24n) { root >>= 1n; shift++; }
  return build(Number(root), (e - 38) / 2 + shift, false);
}

/** log2 of a positive float, from its exponent and 24 bits of its mantissa's log by squaring. */
function log2(value) {
  const p = parts(value);
  if (!p) return 0;
  let mantissa = BigInt(p.m) << 8n, fraction = 0;   // [1, 2) in Q31
  for (let bit = 23; bit >= 0; bit--) {
    const square = mantissa * mantissa, high = square >> 32n;   // [1, 4) in Q62
    if (high >> 31n) { mantissa = high; fraction |= 1 << bit; }
    else mantissa = (high << 1n) | ((square & 0xffffffffn) >> 31n);
  }
  return f(f(p.e + 23) + f(fraction * (1 / 16777216)));
}

/** 2^(2^-k) x 2^30, k = 1..24. */
const EXPONENT_STEPS = [
  1518500250, 1276901417, 1170923762, 1121280436, 1097253708, 1085434106, 1079572136, 1076653033, 1075196443,
  1074468888, 1074105294, 1073923544, 1073832680, 1073787251, 1073764537, 1073753181, 1073747502, 1073744663,
  1073743244, 1073742534, 1073742179, 1073742001, 1073741913, 1073741868,
].map(BigInt);

/** 2^`power`: its floor as the exponent, 24 bits of its fraction by the table; held past 2^128, 0 under 2^-126. */
function powerOfTwo(power) {
  if (!(power < 128)) return NUMBER_MAX;
  if (!(power > -126)) return 0;
  const whole0 = Math.trunc(power), floor = whole0 - (power < whole0 ? 1 : 0);
  const fraction = Math.trunc(f(f(power - floor) * 16777216));
  let result = 1n << 30n;
  for (let bit = 0; bit < 24; bit++) {
    if (!((fraction >> (23 - bit)) & 1)) continue;
    result = (result * EXPONENT_STEPS[bit]) >> 30n;
  }
  result = (result + 64n) >> 7n;   // Q30 to 24 bits
  let whole = floor;
  if (result >> 24n) { result >>= 1n; whole++; }
  return build(Number(result), whole - 23, false);
}

/** roundf: halves away from zero, a zero keeping its sign. */
const roundWhole = (x) => (x < 0 || Object.is(x, -0) ? -Math.floor(-x + 0.5) : Math.floor(x + 0.5));
/** `op` "floor", "ceil" or "round" of a float: the engine's roundf, a step back where it rounded past (so a ceil of -0.75 is +0, of -0.3 is -0). */
function whole(op, x) {
  let cut = Math.abs(x) >= 8388608 ? x : roundWhole(x);
  if (op === "floor" && cut > x) cut -= 1;
  if (op === "ceil" && cut < x) cut += 1;
  return cut;
}

/** pow(): exact by squaring for a whole exponent up to 64, else 2^(b log2 |a|); 0 where the real result is not a number. */
function power(a, b) {
  if (b === 0) return 1;
  const isWhole = Math.floor(b) === b, small = b > -64 && b < 64;
  const odd = isWhole && b > -16777216 && b < 16777216 && (b | 0) & 1;
  if (a <= 0 && (a === 0 || !isWhole)) return 0;
  let magnitude = a < 0 ? -a : a, result = 1;
  if (isWhole && small) {
    for (let left = b < 0 ? -b : b; left; left >>= 1, magnitude = hold(f(magnitude * magnitude))) if (left & 1) result = hold(f(result * magnitude));
    if (b < 0) result = result !== 0 ? f(1 / result) : NUMBER_MAX;
  } else {
    result = powerOfTwo(f(b * log2(magnitude)));
  }
  return a < 0 && odd ? -result : result;
}

/** atan(2^-k) in degrees x 2^24. */
const STEPS = [
  754974720, 445687602, 235489088, 119537938, 60000934, 30029717, 15018523, 7509720, 3754917, 1877466, 938734,
  469367, 234684, 117342, 58671, 29335, 14668, 7334, 3667, 1833, 917, 458, 229, 115, 57, 29, 14, 7,
];

/** The angle of (`up`, `across`) in degrees, (-180, 180]; 0 at the origin. CORDIC over 29 significant bits of the two floats aligned to one scale. */
function arctangent(up, across) {
  const u = parts(up), a = parts(across);
  let angle = 0;
  if (!u && !a) return 0;
  if (!a) {
    angle = 90 << 24;
  } else if (u) {
    const top = Math.max(u.e, a.e), gapUp = top - u.e, gapAcross = top - a.e;
    let vx = gapAcross < 29 ? (a.m << 4) >> gapAcross : 0, vy = gapUp < 29 ? (u.m << 4) >> gapUp : 0;
    for (let step = 0; step < 28; step++) {
      const dx = vx >> step, dy = vy >> step;
      if (vy >= 0) { vx += dy; vy -= dx; angle += STEPS[step]; }
      else { vx -= dy; vy += dx; angle -= STEPS[step]; }
    }
  }
  let degrees = f(f(angle) * (1 / 16777216));
  if (across < 0) degrees = f(180 - degrees);
  return up < 0 ? -degrees : degrees;
}

/** The one table: round(sin(d degrees) x 32768) for d 0..90. */
const SIN90 = [
  0, 572, 1144, 1715, 2286, 2856, 3425, 3993, 4560, 5126, 5690, 6252, 6813, 7371, 7927, 8481, 9032, 9580, 10126,
  10668, 11207, 11743, 12275, 12803, 13328, 13848, 14365, 14876, 15384, 15886, 16384, 16877, 17364, 17847, 18324,
  18795, 19261, 19720, 20174, 20622, 21063, 21498, 21926, 22348, 22763, 23170, 23571, 23965, 24351, 24730, 25102,
  25466, 25822, 26170, 26510, 26842, 27166, 27482, 27789, 28088, 28378, 28660, 28932, 29197, 29452, 29698, 29935,
  30163, 30382, 30592, 30792, 30983, 31164, 31336, 31499, 31651, 31795, 31928, 32052, 32166, 32270, 32365, 32449,
  32524, 32588, 32643, 32688, 32723, 32748, 32763, 32768,
];
const STEPS_A_DEGREE = 4096, TURN = 360 * STEPS_A_DEGREE;
const sinDegrees = (d) => (d <= 90 ? SIN90[d] : d <= 180 ? SIN90[180 - d] : d <= 270 ? -SIN90[d - 180] : -SIN90[360 - d]);

/** sin of `degrees`: reduced mod 360 exactly, then 1/4096 degree steps interpolated between the table's whole degrees. */
function sine(degrees) {
  const turn = degrees % 360;
  let step = roundWhole(f(turn * STEPS_A_DEGREE)) % TURN;
  if (step < 0) step += TURN;
  const index = Math.trunc(step / STEPS_A_DEGREE), part = step % STEPS_A_DEGREE, s0 = sinDegrees(index), s1 = sinDegrees(index + 1);
  return f(f(s0 * STEPS_A_DEGREE + (s1 - s0) * part) * (1 / (32768 * STEPS_A_DEGREE)));
}

/** cos, sin, tan, asin or acos of a float, in degrees. */
function trig(op, a) {
  if (op === "asin" || op === "acos") {   // 0 outside [-1, 1]; the side as sqrt((1-x)(1+x))
    if (a > 1 || a < -1) return 0;
    const side = squareRoot(f(f(1 - a) * f(1 + a)));
    return op === "acos" ? arctangent(side, a) : arctangent(a, side);
  }
  const s = sine(op === "cos" ? f(a + 90) : a);
  if (op !== "tan") return s;
  const c = sine(f(a + 90));
  return c !== 0 ? hold(f(s / c)) : 0;
}

/** `x` mod `n` in [0, n); 0 for `n <= 0`. */
const wrapped = (x, n) => {
  if (!(n > 0)) return 0;
  let rest = x % n;
  if (rest < 0) rest = f(rest + n);
  return rest < n ? rest : 0;
};

/** rand(seed)'s hash: Chris Wellons' "triple32" finalizer. */
function hash(x) {
  x ^= x >>> 16; x = Math.imul(x, 0x7feb352d) >>> 0; x ^= x >>> 15; x = Math.imul(x, 0x846ca68b) >>> 0;
  return (x ^ (x >>> 16)) >>> 0;
}

/** A binary operator of the evaluator, by the characters it is written with or its function's name, over two floats. */
export const BINARY = {
  "<": (a, b) => +(a < b), ">": (a, b) => +(a > b), "<=": (a, b) => +(a <= b), ">=": (a, b) => +(a >= b),
  "+": (a, b) => hold(f(a + b)), "-": (a, b) => hold(f(a - b)), "*": (a, b) => hold(f(a * b)), "/": (a, b) => (b !== 0 ? hold(f(a / b)) : 0),
  "%": (a, b) => (b !== 0 ? a % b : 0),
  min: (a, b) => (a < b ? a : b), max: (a, b) => (a > b ? a : b), pow: power, atan2: arctangent,
  hypot: (a, b) => squareRoot(hold(f(f(a * a) + f(b * b)))), wrap: wrapped,
};

/** A function of one float of the evaluator, by name. */
export const UNARY = {
  cos: (a) => trig("cos", a), sin: (a) => trig("sin", a), tan: (a) => trig("tan", a), asin: (a) => trig("asin", a), acos: (a) => trig("acos", a),
  floor: (a) => whole("floor", a), ceil: (a) => whole("ceil", a), round: (a) => whole("round", a),
  abs: (a) => (a < 0 ? -a : a), sqrt: squareRoot, sign: (a) => (a > 0 ? 1 : a < 0 ? -1 : 0),
  log10: (a) => (a > 0 ? f(log2(a) * f(0.30102999566)) : 0),
  rand: (a) => f((hash(whole("floor", hold(a < -2e9 ? -2e9 : a > 2e9 ? 2e9 : a)) >>> 0) >>> 8) * (1 / 16777216)),
};

/** `x` clamped to `[lo, hi]`; `lo > hi` lands on `hi`. */
export const clamp = (x, lo, hi) => { if (x < lo) x = lo; if (x > hi) x = hi; return x; };

/** c + (x-a)*(d-c)/(b-a): unclamped; a == b gives c. */
export const map = (x, a, b, c, d) => (a === b ? c : hold(f(c + f(hold(f(f(x - a) * f(d - c))) / f(b - a)))));

/** `mm` millimetres as pixels at `dpi`, as the engine places them: thousandths first, then rounded up past a slack of 1/20 px, a length past 4096 px held there, a negative one 0. */
export function millimetres(mm, dpi) {
  if (!(mm >= 0)) return 0;
  const milli = f(mm * 1000);
  if (milli > Math.floor((4096 * 25400) / dpi)) return 4096;
  const scaled = roundWhole(milli) * dpi;
  return Math.floor(scaled / 25400) + (scaled % 25400 > 1270 ? 1 : 0);
}
