/* Does an `{"expr": "..."}` string compile? A counting-only mirror of
 * lumilang_expr.inc's compiler: same grammar, precedence, nesting depth and
 * unit-suffix adjacency; it evaluates nothing. A departure from the C is a
 * bug here. The caps are lumilang_expr.h's, restated; test_lumiexpr.mjs holds both
 * to the C. Also the one table of which names an expression may read where
 * (EXPR_CONTEXTS), shared by lumilangcheck.js and tools/lumilang-lsp.
 * @req WEB-8 @req WEB-12 @req UI-133 */
export const EXPR_MAX_NODES = 64;
export const EXPR_MAX_NAMES = 8;
/** A key a value or an expression READS: VP_NAME_LEN (64, NUL included) in lumilang_value.inc. A key the panel WRITES (set, drag, a global) is 15, LUMIEXPR_NAME_LEN. */
export const EXPR_NAME_LEN = 64;
/** lumilang_expr.h's LUMIEXPR_MAX_DEPTH: parentheses, call arguments and ternary middles nest, the top level counting
 * one; deeper would exhaust the LVGL task's stack on the device (DEV-21). */
export const EXPR_MAX_DEPTH = 8;

// lumilang_expr.inc's LUMIEXPR_FUNCS table, arity included.
export const EXPR_FUNCS = {
  cos: 1, sin: 1, min: 2, max: 2, clamp: 3,
  floor: 1, ceil: 1, round: 1, abs: 1, pow: 2, rand: 1,
  atan2: 2, hypot: 2, sqrt: 1, sign: 1, wrap: 2, map: 5, log10: 1,
  tan: 1, asin: 1, acos: 1,
};

/** `transition()` is no table function: its second and third arguments are not values. One an expression, as
 * lumiexpr_parse_transition() takes: the call eases its binding's one ease slot. motion.json's `ease_cap_ms` holds a duration. */
export const EXPR_TRANSITIONS = 1;
export const EXPR_TRANSITION_MS = 2000;
export const EXPR_CURVES = ["linear", "ease-in", "ease-out", "ease-in-out", "overshoot", "bounce", "step-end"];

/** Each function's parameters and what it returns, as lumilang_expr.inc evaluates it; test_lumiexpr.mjs holds the arity to EXPR_FUNCS. */
export const EXPR_FUNC_DOCS = {
  cos: { params: ["degrees"], doc: "the cosine of an angle in degrees" },
  sin: { params: ["degrees"], doc: "the sine of an angle in degrees" },
  min: { params: ["a", "b"], doc: "the smaller of two values" },
  max: { params: ["a", "b"], doc: "the larger of two values" },
  clamp: { params: ["x", "lo", "hi"], doc: "`x` held between `lo` and `hi`" },
  floor: { params: ["x"], doc: "`x` rounded down" },
  ceil: { params: ["x"], doc: "`x` rounded up" },
  round: { params: ["x"], doc: "`x` rounded half up, `floor(x + 0.5)`" },
  abs: { params: ["x"], doc: "`x` without its sign" },
  pow: { params: ["base", "exponent"], doc: "`base` raised to `exponent`; 0 when that is not a finite number (`pow(-8, 1/3)`, `pow(0, -1)`, an overflow), while `pow(-2, 2)` is 4" },
  rand: { params: ["seed"], doc: "a fraction in [0, 1) hashed from `seed`: the same seed gives the same value on every target" },
  atan2: { params: ["y", "x"], doc: "the angle of the point (`x`, `y`) in degrees, (-180, 180], the inverse of `cos`/`sin`; `atan2(0, 0)` is 0" },
  hypot: { params: ["x", "y"], doc: "the distance of the point (`x`, `y`) from the origin" },
  sqrt: { params: ["x"], doc: "the square root of `x`; 0 when `x` is 0 or less" },
  sign: { params: ["x"], doc: "-1, 0 or 1, the sign of `x`" },
  wrap: { params: ["x", "n"], doc: "`x` modulo `n`, never negative: in [0, `n`); 0 when `n` is 0 or less" },
  map: { params: ["x", "a", "b", "c", "d"], doc: "`x` moved linearly from [`a`, `b`] to [`c`, `d`], not clamped (wrap it in `clamp`); `c` when `a` equals `b`" },
  log10: { params: ["x"], doc: "the base-10 logarithm of `x`; 0 when `x` is 0 or less" },
  tan: { params: ["degrees"], doc: "the tangent of an angle in degrees, `sin` over `cos`; 0 where `cos` is 0" },
  asin: { params: ["x"], doc: "the angle in degrees, [-90, 90], whose sine is `x`; 0 when `x` is outside [-1, 1]" },
  acos: { params: ["x"], doc: "the angle in degrees, [0, 180], whose cosine is `x`; 0 when `x` is outside [-1, 1]" },
  transition: { params: ["value", "duration", "curve"], doc: "`value`, gliding to each new result over a duration such as `200ms`; `curve` is optional, 'ease-out' unless named. Wrap the arithmetic: `transition(a * 2, 200ms)`. A panel that snaps snaps" },
};

