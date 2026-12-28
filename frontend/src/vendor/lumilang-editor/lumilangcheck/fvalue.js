/* A value string (FMT-29, V5.1): text outside braces, lumiexpr inside, compiled to one byte program and run by one
 * evaluator with a typed result. A mirror of the engine's lumilang_value.inc: the same grammar, the same bytes (so the
 * 255-byte program is the engine's: a literal is the top bytes of its float32), the same refusals and the same single
 * precision arithmetic (fnumber.js, a mirror of lumilang_value_number.inc, bit for bit). A departure from the C is a bug
 * here; test_value_v5.mjs holds both to the engine's corpus and a probe recorded from its compiler.
 * `has(key)` and a unary `!` are the owner's additions to the engine's grammar.
 * @req FMT-29 @req UI-142 */
import { BINARY, UNARY, clamp, floatBits, floatOf, formatNumber, hold, map, millimetres, numberOfDigits } from "./fnumber.js";

/** The engine's caps (lumilang_value.inc): program bytes, source bytes, stack, texts an evaluation names, distinct keys, quoted levels, expression depth. */
export const VALUE_LIMITS = { program: 255, source: 255, stack: 48, texts: 12, names: 8, nest: 4, depth: 8, nameLength: 63, prefixes: 16, room: 160, padMax: 16, uptimeWrap: 15120000 };

/** lumilang_value.inc's opcodes; NOT and HAS are the additions. */
const OP = {
  NUM0: 0, VAR: 5, I: 6, TOTAL: 7, TICK: 8, MM: 9, PCT: 10, TERN: 11, OR: 12, AND: 13, EQ: 14, NE: 15, LT: 16, GT: 17, LE: 18, GE: 19,
  ADD: 20, SUB: 21, MUL: 22, DIV: 23, MOD: 24, MIN: 25, MAX: 26, POW: 27, ATAN2: 28, HYPOT: 29, WRAP: 30, FIXED: 31, PAD: 32,
  NEG: 33, COS: 34, SIN: 35, TAN: 36, ASIN: 37, ACOS: 38, FLOOR: 39, CEIL: 40, ROUND: 41, ABS: 42, SQRT: 43, SIGN: 44, LOG10: 45, RAND: 46,
  CLAMP: 47, MAP: 48, MIX: 49, RAMP: 50, LIT: 51, OUT: 52, BEG: 53, END: 54, NOT: 55, HAS: 56,
};
/** The names a unit reads in a line's point: N% is N x `pct`, as lumilang_value.inc's VALUE_UNITS has them (`px` and `deg` read none). */
const LINE_UNITS = { mm: "mm", "%": "pct", vw: "vw", vh: "vh" };
const FUNCTIONS = "cos sin tan asin acos floor ceil round abs sqrt sign log10 rand min max pow atan2 hypot wrap clamp map fixed pad mix ramp".split(" ");
const FUNCTION_OPS = [OP.COS, OP.SIN, OP.TAN, OP.ASIN, OP.ACOS, OP.FLOOR, OP.CEIL, OP.ROUND, OP.ABS, OP.SQRT, OP.SIGN, OP.LOG10, OP.RAND,
  OP.MIN, OP.MAX, OP.POW, OP.ATAN2, OP.HYPOT, OP.WRAP, OP.CLAMP, OP.MAP, OP.FIXED, OP.PAD, OP.MIX, OP.RAMP];
/** The names a value may call, each with its arity (`has` takes a key; `ramp` takes two more for each stop past its first). */
export const VALUE_FUNCTIONS = Object.fromEntries([...FUNCTIONS.map((name, k) => [name, FUNCTION_OPS[k] === OP.MAP ? 5 : [OP.CLAMP, OP.MIX, OP.RAMP].includes(FUNCTION_OPS[k]) ? 3 : FUNCTION_OPS[k] >= OP.NEG ? 1 : 2]), ["has", 1]]);
/** Binary operators by the characters they are written with, tried in this order. */
const INFIX = [["<=", OP.LE], [">=", OP.GE], ["==", OP.EQ], ["!=", OP.NE], ["||", OP.OR], ["&&", OP.AND], ["*", OP.MUL], ["/", OP.DIV], ["%", OP.MOD], ["+", OP.ADD], ["-", OP.SUB], ["<", OP.LT], [">", OP.GT]];
const PRECEDENCE = [1, 2, 3, 3, 4, 4, 4, 4, 5, 5, 6, 6, 6];   // by op - OP.OR
const OP_TEXT = Object.fromEntries(INFIX.map(([text, op]) => [op, text]));

export class ValueError extends Error {
  /** `at`..`end`: bytes of the source (the API maps them to characters); `code` names the fault; `what` is wrong, `fix` mends it. */
  constructor(code, what, fix, at, end, extra = {}) {
    super(what);
    Object.assign(this, { code, what, fix, at, end }, extra);
  }
}

const encoder = new TextEncoder(), decoder = new TextDecoder();
const digit = (c) => c >= 0x30 && c <= 0x39;
const alpha = (c) => ((c | 32) >= 0x61 && (c | 32) <= 0x7a) || c === 0x5f;
const ch = (s) => s.charCodeAt(0);

/** The compiler: `vp_cc_t`. Limits are measured, not enforced while parsing, so a refusal can name its number. */
class Compiler {
  constructor(source, line = false) {
    this.line = line;              // a line's or polygon's point: a unit reads its name times N (mm, pct, vw, vh), as the engine's compile_unit() does
    this.unitOnly = new Set();     // the keys a unit introduced and nothing reads as a state key
    this.src = source;
    this.b = encoder.encode(source);
    this.e = this.b.length;
    this.p = 0;
    this.o = [0];                  // [flags | names][code][name ids]
    this.sp = 0; this.msp = 0;     // stack now, deepest
    this.nt = 0;                   // texts an evaluation names: distinct keys and templates
    this.depth = 0; this.mdepth = 0;
    this.tdepth = 0; this.mtdepth = 0;
    this.names = [];               // distinct keys, in program order
    this.flags = 0;
    this.firstExcess = null;       // the first key past the cap
    this.readNames = new Set();    // keys a program reads (`has` alone reads none)
    this.topCollapsed = false;
    this.overNest = null;
    this.units = new Set();   // the unit literals read
  }

