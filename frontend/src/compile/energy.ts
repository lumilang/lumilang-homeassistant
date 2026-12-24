/* energy.py's tile for the setup's cards only (display-fleet HA-45): the power flow of a demo Energy setup, drawn from
 * demo sensors, so the card shows the design where the house has no Energy preferences. The editor and the panel still
 * get the integration's own compile (index.ts leaves an energy tile to it); the history sheet is not drawn. */
import { glyph } from "./icons";
import type { Obj } from "./py";
import { tile, type Build, type Tile } from "./tiles";
import { check, read } from "./value";

export interface EnergySetup { solar: string[]; grid: string[]; battery: string[]; devices: [string, string][] }

const SOURCES = ["solar", "grid", "battery"] as const;
const PEAK_W = 8000, MAX_D = 18, DEVICE_D = 5, NAME_MM = 8, PAD_MM = 3, MAX_ROUTES = 8, GAP = 1.5, READING_PX = 54, GLYPH_PX = 22;
const TONE: Record<string, string> = { solar: "warn", grid: "cool", battery: "ok", home: "accent", device: "muted" };
const GLYPH: Record<string, string> = { solar: "sun", grid: "plug", battery: "battery-medium", home: "house" };
const MDI: Record<string, string> = { solar: "solar-power", grid: "transmission-tower", battery: "home-battery", home: "home" };
const SCALE: Record<string, number> = { kW: 1000, MW: 1000000 };

interface Spot { x: number; y: number; d: number }
interface Layout { spots: Record<string, Spot>; devices: Spot[]; names: Spot[]; align: string; ports: [string, string] }
type Arrangement = [Record<string, Spot>, Spot[], Spot[], string, [string, string]];
const S = (x: number, y: number, d: number): Spot => ({ x, y, d });

function square(w: number, h: number): Arrangement {
  const d = Math.min((w - GAP) / 2, (h - GAP) / 2, MAX_D);
  const [x0, x1, y0, y1] = [d / 2, w - d / 2, d / 2, h - d / 2];
  return [{ solar: S(x0, y0, d), battery: S(x1, y0, d), grid: S(x0, y1, d), home: S(x1, y1, d) }, [], [], "center", ["s", "n"]];
}

function wide(w: number, h: number, devices: number): Arrangement {
  const dw = devices ? w * 0.58 : w;
  const d = Math.min((h - GAP) / 2, (dw - 2 * GAP) / 3, MAX_D);
  const [gx, hx] = [d / 2, dw - d / 2];
  const spots = { grid: S(gx, h / 2, d), solar: S((gx + hx) / 2, d / 2, d), battery: S((gx + hx) / 2, h - d / 2, d), home: S(hx, h / 2, d) };
  const dd = Math.min(d * 0.75, (h - GAP * (devices - 1)) / Math.max(devices, 1));
  const n = dd >= DEVICE_D ? devices : 0;
  const cx = dw + 2 * GAP + dd / 2;
  const row = Array.from({ length: n }, (_, k) => S(cx, (h * (k + 0.5)) / Math.max(n, 1), dd));
  const left = cx + dd / 2 + 1;
  const names = w - left >= NAME_MM ? row.map((s) => S((left + w) / 2, s.y, w - left)) : [];
  return [spots, row, names, "start", ["e", "w"]];
}

function upright(w: number, h: number, devices: number, solar: boolean): Arrangement {
  const devH = devices ? Math.min(h * 0.3, 15) : 0;
  const rows = solar ? 2 : 1;
  const d = Math.min((w - 2 * GAP) / 3, (h - devH - GAP * (rows - 1)) / rows, MAX_D);
  const mid = solar ? d * 1.5 + GAP : d / 2;
  const spots = { solar: S(w / 2, d / 2, d), grid: S(d / 2, mid, d), home: S(w / 2, mid, d), battery: S(w - d / 2, mid, d) };
  const dd = Math.min(d * 0.75, devH - 5, (w - GAP * (devices - 1)) / Math.max(devices, 1));
  const n = dd >= DEVICE_D ? devices : 0;
  const row = Array.from({ length: n }, (_, k) => S((w * (k + 0.5)) / Math.max(n, 1), h - 4.5 - dd / 2, dd));
  const names = n && w / n - 1 >= NAME_MM ? row.map((s) => S(s.x, h - 2, w / n - 1)) : [];
  return [spots, row, names, "center", ["s", "n"]];
}

