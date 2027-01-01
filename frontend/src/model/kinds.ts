/* Tiles made in the browser from tile_kinds.json, as tile_kinds.py makes them (the same file, the same steps), and the
 * state their bindings have now. @req HA-313 */
import type { Size, Tile } from "../api/types";
import { D } from "../compile/data";
import type { Json, Obj } from "../compile/py";
import { domainOf, partOffered } from "../compile/tiles";
import type { Hass } from "../hass";

const K = D.kinds.steps as Obj;
const MEGA = K.mega as Record<string, string>;

export interface Made { node: Obj; layers: Obj[]; state: Obj }

class Maker {
  node: Obj; layers: Obj[] = []; bindings: Obj = {}; state: Obj = {};
  values: Obj; facts: Record<string, boolean>; a: Obj; e;
  constructor(readonly t: Tile, readonly tid: string, readonly size: Size, readonly hass: Hass, icon: string, name: string, readonly texts: Record<string, string>, alone: boolean) {
    const st = hass.states[t.entity!], a = (this.a = st.attributes), unit = (hass as Obj).config?.unit_system?.temperature ?? "°C";
    const e = (this.e = { entity_id: t.entity!, name, attributes: a }), domain = domainOf(e), own = K.domains[domain] ?? {}, wide = size !== "1x1";
    this.node = { id: tid, name, icon };
    const tones = D.kinds.tones[domain] ?? {}, range = [t.min ?? (a.unit_of_measurement === "%" ? 0 : null), t.max ?? (a.unit_of_measurement === "%" ? 100 : null)];
    const numeric = ["sensor", "number", "input_number", "counter"].includes(domain) || "unit_of_measurement" in a;
    this.values = { id: t.entity, tid, name, domain, unit, tones, words: { words: 1 }, step: a.target_temp_step ?? (unit === "°F" ? 1 : 0.5), level: texts.percent.replace("{n}", `{round(${tid}.lvl / 2.55)}`), ...own };
    if (own.modes) this.values.modes = (this.fill(own.modes) ?? []).slice(0, D.tiles.MAX_OPTIONS);
    this.facts = {
      wide, alone, readonly: t.tap === "none", own: Array.isArray(t.tap), taps: t.tap !== "none", numeric, toned: domain in D.kinds.tones,
      trend: wide && numeric && range[0] != null && range[1] != null && range[1] > range[0],
    };
  }

  value(name: string): Json {
    const [what, arg] = name.split(" "), v = `${this.tid}.${arg}`;
    if (what === "number") return this.number(v);
    if (what === "missing") return this.missing(v);
    if (what === "said") {
      const unit = this.missing(v), last = unit.slice(unit.lastIndexOf(" : ") + 4, -2);
      return `{${v} == 'unavailable' || ${v} == 'unknown' ? '${unit}' : '${this.number(v)} ${unit.split("?").length === 3 ? last : unit}'}`;
    }
    if (what === "places") return Object.fromEntries(this.values[arg].map((x: string, i: number) => [x, i]));
    const [path, or] = name.split("|"), [group, key] = path.split("."), where = ({ a: this.a, t: this.texts, o: this.t } as Obj)[group];
    if (!where) return key ? this.values[group][key] : this.values[group];
    return where[key] ?? (or ? JSON.parse(or) : where[key]);
  }

  number(v: string): string {
    const mark = this.texts.decimal, own = K.domains[domainOf(this.e)], cut = (n: number): string => {
      if (mark === "." || !n) return own ? `{round(${v} * 10) / 10}` : `{fixed(${v}, ${n})}`;
      const size = `round(abs(${v}) * ${10 ** n})`, part = `${size} % ${10 ** n}`;
      return `{${v} < 0 ? '-' : ''}{floor(${size} / ${10 ** n})}${mark}{${n > 1 ? `pad(${part}, ${n})` : part}}`;
    };
    if (own) return cut(1);
    const digits = this.a.display_precision, unit = this.a.unit_of_measurement, plain = digits == null ? `{${v}}` : cut(digits);
    if (unit === "%") return this.texts.percent.replace("{n}", plain);
    return unit in MEGA ? `{abs(${v}) >= 1000000 ? '{fixed(${v} / 1000000, 3)}' : '${plain}'}` : plain;
  }