/** Names the compiler binds itself, before any state lookup. */
export const EXPR_BUILTINS = ["i", "total", "g.uptime", "tick"];

/** Names bound by rule rather than read from the state, and what each is. */
export const EXPR_RULE_NAMES = {
  i: "the index, from 0, of this repeat instance or of this point in the expanded `points`",
  total: "the repeat's `count`, or the length of the expanded `points`",
  "g.uptime": "the panel's uptime in milliseconds, wrapping to 0 after about 49.7 days",
  tick: "the deprecated name for `g.uptime`",
  progress: "`(g.uptime % period) / period`, 0 to 1, from this points `repeat` block's `period`",
  vw: "1% of the box's width, in this coordinate's percent",
  vh: "1% of the box's height, in this coordinate's percent",
  mm: "one millimetre on this board, in this coordinate's percent",
  pct: "1: `N%` is N percent of this axis",
};

const POINTS_NAMES = ["i", "total", "g.uptime", "tick", "vw", "vh", "mm", "pct"];

/** Where an expression sits decides what it may read: `names` bound by rule
 * (`repeat` too, inside a repeat), whether a state key may be read, and
 * whether `vw`/`vh` unit suffixes are desugared (`points`), and `units: false`
 * where a `%` or `mm` suffix is refused (`at` is percent of its box as a bare
 * number); a row without it is not yet decided per key (#3821). A `set` value is
 * read once, at the tap, in the tapped repeat instance. */
export const EXPR_CONTEXTS = {
  bound: { names: [], repeat: ["i", "total"], state: true, points: false },
  at: { names: [], repeat: ["i", "total"], state: true, points: false, units: false },
  points: { names: POINTS_NAMES, repeat: [], state: true, points: true },
  point_repeat: { names: [...POINTS_NAMES, "progress"], repeat: [], state: true, points: true },
  set: { names: [], repeat: ["i", "total"], state: true, points: false },
};

// Own keys only: `toString` is not a function nor a rule name.
export const isExprFunc = (name) => Object.hasOwn(EXPR_FUNCS, name);
export const isRuleName = (name) => Object.hasOwn(EXPR_RULE_NAMES, name);

/** The rule names an expression in context `kind` may read; a `shapes` group re-reads `g.uptime` every frame (UI-59). */
export function ruleNames(kind, inRepeat, inShapes = false) {
  const ctx = EXPR_CONTEXTS[kind];
  return new Set([...ctx.names, ...(inRepeat ? ctx.repeat : []), ...(inShapes ? ["g.uptime", "tick"] : [])]);
}

/* Every expression fault is refused by the panel; MESSAGES.md's "why" is that. */
const REFUSED = "the document is refused";

/** `at`..`end`: the offending characters of the source, for an editor's range; `code` names the fault;
 * `what` is wrong, `fix` mends it (MESSAGES.md), `message` is what and why, `detail` what alone. */
export class ExprError extends Error {
  constructor(what, fix, at = 0, end = at + 1, code = "syntax", extra = {}) {
    super(`${what}: ${REFUSED}`);
    this.what = what;
    this.why = REFUSED;
    this.fix = fix;
    this.at = at;
    this.end = end;
    this.code = code;
    this.detail = what;
    this.ident = extra.name;
  }
}