  emit(op, eff = 0) {
    this.o.push(op);
    this.sp += eff;
    if (this.sp > this.msp) this.msp = this.sp;
  }
  /** A run of text, copied into the program. */
  emitRun(a, len) {
    this.emit(OP.LIT);
    this.emit(len & 255);
    for (let k = 0; k < len; k++) this.emit(this.b[a + k]);
  }
  fail(code, what, fix, at = this.p, end = at + 1, extra) { throw new ValueError(code, what, fix, at, Math.max(end, at), extra); }
  peek() {
    while (this.p < this.e && this.b[this.p] === 0x20) this.p++;
    return this.p < this.e ? this.b[this.p] : 0;
  }
  suffix(word) {
    const w = encoder.encode(word);
    if (this.e - this.p < w.length || w.some((c, k) => this.b[this.p + k] !== c)) return false;
    this.p += w.length;
    return true;
  }
  text(a, b) { return decoder.decode(this.b.subarray(a, b)); }
  /** A logic operator from another language where an operator goes: say what LumiLang writes. */
  logic() {
    const c = this.p < this.e ? this.b[this.p] : 0, two = this.p + 1 < this.e && this.b[this.p + 1] === 0x3f && c === 0x3f;
    if (two) this.fail("value-logic", "`??` is not an operator", "Write a || b: it is b when a is 0 or absent", this.p, this.p + 2);
    if (c === 0x26 || c === 0x7c) this.fail("value-logic", `\`${String.fromCharCode(c)}\` is not an operator`, "Write && for and, || for or", this.p, this.p + 1);
    let at = this.p;
    while (at < this.e && this.b[at] === 0x20) at++;
    const word = /^(and|or|not)\b/i.exec(this.text(at, Math.min(this.e, at + 4)));
    if (word) this.fail("value-logic", `\`${word[1]}\` is not an operator`, "Write && for and, || for or, ! for not", at, at + word[1].length);
  }

  /** The literal `bits`: its opcode and the bytes it keeps; the float's zero low bytes are not kept. */
  literal(bits) {
    const kept = bits ? 4 - ((31 - Math.clz32(bits & -bits)) >> 3) : 0;
    this.emit(OP.NUM0 + kept, 1);
    for (let byte = 0; byte < kept; byte++) this.emit((bits >>> (24 - 8 * byte)) & 0xff);
  }