function layout(w: number, h: number, devices: number, solar = true, pxPerMm = 0): Layout {
  const m = 0.8, iw = w - 2 * m, ih = h - 2 * m;
  const [spots, row, names, align, ports] = iw >= 1.25 * ih ? wide(iw, ih, devices)
    : ((iw - 2 * GAP) / 3) * pxPerMm < READING_PX ? square(iw, ih) : upright(iw, ih, devices, solar);
  if (devices && !row.length) return layout(w, h, 0, solar, pxPerMm);
  const pct = (s: Spot, size?: number): Spot => S(((s.x + m) * 100) / w, ((s.y + m) * 100) / h, size === undefined ? s.d : (size * 100) / w);
  return { spots: Object.fromEntries(Object.entries(spots).map(([k, s]) => [k, pct(s)])), devices: row.map((s) => pct(s)), names: names.map((s) => pct(s, s.d)), align, ports };
}

const mm = (v: number) => `${Math.floor(v * 10) / 10}mm`;
const r1 = (v: number) => Math.round(v * 10) / 10;

function circle(id: string, s: Spot, tone: string, kids: Obj[]): Obj {
  return {
    type: "col", id, width: mm(s.d), height: mm(s.d), justify: "center", align: "center", at: { x: r1(s.x), y: r1(s.y) },
    style: { "border-radius": mm(s.d / 2), "border-width": "0.6mm", "border-color": tone, "background-color": "surface-1" }, children: kids,
  };
}

const link = (id: string, from: string, to: string, tone: string, key: string, hidden?: string): Obj => ({
  type: "line", id, style: { "stroke-color": tone, "stroke-width": "0.6mm" }, route: { from, to },
  motion: { kind: "flow", count: 3, value: { $: key, min: 0, max: PEAK_W } }, ...(hidden !== undefined ? { hidden } : {}),
});

type States = Record<string, { state: string; attributes: Obj } | undefined>;
const watts = (states: States, ids: string[]) => ids.reduce((sum, e) => {
  const s = states[e], v = s ? parseFloat(s.state) : NaN;
  return sum + (Number.isFinite(v) ? v : 0) * (SCALE[s?.attributes?.unit_of_measurement] ?? 1);
}, 0);