function isDigit(c) { return c >= "0" && c <= "9"; }
function isAlpha(c) { return (c >= "a" && c <= "z") || (c >= "A" && c <= "Z") || c === "_"; }
function isAlnum(c) { return isDigit(c) || isAlpha(c); }
/** Where a name from `i` ends: letters, digits, `_`, and a `.` before a letter, which joins a component's scoped name (UI-58). */
function nameEnd(s, i) {
  while (i < s.length && (isAlnum(s[i]) || (s[i] === "." && isAlpha(s[i + 1] || "")))) i++;
  return i;
}

class ExprParser {
  constructor(src) {
    this.s = src;
    this.n = src.length;
    this.i = 0;
    this.count = 0;
    this.depth = 0;
    this.names = new Set();
    this.refs = [];
    this.transitions = 0;
    this.inTransition = false;
  }

  tokenEnd(at) {
    let j = at;
    while (j < this.n && isAlnum(this.s[j])) j++;
    if (j > at) return j;
    return j + (/^(&&|\|\||\?\?|\*\*|<<|>>|=>|!=|==)/.test(this.s.slice(at, at + 2)) ? 2 : 1);
  }
  fail(what, fix, code, at = this.i, end = this.tokenEnd(at), extra = {}) {
    throw new ExprError(what, fix, at, Math.min(end, Math.max(this.n, at)), code, extra);
  }

  /* A logic operator from another language where an operator goes: say what LumiLang writes. */
  noLogic() {
    const c = this.s[this.i], two = this.s.slice(this.i, this.i + 2);
    if (two === "??") {
      this.fail("'??' is not an operator", "Write a || b: it is b when a is 0 or absent, and an absent key reads 0", "logic", this.i, this.i + 2);
    } else if (c === "&" || c === "|") {
      this.fail(`'${c}' is not an operator`, "Write && for and, || for or", "logic", this.i, this.i + 1);
    } else if (c === "!" && this.s[this.i + 1] !== "=") {
      this.fail("'!' is not an operator", "Write x == 0 for not x", "logic", this.i, this.i + 1);
    }
  }

  skipWs() { while (this.i < this.n && " \t\r\n".includes(this.s[this.i])) this.i++; }
  peek() { this.skipWs(); return this.i < this.n ? this.s[this.i] : ""; }
  node() { this.count++; }

  number() {
    const start = this.i;
    while (this.i < this.n && isDigit(this.s[this.i])) this.i++;
    if (this.i < this.n && this.s[this.i] === ".") {
      this.i++;
      if (!(this.i < this.n && isDigit(this.s[this.i]))) this.fail("a '.' has no digit after it", "Write a digit after the point, as in 0.5", "number", start, this.i);
      while (this.i < this.n && isDigit(this.s[this.i])) this.i++;
    }
    // Adjacency, not peek(): no whitespace skip between the digits and a unit
    // suffix, so "50 % 3" is mod and "50%" is one percent literal.
    if (this.s.slice(this.i, this.i + 2) === "mm") this.i += 2;
    else if (this.i < this.n && this.s[this.i] === "%") this.i += 1;
    else if (this.i < this.n && isAlpha(this.s[this.i])) {
      this.fail(`'${this.s.slice(this.i, this.tokenEnd(this.i))}' is not a unit`, "Use mm or %, or a plain number for pixels", "unit", this.i, this.tokenEnd(this.i));
    }
    this.node();
  }

  call(name, start, end) {
    this.refs.push({ name, at: start, end, call: true });
    if (name === "transition") return this.transition(start, end);
    if (!isExprFunc(name)) this.fail(`'${name}' is not a function`, "Correct the name; hover an expression for the list", "function", start, end, { name });
    const open = this.i++;
    let nargs = 0;
    if (this.peek() !== ")") {
      for (;;) {
        this.ternary();
        nargs++;
        if (this.peek() === ",") { this.i++; continue; }
        break;
      }
    }
    if (this.peek() !== ")") { this.noLogic(); this.fail(`the '(' after '${name}' is never closed`, "Add the missing ')'", "paren", open, open + 1); }
    this.i++;
    if (nargs !== EXPR_FUNCS[name]) {
      this.fail(`'${name}' takes ${EXPR_FUNCS[name]} ${EXPR_FUNCS[name] === 1 ? "argument" : "arguments"}, not ${nargs}`, `Give '${name}' ${EXPR_FUNCS[name]}`, "arity", start, this.i, { name });
    }
    this.node();
  }