  /** `#rrggbb`: the number 0xRRGGBB, which a float holds exactly. */
  color() {
    const start = this.p;
    for (this.p++; this.p < this.e && (alpha(this.b[this.p]) || digit(this.b[this.p]));) this.p++;
    const raw = this.text(start, this.p);
    if (!/^#[0-9a-f]{6}$/i.test(raw)) this.fail("value-color", `\`${raw}\` is not a colour`, "Write six hex digits after the `#`, as in #6fb4e8, or a token in quotes, as in 'accent'", start, this.p);
    this.colors = true;
    this.literal(floatBits(parseInt(raw.slice(1), 16)));
    return { t: "color", value: raw, at: start, end: this.p };
  }

  number() {
    const a = this.p;
    while (this.p < this.e && digit(this.b[this.p])) this.p++;
    if (this.p < this.e && this.b[this.p] === 0x2e) {
      if (++this.p >= this.e || !digit(this.b[this.p])) this.fail("value-number", "a `.` has no digit after it", "Write a digit after the point, as in 0.5", a, this.p);
      while (this.p < this.e && digit(this.b[this.p])) this.p++;
    }
    const raw = this.text(a, this.p);
    this.literal(floatBits(numberOfDigits(raw)));
    let unit = "";
    for (const word of this.line ? ["mm", "%", "px", "deg", "vw", "vh"] : ["mm", "%", "px", "deg"]) if (this.suffix(word)) { unit = word; break; }
    if (unit && this.line && LINE_UNITS[unit]) {   // N x the name the line resolves: one key of the program, read and multiplied
      this.key(LINE_UNITS[unit], a, this.p, true);
      this.emit(OP.VAR, 1);
      this.emit(this.names.indexOf(LINE_UNITS[unit]));
      this.emit(OP.MUL, -1);
    } else if (unit === "mm") this.emit(OP.MM);
    else if (unit === "%") this.emit(OP.PCT);
    else if (!unit && this.p < this.e && alpha(this.b[this.p])) {
      let j = this.p;
      while (j < this.e && (alpha(this.b[j]) || digit(this.b[j]))) j++;
      const word = this.text(this.p, j);
      if (word === "vw" || word === "vh") this.fail("value-unit", `\`${word}\` is a unit only in the points of a line or polygon`, "Use mm, %, px or deg here, or write it in `points`", this.p, j);
      this.fail("value-unit", `\`${word}\` is not a unit`, "Use mm, %, px or deg after a number, or no unit", this.p, j);
    }
    if (unit) this.units.add(unit);
    return { t: "num", value: raw, unit, at: a, end: this.p };
  }

  call(a, len) {
    const name = this.text(a, a + len), open = this.p;
    if (name === "has") return this.has(a, len);
    const k = FUNCTIONS.indexOf(name);
    if (k < 0) this.fail("value-function", `\`${name}\` is not a function`, "Correct the name to one of the value functions", a, a + len, { name });
    const op = FUNCTION_OPS[k], args = [];
    let ar = VALUE_FUNCTIONS[name];
    this.p++;
    for (let i = 0; i < ar; i++) {
      if (i && this.peek() !== 0x2c) {
        this.logic();
        const spaced = ![0, 0x29, 0x7d].includes(this.peek());   /* a second value with no comma before it, not a missing `)` */
        this.fail("value-arity", `\`${name}\` takes ${ar} ${ar === 1 ? "argument" : "arguments"}, not ${i}`, spaced ? `Separate the arguments with a comma: ${name}(${Array.from({ length: ar }, (_, n) => String.fromCharCode(97 + n)).join(", ")})` : `Give \`${name}\` ${ar}`, a, this.p, { name });
      }
      if (i) this.p++;
      const from = this.p;
      args.push(this.ternary());
      if (op === OP.RAMP && i % 2 === 1) this.rampStop(args, from);
      if (op === OP.RAMP && args.length === ar && this.peek() === 0x2c) ar += 2;   // one more stop: where it is, its colour
    }
    if (this.peek() !== 0x29) {
      this.logic();
      const many = this.peek() === 0x2c;
      this.fail(many ? "value-arity" : "value-paren", many ? `\`${name}\` takes ${ar} ${ar === 1 ? "argument" : "arguments"}, not more` : `the \`(\` after \`${name}\` is never closed`,
        many ? `Give \`${name}\` ${ar}` : "Add the missing `)`", many ? a : open, many ? this.p + 1 : open + 1, { name });
    }
    this.p++;
    this.emit(op, 1 - ar);
    if (op === OP.RAMP) this.emit(ar >> 1);
    if (op === OP.MIX || op === OP.RAMP) this.colors = true;
    return { t: "call", name, args, at: a, end: this.p };
  }

  /** A ramp's stop written as a number lies at or past the stop before it when that one is written as a number too, as the engine's ramp_stop_rises() asks. */
  rampStop(args, from) {
    const plain = (n) => n.t === "num" && !n.unit, at = args.length - 1, here = args[at], before = at > 2 ? args[at - 2] : null;
    if (plain(here) && before && plain(before) && Math.fround(Number(here.value)) < Math.fround(Number(before.value)))
      this.fail("value-ramp", `the stop at ${here.value} comes after one at ${before.value}`, "Write a ramp's stops in rising order", from, this.p);
  }

  /** `has(key)`: whether the key is there. As the engine reads it, a primary whose last op reads a key: a key, or a key in brackets. (The engine checks it by the program's second-last byte, so `has(total)` after a sixth key's id, 5, slips through there; here it is refused.) */
  has(a, len) {
    const open = this.p;
    this.p++;
    const at = this.peek() && this.p;
    let inner = this.primary();
    while (inner.t === "group") inner = inner.x;
    if (inner.t !== "var") this.fail("value-has", "`has` takes a key", "Write the key, as in has(level)", at, Math.max(at + 1, this.p));
    if (this.peek() !== 0x29) this.fail("value-paren", "the `(` after `has` is never closed", "Add the missing `)`", open, open + 1);
    this.p++;
    this.emit(OP.HAS);
    return { t: "has", name: inner.name, at: a, end: this.p, nameAt: inner.at, nameEnd: inner.end };
  }

  keyName() {
    const a = this.p;
    for (this.p++; this.p < this.e && (alpha(this.b[this.p]) || digit(this.b[this.p]) || this.b[this.p] === 0x2e); this.p++);
    return this.text(a, this.p);
  }

  /** A key read: its place in the program's own table, once a program. */
  key(name, at, end, unit = false) {
    if (encoder.encode(name).length > VALUE_LIMITS.nameLength) this.fail("value-name-length", `the key \`${name}\` is longer than ${VALUE_LIMITS.nameLength} characters`, `Shorten it to ${VALUE_LIMITS.nameLength}; a key a control writes takes 15`, at, end, { name });
    if (!unit) this.unitOnly.delete(name);
    if (!this.names.includes(name)) {
      if (unit) this.unitOnly.add(name);
      this.names.push(name);
      this.nt++;
      if (this.names.length > VALUE_LIMITS.names && !this.firstExcess) this.firstExcess = { at, end, name };
    }
  }

  primary() {
    const c = this.peek();
    const a = this.p;
    if (c === 0x28) {
      this.p++;
      const inner = this.ternary();
      if (this.peek() !== 0x29) { this.logic(); this.fail("value-paren", "this `(` is never closed", "Add the missing `)`", a, a + 1); }
      this.p++;
      return { t: "group", x: inner, at: a, end: this.p };
    }
    if (c === 0x27) {
      this.p++;
      const t = this.tmpl(0x27, a);
      if (this.p >= this.e) this.fail("value-quote", "this quote is never closed", "Close it with another `'`, or write `\\'` for a quote in the text", a, a + 1);
      this.p++;
      t.quoted = true; t.at = a; t.end = this.p;
      return t;
    }
    if (digit(c)) return this.number();
    if (c === 0x23) return this.color();
    if (!alpha(c) && c !== 0x2f && c !== 0x2e) {
      this.logic();
      if (!c && this.p >= this.e) this.fail("value-unclosed", "this `{` is never closed", "Add the closing `}`; text after it, as the % in `{level} %`, is shown as written", this.open ?? this.p, (this.open ?? this.p) + 1);
      if (c === 0x7d) this.fail("value-end", "the expression ends too early", "Finish it after the last operator", this.p, this.p);
      this.fail("value-char", `\`${this.text(this.p, this.p + 1 + (this.b[this.p] >= 0xc0 ? 1 : 0))}\` cannot stand here`, "Remove it, or put a value before it", a, a + 1);
    }
    const name = this.keyName(), len = this.p - a, end = this.p;
    if (this.peek() === 0x28) return this.call(a, len);
    if (name === "i") { this.emit(OP.I, 1); return { t: "i", at: a, end }; }
    if (name === "total") { this.emit(OP.TOTAL, 1); return { t: "total", at: a, end }; }
    if (name === "g.uptime") { this.flags |= 0x80; this.emit(OP.TICK, 1); return { t: "tick", at: a, end }; }
    this.key(name, a, end);
    this.readNames.add(name);
    this.emit(OP.VAR, 1);
    this.emit(this.names.indexOf(name));
    return { t: "var", name, at: a, end };
  }

  unary() {
    const ops = [];
    for (let c; (c = this.peek()) === 0x2d || c === 0x2b || c === 0x21; this.p++) {
      if (c === 0x21 && this.p + 1 < this.e && this.b[this.p + 1] === 0x3d) break;   // `!=` is no prefix
      if (c === 0x2b) continue;
      if (c === 0x2d && ops.length && ops.at(-1)[0] === OP.NEG) { ops.pop(); continue; }   // two minuses cancel
      if (ops.length >= VALUE_LIMITS.prefixes) this.fail("value-prefix", `more than ${VALUE_LIMITS.prefixes} signs and \`!\` stand before one value`, "Remove the extra signs", this.p, this.p + 1);
      ops.push([c === 0x2d ? OP.NEG : OP.NOT, this.p]);
    }
    let x = this.primary();
    while (ops.length) {
      const [op, at] = ops.pop();
      this.emit(op);
      x = { t: "un", op: op === OP.NEG ? "-" : "!", x, at, end: x.end };
    }
    return x;
  }

  binary() {
    const wait = [];
    let x = this.unary();
    const pending = [];   // operands of the operators waiting
    for (;;) {
      this.peek();
      let op = 0, text = "";
      for (const [t, o] of INFIX) {
        if (this.p < this.e && this.b[this.p] === ch(t) && (t.length === 1 || (this.p + 1 < this.e && this.b[this.p + 1] === ch(t[1])))) { op = o; text = t; this.p += t.length; break; }
      }
      while (wait.length && (!op || PRECEDENCE[wait.at(-1) - OP.OR] >= PRECEDENCE[op - OP.OR])) {
        const w = wait.pop(), b = x, a = pending.pop();
        this.emit(w, -1);
        x = { t: "bin", op: OP_TEXT[w], a, b, at: a.at, end: b.end };
      }
      if (!op) return x;
      wait.push(op);
      pending.push(x);
      x = this.unary();
    }
  }

  ternary() {
    const start = this.p;
    if (++this.depth > this.mdepth) this.mdepth = this.depth;
    let x = this.binary(), pend = 0;
    const chain = [];
    while (this.peek() === 0x3f) {
      const q = this.p;
      this.logic();
      this.p++;
      const yes = this.ternary();
      if (this.peek() !== 0x3a) { this.logic(); this.fail("value-ternary", "this `?` has no `:`", "Add `: <value>` for the other case", q, q + 1); }
      this.p++;
      const no = this.binary();
      chain.push({ yes, no });
      pend++;
    }
    /* `a ? b : c ? d : e` leaves a, b, c, d, e on the stack and picks from the right: the second pick's condition is the first's else operand. */
    let result = null;
    for (let k = chain.length - 1; k >= 0; k--) result = { t: "tern", cond: k > 0 ? chain[k - 1].no : x, yes: chain[k].yes, no: result ?? chain[k].no, at: start, end: this.p };
    if (result) x = result;
    while (pend--) this.emit(OP.TERN, -2);
    this.depth--;
    return x;
  }

  /** Runs and braces up to `term` (0: the end of the value, `'`: a quoted template). */
  tmpl(term, quoteAt) {
    if (++this.tdepth > this.mtdepth) this.mtdepth = this.tdepth;
    if (this.tdepth > VALUE_LIMITS.nest + 1 && !this.overNest) this.overNest = { at: quoteAt ?? this.p - 1 };
    const at = this.o.length, parts = [];
    this.emit(OP.BEG);
    while (this.p < this.e && this.b[this.p] !== term) {
      let a = this.p;
      if (this.b[a] === 0x7b) {
        const open = this.p;
        this.open = open;   // an expression that runs off the end points back at its brace
        this.p++;
        if (this.peek() === 0x7d) this.fail("value-empty", "these braces hold nothing", "Put a key or expression between them, or write `\\{` for a brace", open, this.p + 1);
        const x = this.ternary();
        if (this.peek() !== 0x7d) {
          this.logic();
          if (this.p >= this.e) this.fail("value-unclosed", "this `{` is never closed", "Add the closing `}`, or write `\\{` for a brace in the text", open, open + 1);
          this.fail("value-trailing", "there is more after a complete expression", "Close the brace with `}`, or join the parts with an operator", this.p, this.p + 1);
        }
        this.emit(OP.OUT, -1);
        this.p++;
        parts.push({ expr: x, at: open, end: this.p });
        continue;
      }
      if (this.b[a] === 0x5c && a + 1 < this.e) a = ++this.p;
      do this.p++; while (this.p < this.e && this.b[this.p] !== 0x7b && this.b[this.p] !== 0x5c && this.b[this.p] !== term);
      this.emitRun(a, this.p - a);
      parts.push({ lit: this.text(a, this.p), at: a, end: this.p });
    }
    this.tdepth--;
    const collapsed = parts.length === 1 && Boolean(parts[0].expr);
    if (!this.tdepth) this.topCollapsed = collapsed;
    if (collapsed) {   // exactly one brace: its own value, typed
      this.o.splice(at, 1);
      this.o.pop();
      this.sp++;
      return parts[0].expr;
    }
    this.nt++;
    this.emit(OP.END, 1);
    return { t: "tpl", parts };
  }
}

/** The program for `source`, or why not. `line`: the value is a point of a line or polygon, where `N%`, `Nmm`, `Nvw` and `Nvh` read N times the name the line resolves (the engine's compile_unit()), `vw` and `vh` units there alone; their names count as keys of the program and are in `keys`, not in `names`. `{kind: "plain"}`: no brace, no program. `{kind: "ok", ...}`: `size` bytes, `names` (the distinct keys, in order),
 * `tick` (reads `g.uptime`), `ast`, `program` (the bytes), `texts`, `stack`, `depth`, `nest`, `units` (the unit literals read). `{kind: "refused", error}`: `error` is a `ValueError` with character offsets. */
const PLAIN = { kind: "plain" };
const MEMO = new Map();   // a string read twice is compiled once; a result is never changed after it is made
export function compileValue(source, line = false) {
  if (!source.includes("{")) return PLAIN;
  const memo = line ? `\0${source}` : source;
  let hit = MEMO.get(memo);
  if (!hit) {
    hit = compileOnce(source, line);
    if (MEMO.size >= 4096) MEMO.clear();
    MEMO.set(memo, hit);
  }
  return hit;
}

function compileOnce(source, line) {
  const c = new Compiler(source, line);
  /* byte offset -> character offset: the same number for ASCII, a table where a character takes more bytes */
  const ascii = !/[^\x00-\x7f]/.test(source);
  const toChar = [];
  if (!ascii) { let k = 0; for (const ch of source) { const cp = ch.codePointAt(0), n = cp < 0x80 ? 1 : cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4; for (let j = 0; j < n; j++) toChar.push(k); k += ch.length; } toChar.push(source.length); }
  const at = (b) => (ascii ? b : toChar[Math.min(b, toChar.length - 1)]);
  const refuse = (e) => { e.at = at(e.at); e.end = at(e.end); return { kind: "refused", error: e }; };
  const limit = (code, what, fix, number, at, end) => refuse(new ValueError(code, what, fix, at, end, { number }));
  if (c.e > VALUE_LIMITS.source) return limit("value-length", `this value is ${c.e} bytes long, past the panel's ${VALUE_LIMITS.source}`, "Shorten it, or split it over two labels", c.e, 0, c.e);
  let ast;
  try {
    ast = c.tmpl(0, 0);
  } catch (e) {
    if (e instanceof ValueError) return refuse(e);
    throw e;
  }
  const bytes = c.o.length + 2 * c.names.length;
  if (c.overNest) return limit("value-nest", `quoted text nests more than ${VALUE_LIMITS.nest} levels deep`, "Flatten the quotes: put the picks side by side", c.mtdepth - 1, c.overNest.at, c.overNest.at + 1);
  if (c.mdepth > VALUE_LIMITS.depth) return limit("value-depth", `this value nests more than ${VALUE_LIMITS.depth} levels deep`, "Flatten its brackets or its `? :` choices", c.mdepth, 0, c.e);
  if (c.firstExcess) return limit("value-names", `this value reads ${c.names.length} keys, past the panel's ${VALUE_LIMITS.names}`, "Split it, or compute part of it on the server", c.names.length, c.firstExcess.at, c.firstExcess.end);
  if (c.nt > VALUE_LIMITS.texts) return limit("value-texts", `this value names ${c.nt} texts (its keys and templates), past the panel's ${VALUE_LIMITS.texts}`, "Split it into two values", c.nt, 0, c.e);
  if (c.msp > VALUE_LIMITS.stack) return limit("value-stack", `this value needs a stack of ${c.msp}, past the panel's ${VALUE_LIMITS.stack}`, "Split it, or flatten its nesting", c.msp, 0, c.e);
  if (bytes > VALUE_LIMITS.program) return limit("value-program", `this value compiles to ${bytes} bytes, past the panel's ${VALUE_LIMITS.program}`, "Shorten it, or compute part of it on the server", bytes, 0, c.e);
  const program = Uint8Array.from([...c.o, ...c.names.flatMap((_, k) => [k & 255, k >> 8])]);
  program[0] = c.flags | c.names.length;
  const units = c.units;
  if (!ascii) (function chars(n) {
    if (!n || typeof n !== "object") return;
    for (const k of ["at", "end", "nameAt", "nameEnd"]) if (typeof n[k] === "number") n[k] = toChar[n[k]];
    for (const v of Object.values(n)) Array.isArray(v) ? v.forEach(chars) : chars(v);
  })(ast);
  return { kind: "ok", source, size: bytes, names: c.names.filter((name) => !c.unitOnly.has(name)), keys: c.names, unitKeys: [...c.unitOnly], line, reads: [...c.readNames], tick: Boolean(c.flags & 0x80), ast, program, texts: c.nt, stack: c.msp, depth: c.mdepth, nest: c.mtdepth, units: [...units], collapsed: c.topCollapsed };
}

/* ------------------------------------------------------------------ g.uptime */

/* g.uptime is milliseconds modulo VALUE_LIMITS.uptimeWrap (4 h 12 min, 15,120,000 ms: a multiple of 30000, 1440 and 7000, exact in a float32): an expression of it that repeats with a period that does not divide it jumps where the clock wraps.
 * Literals are read as the rationals they are written as, so the test is integer arithmetic. */
const gcd = (a, b) => { a = a < 0n ? -a : a; b = b < 0n ? -b : b; while (b) [a, b] = [b, a % b]; return a || 1n; };
const rational = (n, d) => { const g = gcd(n, d); return d < 0n ? [-n / g, -d / g] : [n / g, d / g]; };
const ratMul = ([a, b], [c, d]) => rational(a * c, b * d);
const ratDiv = ([a, b], [c, d]) => rational(a * d, b * c);
/** A plain number literal (in brackets, with a sign) as `[numerator, denominator]`, else null. */
function literalOf(n) {
  if (n.t === "group") return literalOf(n.x);
  if (n.t === "un" && n.op === "-") { const r = literalOf(n.x); return r && [-r[0], r[1]]; }
  if (n.t !== "num" || n.unit) return null;
  const [whole, fraction = ""] = n.value.split(".");
  return rational(BigInt(whole + fraction), 10n ** BigInt(fraction.length));
}
/** The `k` of `g.uptime * k` a linear node is (an offset, a floor, a division by a literal keep it linear), as a rational; null when it is no such line. */
function slopeOf(n) {
  if (n.t === "tick") return [1n, 1n];
  if (n.t === "group") return slopeOf(n.x);
  if (n.t === "un") return n.op === "-" ? (slopeOf(n.x) && ratMul(slopeOf(n.x), [-1n, 1n])) : null;
  if (n.t === "call") return ["floor", "ceil", "round"].includes(n.name) ? slopeOf(n.args[0]) : null;
  if (n.t !== "bin") return null;
  const a = literalOf(n.a), b = literalOf(n.b);
  if (n.op === "*") { const s = a && !b ? slopeOf(n.b) : b && !a ? slopeOf(n.a) : null; return s && ratMul(s, a ?? b); }
  if (n.op === "/") { const s = b && b[0] !== 0n ? slopeOf(n.a) : null; return s && ratDiv(s, b); }
  if (n.op === "+") return b && !a ? slopeOf(n.a) : a && !b ? slopeOf(n.b) : null;
  if (n.op === "-") { const s = b && !a ? slopeOf(n.a) : a && !b ? slopeOf(n.b) : null; return s && (b ? s : ratMul(s, [-1n, 1n])); }
  return null;
}
const ratText = ([n, d]) => (d === 1n ? String(n) : (Number(n) / Number(d)).toFixed(4).replace(/\.?0+$/, ""));
/** The places an expression of `ast` repeats with a period (ms) that does not divide the wrap, `{at, end, period}` each: `g.uptime % C` and `wrap(g.uptime, C)` (C), `floor(g.uptime / A) % B` (A * B), a linear angle
 * (`g.uptime * k` in a `rotate` or `angle`, or inside sin, cos or tan: 360 / k). `key` is the member the value stands in. */
export function uptimePeriods(ast, key) {
  const wrap = VALUE_LIMITS.uptimeWrap, out = [];
  const bad = ([n, d]) => (n === 0n ? false : (BigInt(wrap) * d) % (n < 0n ? -n : n) !== 0n);
  const note = (n, period) => { if (bad(period)) out.push({ at: n.at, end: n.end, period: ratText(period) }); };
  const angle = (n) => { const s = slopeOf(n); if (s && s[0] !== 0n) note(n, ratDiv([360n, 1n], [s[0] < 0n ? -s[0] : s[0], s[1]])); };
  const modulus = (n, x, c) => { const s = slopeOf(x), m = literalOf(c); if (s && s[0] !== 0n && m && m[0] > 0n) note(n, ratDiv(m, [s[0] < 0n ? -s[0] : s[0], s[1]])); };
  if ((key === "rotate" || key === "angle") && ast.t !== "tpl") angle(ast);
  (function walk(n) {
    if (!n || typeof n !== "object") return;
    if (Array.isArray(n)) { n.forEach(walk); return; }
    if (n.t === "bin" && n.op === "%") modulus(n, n.a, n.b);
    else if (n.t === "call" && n.name === "wrap") modulus(n, n.args[0], n.args[1]);
    else if (n.t === "call" && ["sin", "cos", "tan"].includes(n.name)) angle(n.args[0]);
    for (const v of Object.values(n)) if (v && typeof v === "object") walk(v);
  })(ast);
  return out;
}

/* ------------------------------------------------------------------ a class value */

/** The places a class value string takes its name from: the quoted literal texts, the quoted templates (`'k{n}'`: `parts`, a
 * text or null for a brace, which may print any text) and the key reads in the positions its result comes from (a pick's branches,
 * either side of `||` and `&&`, brackets). `{literals: [{at, end, text}], templates: [{at, end, parts}], names: [var node]}`; `ast` is a compiled value's. */
export function classResults(ast) {
  const literals = [], templates = [], names = [];
  (function walk(n) {
    if (!n || typeof n !== "object") return;
    if (n.t === "group") walk(n.x);
    else if (n.t === "tern") { walk(n.yes); walk(n.no); }
    else if (n.t === "bin" && (n.op === "||" || n.op === "&&")) { walk(n.a); walk(n.b); }
    else if (n.t === "var") names.push(n);
    else if (n.t === "tpl" && n.quoted && n.parts.length === 1 && n.parts[0].lit !== undefined && n.parts[0].lit !== "" && !n.parts[0].lit.includes("\\")) literals.push({ at: n.parts[0].at, end: n.parts[0].end, text: n.parts[0].lit });
    else if (n.t === "tpl" && (n.quoted || n === ast) && n.parts.some((part) => part.expr)) templates.push({ at: n.at, end: n.end, parts: n.parts.map((part) => (part.expr ? picks(part.expr) : part.lit)) });
  })(ast);
  return { literals, templates, names };
}

/** The texts a brace of a class template prints when it is a pick of quoted texts (`{on ? 'b' : 'off'}`), else null: it may print any text. */
function picks(n) {
  if (n.t === "group") return picks(n.x);
  if (n.t === "tern") { const yes = picks(n.yes), no = picks(n.no); return yes && no ? [...yes, ...no] : null; }
  if (n.t === "tpl" && n.quoted && n.parts.length === 1 && n.parts[0].lit !== undefined && !n.parts[0].lit.includes("\\")) return [n.parts[0].lit];
  if (n.t === "tpl" && n.quoted && n.parts.length === 0) return [""];
  return null;
}

const escaped = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** The class names a template's `parts` (classResults) can print, as one pattern: its texts in order, a pick one of its texts, any other brace any text. */
export const templatePattern = (parts) =>
  new RegExp(`^${parts.map((part) => (part === null ? ".*" : Array.isArray(part) ? `(?:${part.map(escaped).join("|")})` : escaped(part))).join("")}$`, "s");

/* ------------------------------------------------------------------ budget */

const nameLetter = (ch) => ch === "_" || ch === "." || ch === "/" || ch === " " || (ch >= "0" && ch <= "9") || (ch >= "a" && ch <= "z") || (ch >= "A" && ch <= "Z");
/** One brace past its `{` (at `i`): `[bytes, the index past its `}`]`; a key a line's worth (64), any other expression a number's (20). */
function braceBytes(s, i) {
  let name = i < s.length && !(s[i] >= "0" && s[i] <= "9"), p = i, quote = false;
  for (; p < s.length && (quote || s[p] !== "}"); p++) {
    if (quote && s[p] === "\\" && p + 1 < s.length) p++;
    else if (s[p] === "'") quote = !quote;
    name = name && !quote && nameLetter(s[p]);
  }
  return [name && p > i ? 64 : 20, p + (p < s.length ? 1 : 0)];
}
/** The size the checks lower the text `s` to, as the panel holds it (JSON-escaped): its bytes, 64 for a key and 20 for any other expression in braces, at most 129; one brace alone is 64. */
export function valueTextBytes(s) {
  let bytes = 1, braces = 0, p = 0;
  while (p < s.length) {
    if (s[p] === "{") { braces++; const [b, next] = braceBytes(s, p + 1); bytes += b; p = next; }
    else { p += s[p] === "\\" && p + 1 < s.length ? 2 : 1; bytes++; }
  }
  if (braces === 1 && s[0] === "{" && s[s.length - 1] === "}") return 64;
  return Math.min(bytes, 129);
}
/** `valueTextBytes` of a document's text as it is sent: JSON-escaped, any non-ASCII as \uXXXX. */
export const textBytesOf = (s) => valueTextBytes(JSON.stringify(s).slice(1, -1).replace(/[^\x00-\x7f]/g, "\\uXXXX"));


/* ------------------------------------------------------------------ evaluation */

const NIL = null;
const isText = (v) => typeof v === "string";
const num = (v) => (typeof v === "number" ? v : 0);
const truthy = (v) => (isText(v) ? v.length > 0 : v !== NIL && v !== 0);
const bin = (s) => Array.from(encoder.encode(s), (c) => String.fromCharCode(c)).join("");   // a text as bytes, one character each
const unbin = (s) => decoder.decode(Uint8Array.from(s, (c) => c.charCodeAt(0)));
const BINARY_BY_OP = {
  [OP.LT]: BINARY["<"], [OP.GT]: BINARY[">"], [OP.LE]: BINARY["<="], [OP.GE]: BINARY[">="], [OP.ADD]: BINARY["+"], [OP.SUB]: BINARY["-"],
  [OP.MUL]: BINARY["*"], [OP.DIV]: BINARY["/"], [OP.MOD]: BINARY["%"], [OP.MIN]: BINARY.min, [OP.MAX]: BINARY.max, [OP.POW]: BINARY.pow,
  [OP.ATAN2]: BINARY.atan2, [OP.HYPOT]: BINARY.hypot, [OP.WRAP]: BINARY.wrap,
};
const UNARY_BY_OP = {
  [OP.NEG]: (a) => -a, [OP.COS]: UNARY.cos, [OP.SIN]: UNARY.sin, [OP.TAN]: UNARY.tan, [OP.ASIN]: UNARY.asin, [OP.ACOS]: UNARY.acos,
  [OP.FLOOR]: UNARY.floor, [OP.CEIL]: UNARY.ceil, [OP.ROUND]: UNARY.round, [OP.ABS]: UNARY.abs, [OP.SQRT]: UNARY.sqrt, [OP.SIGN]: UNARY.sign,
  [OP.LOG10]: UNARY.log10, [OP.RAND]: UNARY.rand,
};

/** A result as a colour 0xRRGGBB: a number, or the `#rrggbb` or token (`token(name)`) a text names; black for an absent key. */
const colorOf = (v, token) => (isText(v) ? (/^#[0-9a-f]{6}$/i.test(v) ? parseInt(v.slice(1), 16) : token?.(unbin(v)) ?? 0) : Math.trunc(clamp(num(v), 0, 0xffffff)));
/** The colour `share` of the way between two, as lv_color_mix() mixes a channel. */
function mixColors(from, to, share, token) {
  const near = colorOf(from, token), far = colorOf(to, token), weight = Math.trunc(Math.fround(Math.fround(clamp(share, 0, 1) * 255) + 0.5));
  const channel = (shift) => Math.floor((((far >> shift) & 255) * weight + ((near >> shift) & 255) * (255 - weight)) / 255) << shift;
  return channel(16) | channel(8) | channel(0);
}
/** The colour at `at` on pairs of where a stop is and its colour: the first's before it, the last's past it. */
function rampColor(at, given, token) {
  for (let stop = 0; stop < given.length; stop += 2) {
    const here = num(given[stop]);
    if (at > here) continue;
    if (!stop) return mixColors(given[1], given[1], 1, token);
    const before = num(given[stop - 2]);
    return mixColors(given[stop - 1], given[stop + 1], Math.fround(Math.fround(at - before) / Math.fround(here - before)), token);
  }
  return mixColors(given.at(-1), given.at(-1), 1, token);
}

/** Runs a compiled value. `ctx`: `i`, `total`, `tick` (ms), `lookup(key)` giving a number, a string or undefined for an absent key, `token(name)` a named colour as 0xRRGGBB, `pxPerMm` (4 as the engine's host tests have it).
 * `{text, nil, num, s, missing, cut, dec, pad}`: a text result in `s`, or a number as a float32 in `num`; `show()` is what a label draws. */
export function evalValue(compiled, ctx = {}) {
  const prog = compiled.program, nn = prog[0] & 15, n = prog.length - 2 * nn;
  const st = [], snap = [], fs = [], fw = [];
  let len = 0, nt = 0, missing = false, cut = false, dec = -1, pad = 0;
  const buf = [];
  const text = (s) => (nt >= VALUE_LIMITS.texts ? NIL : (nt++, s));
  /* the line is VALUE_LIMITS.room bytes; a text past it is cut on a whole character */
  const put = (s) => {
    let k = Math.min(s.length, VALUE_LIMITS.room - len);
    if (k < s.length) { cut = true; while (k && (s.charCodeAt(k) & 0xc0) === 0x80) k--; }
    for (let j = 0; j < k; j++) buf[len++] = s[j];
  };
  const app = (v) => {
    if (isText(v)) put(v);
    else if (v !== NIL) put(formatNumber(v, dec, pad));
    dec = -1; pad = 0;
  };
  for (const name of compiled.keys ?? compiled.names) {
    const v = compiled.unitKeys?.includes(name) ? (ctx.units?.[name] ?? 1) : ctx.lookup ? ctx.lookup(name) : undefined;   // a unit's name reads 1 unless the caller says what a vw is
    if (v === undefined || v === null) snap.push(NIL);
    else if (typeof v === "string") snap.push(text(bin(v)));
    else snap.push(hold(Math.fround(v)));
  }
  const dpi = Math.round(25.4 * (ctx.pxPerMm ?? 4));
  for (let pc = 1; pc < n;) {
    const op = prog[pc++];
    if (op <= OP.NUM0 + 4) {
      let bits = 0;
      for (let k = 0; k < op; k++) bits |= prog[pc++] << (24 - 8 * k);
      st.push(floatOf(bits >>> 0));
    } else if (op === OP.VAR) {
      const v = snap[prog[pc++]];
      st.push(v);
      if (v === NIL && prog[pc] !== OP.HAS) missing = true;   // absent, and not asked whether it is
    } else if (op === OP.HAS) st.push(st.pop() !== NIL ? 1 : 0);
    else if (op === OP.LIT) {
      const l = prog[pc];
      len = fw[fw.length - 1];
      put(String.fromCharCode(...prog.subarray(pc + 1, pc + 1 + l)));
      fw[fw.length - 1] = len;
      pc += 1 + l;
    } else if (op === OP.OUT) { len = fw.at(-1); app(st.pop()); fw[fw.length - 1] = len; }
    else if (op === OP.BEG) { fs.push(len); fw.push(len); }
    else if (op === OP.END) { const a = fs.pop(), b = fw.pop(); st.push(text(buf.slice(a, b).join(""))); }
    else if (op >= OP.I && op <= OP.TICK) st.push(op === OP.I ? Math.fround(ctx.i ?? 0) : op === OP.TOTAL ? Math.fround(ctx.total ?? 0) : (((ctx.tick ?? 0) >>> 0) % VALUE_LIMITS.uptimeWrap));
    else if (op === OP.NOT) st.push(truthy(st.pop()) ? 0 : 1);
    else if (op >= OP.NEG && op <= OP.RAND) st.push(UNARY_BY_OP[op](num(st.pop())));
    else if (op === OP.MM) st.push(millimetres(num(st.pop()), dpi));
    else if (op === OP.PCT) st.push(Math.fround(num(st.pop()) / 100));
    else if (op === OP.TERN) { const no = st.pop(), yes = st.pop(), c = st.pop(); st.push(truthy(c) ? yes : no); }
    else if (op === OP.CLAMP) { const hi = num(st.pop()), lo = num(st.pop()); st.push(clamp(num(st.pop()), lo, hi)); }
    else if (op === OP.MAP) st.push(map(...st.splice(st.length - 5).map(num)));
    else if (op === OP.MIX) { const share = num(st.pop()), to = st.pop(), from = st.pop(); st.push(mixColors(from, to, share, ctx.token)); }
    else if (op === OP.RAMP) { const stops = prog[pc++], given = st.splice(st.length - 2 * stops); st.push(rampColor(num(st.pop()), given, ctx.token)); }
    else {
      const b = st.pop(), a = st.pop();
      let r;
      switch (op) {
        case OP.OR: r = truthy(a) ? a : b; break;
        case OP.AND: r = truthy(a) ? b : a; break;
        case OP.EQ: case OP.NE: { const same = isText(a) && isText(b) ? a === b : isText(a) || isText(b) ? false : num(a) === num(b); r = same === (op === OP.EQ) ? 1 : 0; break; }
        case OP.FIXED: { const k = num(b); dec = k >= 6 ? 6 : k > -1 ? Math.trunc(k) : -1; r = a; break; }
        case OP.PAD: { const k = num(b); pad = k >= VALUE_LIMITS.padMax ? VALUE_LIMITS.padMax : k > 0 ? Math.trunc(k) : 0; r = a; break; }
        default: r = BINARY_BY_OP[op](num(a), num(b));
      }
      st.push(r);
    }
  }
  const v = st[0];
  const result = { text: isText(v), nil: v === NIL, num: num(v), s: isText(v) ? unbin(v) : "", missing, cut, dec, pad };
  result.show = () => (result.text ? result.s : formatNumber(result.num, dec, pad));
  return result;
}

/** A value read as a number slot reads it: a text is 1 when it is not empty. */
export const asNumber = (r) => (r.text ? (r.s.length ? 1 : 0) : r.num);