/** The energy tile `b` asks for on `setup`, for a glass of `dpi`; `fillMm`: the height it fills, as energy.py `tile`. */
export function energyTile(b: Build, setup: EnergySetup, fillMm: number, dpi: number): Tile {
  const px = dpi / 25.4, mdi = b.icon.startsWith("mdi:"), key = (n: string) => `${b.tid}.${n}`;
  const rows = fillMm ? 1 : Math.max(1, Math.min(parseInt(b.size.slice(-1), 10), b.rows_fit));
  const h = (fillMm || rows * 12 + (rows - 1) * 2) - PAD_MM;
  const links = SOURCES.reduce((n, k) => n + (setup[k].length ? (k === "solar" ? 1 : 2) : 0), 0);
  const slots = Math.min(fillMm ? 4 : 1 + rows, MAX_ROUTES - links);
  const lay = layout((b.width_mm ?? 0) - PAD_MM, h, Math.min(setup.devices.length, slots), setup.solar.length > 0, px);
  const id = (part: string) => `${b.tid}e_${part}`;
  const text = (w: number) => { const a = Math.abs(Math.round(w)); return a < 1000 ? `${a} W` : `${(a / 1000).toFixed(1).replace(".", b.texts.decimal)} kW`; };
  const holds = (s: Spot) => s.d * px >= READING_PX;
  const inside = (kind: string | null, k: string, s: Spot): Obj[] => {
    const value = holds(s) ? [{ type: "label", class: "name", text: read(k) }] : [];
    if (kind === null || (value.length && s.d * px < READING_PX + GLYPH_PX)) return value;
    return [{ type: "label", class: ["glyph"], text: mdi ? `mdi:${MDI[kind]}` : glyph(GLYPH[kind]), style: { color: TONE[kind] } }, ...value];
  };
  const links_: Obj[] = [], nodes: Obj[] = [], bindings: Obj = {}, ev: Tile["evaluate"] = {};
  // A preview's bindings are read by `evaluate` from the demo states, not templates HA renders.
  const bind = (k: string, f: (s: States) => string | number, as?: string) => { bindings[k] = { template: "demo", ...(as ? { as, default: 0 } : {}) }; ev[k] = (s) => String(f(s as States)); };
  const sum = (s: States) => [...SOURCES].reduce((n, k) => n + watts(s, setup[k]), 0);
  bind(key("home"), (s) => text(Math.max(sum(s), 0)));
  for (const kind of SOURCES) {
    const ids = setup[kind];
    if (!ids.length) continue;
    const spot = lay.spots[kind], src = id(kind);
    bind(key(kind), (s) => text(watts(s, ids)));
    nodes.push(circle(src, spot, TONE[kind], inside(kind, key(kind), spot)));
    const into = key(`${kind}_in`);
    bind(into, (s) => Math.max(Math.round(watts(s, ids)), 0), "number");
    if (kind === "solar") { links_.push(link(`${src}_in`, src, id("home"), TONE[kind], into)); continue; }
    const out = key(`${kind}_out`);
    bind(out, (s) => Math.max(Math.round(-watts(s, ids)), 0), "number");
    links_.push(link(`${src}_in`, src, id("home"), TONE[kind], into, check(out, ">", 0)));
    links_.push(link(`${src}_out`, id("home"), src, TONE[kind], out, check(out, "<", 1)));
  }
  nodes.push(circle(id("home"), lay.spots.home, TONE.home, inside("home", key("home"), lay.spots.home)));
  const top = (s: States, k: number) => setup.devices.map(([e, n]) => [watts(s, [e]), n] as [number, string]).sort((a, c) => c[0] - a[0])[k];
  lay.devices.forEach((spot, k) => {
    const [nid, dk] = [id(`d${k}`), key(`d${k}`)], holdsIt = holds(spot);
    bind(dk, (s) => (holdsIt ? text(top(s, k)[0]) : `${text(top(s, k)[0])} · ${top(s, k)[1]}`));
    bind(key(`d${k}_w`), (s) => Math.round(top(s, k)[0]), "number");
    links_.push(link(`${nid}_in`, `${id("home")}.${lay.ports[0]}`, `${nid}.${lay.ports[1]}`, TONE.device, key(`d${k}_w`)));
    nodes.push(circle(nid, spot, TONE.device, holdsIt ? inside(null, dk, spot) : []));
    if (k < lay.names.length) {
      const nameKey = holdsIt ? key(`d${k}_n`) : dk, box = lay.names[k];
      if (holdsIt) bind(nameKey, (s) => top(s, k)[1]);
      nodes.push({ type: "label", class: "state", text: read(nameKey), "text-overflow": "ellipsis", "text-align": lay.align, width: `${Math.floor(box.d)}%`, at: { x: r1(box.x), y: r1(box.y) } });
    }
  });
  const stage = { type: "box", width: "fill", height: "fill", children: [...links_, ...nodes] };
  const root = { type: "col", class: "tile", id: b.tid, style: { "route-gap": "1.5mm" }, children: [stage] };
  return tile(root, bindings, { evaluate: ev, rows });
}