  /* lumiexpr_parse_transition(): a value, then a `ms` duration and a quoted curve that are no values. */
  transition(start, end) {
    if (this.inTransition) this.fail("a transition() cannot hold another", "Glide once: wrap the whole value", "transition-nested", start, end);
    if (this.transitions >= EXPR_TRANSITIONS) this.fail("an expression holds one transition()", "Glide the whole value once, or split it into two bindings", "transition-many", start, end);
    const open = this.i++;
    this.inTransition = true;
    this.ternary();
    this.inTransition = false;
    if (this.peek() !== ",") this.fail("transition() needs a duration", "Write it after the value, as in transition(x, 200ms)", "transition-duration", start, this.i);
    this.i++;
    this.skipWs();
    const at = this.i;
    while (isDigit(this.s[this.i] || "")) this.i++;
    const ms = Number(this.s.slice(at, this.i));
    if (this.i === at || this.s.slice(this.i, this.i + 2) !== "ms" || isAlnum(this.s[this.i + 2] || "")) {
      this.fail("a transition()'s duration is a whole number of ms", "Write it as 200ms", "transition-duration", at, this.tokenEnd(this.i));
    }
    this.i += 2;
    if (ms > EXPR_TRANSITION_MS) this.fail(`a transition() glides for ${EXPR_TRANSITION_MS} ms at most`, `Write ${EXPR_TRANSITION_MS}ms or less`, "transition-duration", at, this.i);
    if (this.peek() === ",") {
      this.i++;
      const quote = this.peek(), from = this.i;
      const close = quote === "'" || quote === '"' ? this.s.indexOf(quote, from + 1) : -1;
      const curve = close < 0 ? "" : this.s.slice(from + 1, close).replaceAll("_", "-");
      if (!EXPR_CURVES.includes(curve)) this.fail(`a transition()'s curve is one of ${EXPR_CURVES.map((c) => `'${c}'`).join(", ")}`, "Quote one of them", "transition-curve", from, close < 0 ? this.n : close + 1);
      this.i = close + 1;
    }
    if (this.peek() !== ")") { this.noLogic(); this.fail("the '(' after 'transition' is never closed", "Add the missing ')'", "paren", open, open + 1); }
    this.i++;
    this.transitions++;
    this.node();
  }

  ident() {
    const start = this.i;
    this.i = nameEnd(this.s, this.s[this.i] === "/" ? this.i + 1 : this.i);   // `/key` is a global, `.field` a list item's
    const name = this.s.slice(start, this.i);
    const end = this.i;
    if (this.peek() === "(") return this.call(name, start, end);
    this.refs.push({ name, at: start, end, call: false });
    // `i`/`total`/`g.uptime` bind by rule, never a distinct named binding.
    if (!EXPR_BUILTINS.includes(name)) {
      if (name.length > EXPR_NAME_LEN - 1) {
        this.fail(`the name '${name}' is longer than ${EXPR_NAME_LEN - 1} characters`, `Shorten the state key to ${EXPR_NAME_LEN - 1} characters`, "name-length", start, end, { name });
      }
      this.names.add(name);
      if (this.names.size > EXPR_MAX_NAMES) {
        this.fail(`this expression reads more than ${EXPR_MAX_NAMES} names`, "Split it, or compute part of it on the server", "names", start, end, { name });
      }
    }
    this.node();
  }