  missing(v: string): string {
    const unit = this.a.unit_of_measurement ?? "", said = `'${unit === "%" ? "" : unit}'`;
    return `{${v} == 'unavailable' ? '${this.texts.unavailable}' : ${v} == 'unknown' ? '${this.texts.unknown}' : ${unit in MEGA ? `abs(${v}) >= 1000000 ? '${MEGA[unit]}' : ` : ""}${said}}`;
  }

  fact(word: string): boolean {
    if (word[0] === "!") return !this.fact(word.slice(1));
    if (word in this.facts) return this.facts[word];
    const test = K.facts[word], key = test.attr ?? test.opt;
    if (test.part && !(partOffered(test.part, this.e, this.size) && (this.t.features?.includes(test.part) ?? D.tiles.OPTIONAL_PARTS[test.part].unasked ?? true))) return false;
    if (!key) return true;
    const has = test.attr ? this.values[key] ?? this.a[key] : (this.t as Obj)[key];
    if (test.least) return (has ?? []).length >= test.least;
    return has != null && (!test.any || [has].flat().some((x: Json) => test.any.includes(x)));
  }

  fill(v: Json): Json {
    if (Array.isArray(v)) return v.map((x) => this.fill(x));
    if (v && typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [this.fill(k), this.fill(x)]));
    if (typeof v !== "string") return v;
    const whole = /^<<([^<>]+)>>$/.exec(v);
    return whole ? this.value(whole[1]) : v.replace(/<<([^<>]+)>>/g, (_, n) => String(this.value(n)));
  }

  each(step: Obj, into: Obj[]): void {
    const st = this.hass.states[this.t.entity!];
    this.fill(step.each).forEach((it: Json, i: number) => {
      Object.assign(this.values, { i, it, word: typeof it === "string" ? this.hass.formatEntityState?.(st, it) ?? it : "" });
      into.push(this.fill(step.node));
    });
  }

  step(s: Obj): void {
    if (!(s.if ?? "").split(" ").filter(Boolean).every((w: string) => w.split("|").some((x) => this.fact(x)))) return;
    for (const n of s.with ?? []) this.step(K[n]);
    if (s.page) this.node = this.fill(s.page);
    else if (s.node) Object.assign(this.node, this.fill(s.node));
    const own = (o: Obj) => Object.fromEntries(Object.entries(o).map(([k, v]) => [`${this.tid}.${k}`, v]));
    Object.assign(this.bindings, own(this.fill(s.bind ?? {})));
    Object.assign(this.state, own(s.state ?? {}), own(Object.fromEntries((s.parts ?? []).map((p: string) => [p, s.empty]))));
    if (s.layer) this.layers.push(this.fill(s.layer));
    const kids = () => this.layers.at(-1)!.root.children as Obj[];
    if (s.body) kids().push(this.fill(s.body));
    if (s.keys) this.each(s.keys, kids().at(-1)!.children);
    if (s.row) { const row: Obj[] = []; this.each(s.row, row); this.node.children.push({ type: "row", width: "fill", gap: "1.5mm", children: row }); }
  }
}

/** What a binding of tile_kinds.json reads now (the panel gets the same from panel.py). */
function now(b: Obj, hass: Hass, entity: string): Json {
  const st = hass.states[entity], v = b.attribute ? st.attributes[b.attribute] : st.state;
  if (b.words) return hass.formatEntityState?.(st) ?? st.state;
  if (b.map) return b.map[v] ?? b.default;
  const n = typeof v === "number" ? v : v === "" || v == null ? NaN : Number(v);
  return b.as === "number" || b.attribute ? (Number.isNaN(n) ? b.default : n) : Number.isNaN(n) ? v : n;
}

/** The tile `t` as node `tid`, its sheets and its state; null for a kind that is not in the file, or a device that is gone. */
export function make(t: Tile, tid: string, size: Size, kind: string, hass: Hass, icon: string, name: string, texts: Record<string, string>, alone: boolean): Made | null {
  if (!D.kinds.kinds.includes(kind) || !t.entity || !hass.states[t.entity]) return null;
  const m = new Maker(t, tid, size, hass, icon, name, { ...D.kinds.texts, ...texts }, alone);
  for (const s of K[kind]) m.step(s);
  return { node: m.node, layers: m.layers, state: { ...m.state, ...Object.fromEntries(Object.entries(m.bindings).map(([k, b]) => [k, now(b, hass, t.entity!)])) } };
}