  primary() {
    const c = this.peek();
    if (c === "(") {
      const open = this.i++;
      this.ternary();
      if (this.peek() !== ")") { this.noLogic(); this.fail("this '(' is never closed", "Add the missing ')'", "paren", open, open + 1); }
      this.i++;
      return;
    }
    if (isDigit(c)) return this.number();
    if (isAlpha(c) || ((c === "." || c === "/") && isAlpha(this.s[this.i + 1] ?? ""))) return this.ident();
    this.noLogic();
    if (c) this.fail(`${JSON.stringify(c)} cannot stand here`, "Remove it, or put a value before it", "char", this.i, this.i + 1);
    this.fail("the expression ends too early", "Finish the expression after the last operator", "end", this.n, this.n);
  }

  unary() {
    const c = this.peek();
    if (c === "-") { this.i++; this.unary(); this.node(); return; }
    if (c === "+") { this.i++; this.unary(); return; }
    this.primary();
  }

  mul() {
    this.unary();
    while (["*", "/", "%"].includes(this.peek())) { this.i++; this.unary(); this.node(); }
  }

  add() {
    this.mul();
    while (["+", "-"].includes(this.peek())) { this.i++; this.mul(); this.node(); }
  }

  rel() {
    this.add();
    for (;;) {
      this.skipWs();
      const two = this.s.slice(this.i, this.i + 2);
      if (two === "<=" || two === ">=") this.i += 2;
      else if (["<", ">"].includes(this.peek())) this.i += 1;
      else break;
      this.add();
      this.node();
    }
  }

  eq() {
    this.rel();
    for (;;) {
      this.skipWs();
      const two = this.s.slice(this.i, this.i + 2);
      if (two === "==" || two === "!=") this.i += 2; else break;
      this.rel();
      this.node();
    }
  }

  /* `&&` then `||`, each left-associative and giving the operand that decides; lumilang_expr.inc's LUMIEXPR_INFIX holds the same order. */
  and() {
    this.eq();
    while (this.peek() === "&" && this.s[this.i + 1] === "&") { this.i += 2; this.eq(); this.node(); }
  }

  or() {
    this.and();
    while (this.peek() === "|" && this.s[this.i + 1] === "|") { this.i += 2; this.and(); this.node(); }
  }

  // The one nesting level, as lumiexpr_parse_ternary() counts it: a ternary's last branch is a loop, not a level.
  ternary() {
    if (++this.depth > EXPR_MAX_DEPTH) {
      this.fail(`this expression nests more than ${EXPR_MAX_DEPTH} levels deep`, "Flatten its brackets or its ? : choices", "depth");
    }
    this.or();
    while (this.peek() === "?" && this.s[this.i + 1] !== "?") {
      this.i++;
      this.ternary();
      if (this.peek() !== ":") { this.noLogic(); this.fail("this '?' has no ':'", "Add ': <value>' for the other case", "ternary"); }
      this.i++;
      this.or();
      this.node();
    }
    this.depth--;
  }

  parse() {
    if (this.peek() === "") this.fail("the expression is empty", "Write an expression, or remove the `expr`", "empty", 0, this.n);
    this.ternary();
    if (this.peek() !== "") { this.noLogic(); this.fail("there is text after a complete expression", "Remove it, or join it with an operator", "trailing"); }
    return this.count;
  }
}

/** The compiled instruction count `lumiexpr_compile()` would produce, or throws
 * `ExprError` on anything it would refuse to compile. */
export function exprNodeCount(src) {
  return new ExprParser(src).parse();
}

// --- points expressions (lumilang_line_geom.inc's points_expr_desugar) --------

function desugarNumber(src, i, n) {
  const nstart = i;
  while (i < n && isDigit(src[i])) i++;
  if (i < n && src[i] === ".") { i++; while (i < n && isDigit(src[i])) i++; }
  const nend = i;
  let ident = null;
  if (src.slice(i, i + 2) === "mm") { ident = "mm"; i += 2; }
  else if (src.slice(i, i + 2) === "vw") { ident = "vw"; i += 2; }
  else if (src.slice(i, i + 2) === "vh") { ident = "vh"; i += 2; }
  else if (i < n && src[i] === "%") { ident = "pct"; i += 1; }
  const text = ident ? `(${src.slice(nstart, nend)}*${ident})` : src.slice(nstart, nend);
  return [i, text];
}

/** The desugared text, and the source span `from[k]`..`to[k]` of each of its characters and of its end. */
export function pointsExprDesugarMap(src) {
  let text = "";
  const from = [], to = [];
  const emit = (t, a, b) => {
    const same = t.length === b - a;
    for (let k = 0; k < t.length; k++) { from.push(same ? a + k : a); to.push(same ? a + k + 1 : b); }
    text += t;
  };
  let pos = 0;
  const slen = src.length;
  while (pos < slen) {
    const start = pos;
    if (isAlpha(src[pos])) {
      pos = nameEnd(src, pos);
      emit(src.slice(start, pos), start, pos);
    } else if (isDigit(src[pos])) {
      const [next, t] = desugarNumber(src, pos, slen);
      pos = next;
      emit(t, start, pos);
    } else {
      pos++;
      emit(src[start], start, pos);
    }
  }
  from.push(slen);
  to.push(slen);
  return { text, from, to };
}

export function pointsExprDesugar(src) { return pointsExprDesugarMap(src).text; }

export function pointsExprNodeCount(src) { return exprNodeCount(pointsExprDesugar(src)); }

function scanPlain(src) {
  const p = new ExprParser(src);
  try {
    const count = p.parse();
    const error = count > EXPR_MAX_NODES
      ? { message: `this expression has ${count} steps, past the panel's ${EXPR_MAX_NODES}: ${REFUSED}`, what: `this expression has ${count} steps, past the panel's ${EXPR_MAX_NODES}`,
        why: REFUSED, fix: "Split it, or compute part of it on the server", at: 0, end: src.length, code: "budget" }
      : null;
    return { count, refs: p.refs, error };
  } catch (e) {
    if (!(e instanceof ExprError)) throw e;
    return { count: p.count, refs: p.refs, error: { message: e.message, what: e.what, why: e.why, fix: e.fix, detail: e.detail, at: e.at, end: e.end, code: e.code, name: e.ident } };
  }
}

/** `{count, refs, error}`: names and calls `{name, at, end, call}` read up to the
 * first error `{message, what, why, fix, detail, at, end, code, name}`, at offsets in `src`; a
 * `points` expression is desugared first and mapped back to the typed characters. */
export function scanExpr(src, points = false) {
  if (!points) return scanPlain(src);
  const m = pointsExprDesugarMap(src);
  const r = scanPlain(m.text);
  const back = (x) => ({ ...x, at: m.from[x.at], end: x.end > x.at ? m.to[x.end - 1] : m.from[x.at] });
  return { ...r, refs: r.refs.map(back), error: r.error && back(r.error) };
}

/** Every token of `src`, whether or not it parses: `{type, at, end}`, `type` one of
 * number (its unit suffix included), name, call (a name before `(`), string, operator, paren, comma, space, bad. */
export function lexExpr(src) {
  const out = [];
  const n = src.length;
  let i = 0;
  while (i < n) {
    const at = i, c = src[i];
    let type;
    if (" \t\r\n".includes(c)) {
      while (i < n && " \t\r\n".includes(src[i])) i++;
      type = "space";
    } else if (c === "'" || c === '"') {
      const close = src.indexOf(c, i + 1);
      i = close < 0 ? n : close + 1;
      type = "string";
    } else if (isDigit(c)) {
      while (i < n && (isDigit(src[i]) || src[i] === ".")) i++;
      if (src[i] === "%") i++;
      else while (i < n && isAlpha(src[i])) i++;
      type = "number";
    } else if (isAlpha(c) || ((c === "." || c === "/") && isAlpha(src[i + 1] ?? ""))) {
      i = nameEnd(src, c === "/" ? i + 1 : i);
      let j = i;
      while (j < n && " \t\r\n".includes(src[j])) j++;
      type = src[j] === "(" ? "call" : "name";
    } else if (/^(<=|>=|==|!=|&&|\|\|)/.test(src.slice(i, i + 2))) {
      i += 2;
      type = "operator";
    } else {
      i++;
      type = "+-*/%<>?:".includes(c) ? "operator" : "()".includes(c) ? "paren" : c === "," ? "comma" : "bad";
    }
    out.push({ type, at, end: i });
  }
  return out;
}
