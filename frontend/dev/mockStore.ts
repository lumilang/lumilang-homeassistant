/* The store's websocket commands (store/*, assist/save|check|ports) served from memory, as store.py and its fake store
 * answer them: the store page, the adopt and publish sheets and the document editor run in tests and `npm run dev`
 * without an integration. Ranking and the rating rules follow PLAN §3.3 (Bayesian score, needs a use, not your own). */
import { docKeys, read, renameKeys } from "../src/compile/value";
import type { Hass } from "../src/hass";
import { clone } from "../src/util";
import { ApiError, type AdoptFinding, type Api, type AssistEntry, type MyRating, type PortCandidate, type PublishPort, type ShareSource, type RatingRow, type StoreItem, type StorePort, type StoreShare, type StoreVersion } from "../src/api/types";

/** One item as the mock keeps it: the list row, its versions, documents and ports by version, ratings. */
export interface MockItem {
  item: StoreItem & { description: string; versions: StoreVersion[] };
  docs: Record<string, unknown>;
  ports: Record<string, Omit<StorePort, "candidates" | "auto" | "safety">[]>;
  ratings: RatingRow[];
  mine?: MyRating | null;
  own?: boolean;
  used?: boolean;
}

const C = 5, M = 3.5;
const score = (sum: number, n: number) => (C * M + sum) / (C + n);
const SAFETY_DOMAINS = new Set(["lock", "alarm_control_panel", "cover"]);
const SAFETY_CLASSES = new Set(["garage", "gate", "door", "garage_door"]);

const label = (key: string, font = "title") => ({ type: "label", font, text: read(key), id: `l_${key}` });
const doc = (id: string, title: string, keys: string[]) => ({
  lumilang: 1, id,
  root: { type: "col", width: "fill", height: "fill", padding: "3mm", gap: "2mm",
    children: [{ type: "label", font: "label", text: title }, ...keys.map((k, i) => ({ ...label(k, i ? "label" : "title") }))] },
});

/** A few items: weather on e-paper (an update waits for it), a room climate, a door/lock board with safety ports. */
export function sampleStore(): MockItem[] {
  const v = (n: number) => `00000000-0000-4000-8000-00000000000${n}`;
  const i = (n: number) => `10000000-0000-4000-8000-00000000000${n}`;
  const base = { licensed: true, official: false, forked_from: null, bindable: true, missing_domains: [], update: null, installed: null };
  const row = (stars: number, comment: string | null, author: string | null, at: string, seq = 1): RatingRow => ({ id: `r-${author}-${at}`, author, stars, comment, created_at: at, updated_at: at, version_seq: seq });
  const ratings = (rows: RatingRow[]) => rows;
  const items: MockItem[] = [
    {
      item: { ...base, id: i(1), version: v(2), title: "Weather (e-paper)", summary: "Today's weather and the outdoor temperature, big enough to read across the room.", description: "A calm e-paper screen: condition, outdoor temperature and humidity. Bind your own weather entity and an outdoor sensor.",
        boards: ["nm-epd-420", "400x300"], tags: ["weather", "e-paper"], label: "1.2.0", seq: 2, author: "ola", official: true, installs: 41, updated_at: "2026-10-12T08:00:00Z", rating: null,
        ports: [{ name: "weather", domain: "weather", device_class: null, required: true }, { name: "outdoor_temp", domain: "sensor", device_class: "temperature", required: true }, { name: "humidity", domain: "sensor", device_class: "humidity", required: false }],
        installed: { item: i(1), version: v(1), sha256: "a".repeat(64), label: "1.1.0", seq: 1, file: "weather-e-paper.lumi.json",
          mapping: { weather: "weather.home", outdoor_temp: "sensor.outdoor_temperature" }, panel_ids: ["p1"] },
        update: { version: v(2), label: "1.2.0", seq: 2 },
        versions: [{ id: v(2), seq: 2, label: "1.2.0", changelog: "Humidity line; larger temperature.", created_at: "2026-10-12T08:00:00Z", yanked: false, license: "CC0-1.0" },
          { id: v(1), seq: 1, label: "1.1.0", changelog: "First release.", created_at: "2026-09-20T08:00:00Z", yanked: false, license: "CC0-1.0" }] },
      docs: { [v(2)]: doc("weather", "Weather", ["outdoor_temp", "weather", "humidity"]), [v(1)]: doc("weather", "Weather", ["outdoor_temp", "weather"]) },
      ports: {
        [v(2)]: [
          { key: "weather", direction: "in", domain: "weather", required: true, name_hint: "Weather forecast", sample: "sunny" },
          { key: "outdoor_temp", direction: "in", domain: "sensor", device_class: "temperature", unit: "°C", as: "number", required: true, name_hint: "Outdoor temperature", sample: 14.5 },
          { key: "humidity", direction: "in", domain: "sensor", device_class: "humidity", unit: "%", required: false, name_hint: "Humidity", sample: 61 },
        ],
        [v(1)]: [
          { key: "weather", direction: "in", domain: "weather", required: true, name_hint: "Weather forecast", sample: "sunny" },
          { key: "outdoor_temp", direction: "in", domain: "sensor", device_class: "temperature", unit: "°C", required: true, name_hint: "Outdoor temperature", sample: 14.5 },
        ],
      },
      ratings: ratings([row(5, "Exactly what my hallway needed.", "anna", "2026-10-11T10:00:00Z", 2), row(4, "Readable from far away.", "jo", "2026-10-02T10:00:00Z"), row(5, null, null, "2026-09-28T10:00:00Z"), row(4, null, "lu", "2026-09-25T10:00:00Z")]),
      used: true,
    },
    {
      item: { ...base, id: i(2), version: v(3), title: "Room climate", summary: "Temperature and humidity of one room, with a comfort hint.", description: "Two numbers and a word: is the room comfortable?",
        boards: ["dlc35010r", "480x320"], tags: ["climate", "sensors"], label: "0.3.0", seq: 3, author: "jo", installs: 12, updated_at: "2026-10-08T08:00:00Z", rating: null,
        ports: [{ name: "room_temp", domain: "sensor", device_class: "temperature", required: true }, { name: "room_humidity", domain: "sensor", device_class: "humidity", required: false }],
        versions: [{ id: v(3), seq: 3, label: "0.3.0", changelog: "Comfort hint.", created_at: "2026-10-08T08:00:00Z", yanked: false, license: "CC-BY-4.0" }] },
      docs: { [v(3)]: doc("climate", "Room climate", ["room_temp", "room_humidity"]) },
      ports: { [v(3)]: [
        { key: "room_temp", direction: "in", domain: "sensor", device_class: "temperature", unit: "°F", as: "number", required: true, name_hint: "Room temperature", sample: 70 },
        { key: "room_humidity", direction: "in", domain: "sensor", device_class: "humidity", unit: "%", required: false, name_hint: "Humidity", sample: 45 },
      ] },
      ratings: ratings([row(3, "Fine, a bit plain.", "anna", "2026-10-09T10:00:00Z", 3)]),
    },
    {
      item: { ...base, id: i(3), version: v(4), title: "Front door", summary: "Lock state and the alarm, at the door.", description: "Shows whether the front door is locked and the alarm is set. Nothing on it runs a service.",
        boards: ["esp32_2432s024", "320x240"], tags: ["security", "door"], label: "1.0.0", seq: 1, author: "kim", installs: 7, updated_at: "2026-09-01T08:00:00Z", rating: null,
        ports: [{ name: "door_lock", domain: "lock", required: true }, { name: "alarm", domain: "alarm_control_panel", required: false }],
        versions: [{ id: v(4), seq: 1, label: "1.0.0", changelog: "First release.", created_at: "2026-09-01T08:00:00Z", yanked: false, license: "MIT" }] },
      docs: { [v(4)]: doc("door", "Front door", ["door_lock", "alarm"]) },
      ports: { [v(4)]: [
        { key: "door_lock", direction: "in", domain: "lock", required: true, name_hint: "Door lock", sample: "locked" },
        { key: "alarm", direction: "in", domain: "alarm_control_panel", required: false, name_hint: "Alarm panel", sample: "disarmed" },
      ] },
      ratings: [],
    },
    {
      item: { ...base, id: i(4), version: v(5), title: "Garden irrigation", summary: "Soil moisture and the valve, for the shed.", description: "Needs a valve entity.",
        boards: [], tags: ["garden"], label: "0.1.0", seq: 1, author: "lu", installs: 2, updated_at: "2026-10-10T08:00:00Z", rating: null,
        ports: [{ name: "valve", domain: "valve", required: true }, { name: "soil", domain: "sensor", device_class: "moisture", required: true }],
        versions: [{ id: v(5), seq: 1, label: "0.1.0", changelog: null, created_at: "2026-10-10T08:00:00Z", yanked: false, license: "CC-BY-4.0" }] },
      docs: { [v(5)]: doc("garden", "Garden", ["soil", "valve"]) },
      ports: { [v(5)]: [
        { key: "valve", direction: "in", domain: "valve", required: true, name_hint: "Irrigation valve", sample: "closed" },
        { key: "soil", direction: "in", domain: "sensor", device_class: "moisture", unit: "%", required: true, name_hint: "Soil moisture", sample: 33 },
      ] },
      ratings: [row(3, null, "anna", "2026-10-11T10:00:00Z")],
    },
  ];
  return items;
}

/** What this home's entities offer a port, best first, as store_ports.py ranks them (domain > class > unit > area > name). */
export function candidatesFor(hass: Hass | undefined, port: Omit<StorePort, "candidates" | "auto" | "safety">, area?: string | null): PortCandidate[] {
  if (!hass) return [];
  const words = (port.name_hint ?? port.key).toLowerCase().split(/[^a-z0-9]+/).filter((w) => w.length > 2);
  return Object.values(hass.states).filter((s) => port.domain === "*" || s.entity_id.split(".")[0] === port.domain).map((s) => {
    const a = s.attributes ?? {}, why: PortCandidate["why"] = ["domain"];
    const ent = (hass as any).entities?.[s.entity_id];
    let sc = 10;
    if (port.device_class && a.device_class === port.device_class) { sc += 5; why.push("device_class"); }
    if (port.unit && a.unit_of_measurement === port.unit) { sc += 3; why.push("unit"); }
    if (area && ent?.area_id === area) { sc += 2; why.push("area"); }
    const name = String(a.friendly_name ?? s.entity_id).toLowerCase();
    if (words.some((w) => name.includes(w) || s.entity_id.includes(w))) { sc += 1; why.push("name"); }
    const areaName = ent?.area_id ? (hass as any).areas?.[ent.area_id]?.name ?? null : null;
    return { entity_id: s.entity_id, name: String(a.friendly_name ?? s.entity_id), area: areaName, state: s.state, unit: a.unit_of_measurement ?? null, score: sc, why };
  }).sort((x, y) => y.score - x.score || x.entity_id.localeCompare(y.entity_id)).slice(0, 8);
}

export const isSafety = (p: { domain: string; device_class?: string | null }) => SAFETY_DOMAINS.has(p.domain) || SAFETY_CLASSES.has(p.device_class ?? "");

/** The checks store/check makes of a mapping, in the order the sheet lists them. */
export function checkMapping(hass: Hass | undefined, ports: Omit<StorePort, "candidates" | "auto" | "safety">[], mapping: Record<string, string>): AdoptFinding[] {
  const out: AdoptFinding[] = [];
  for (const p of ports) {
    const eid = mapping[p.key];
    if (!eid) { if (p.required) out.push({ port: p.key, code: "missing_required", level: "error" }); continue; }
    const st = hass?.states[eid];
    if (p.domain !== "*" && eid.split(".")[0] !== p.domain) { out.push({ port: p.key, code: "wrong_domain", level: "error", detail: { have: eid.split(".")[0], want: p.domain } }); continue; }
    if (!st || st.state === "unavailable") out.push({ port: p.key, code: "entity_unavailable", level: "warning" });
    const unit = st?.attributes?.unit_of_measurement;
    if (p.unit && unit && unit !== p.unit) out.push({ port: p.key, code: "unit_mismatch", level: "warning", detail: { have: unit, want: p.unit } });
    const dc = st?.attributes?.device_class;
    if (p.device_class && dc && dc !== p.device_class) out.push({ port: p.key, code: "device_class_mismatch", level: "warning", detail: { have: dc, want: p.device_class } });
  }
  return out;
}

const SLUG = (s: string) => s.replace(/^[a-z_]+\./, "").replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "value";

/** The store commands over `items`; `account` false answers `no_account` where store.py would. */
export function mockStoreApi(opts: {
  hass?: () => Hass | undefined;
  items?: MockItem[];
  account?: boolean;
  /** assist/get's entries, for assist/save|check|ports. */
  entries?: () => (AssistEntry & { document: unknown; state: Record<string, unknown> | null })[];
  /** A new entry saved: add it where the page lists entries. */
  addEntry?: (e: AssistEntry & { document: unknown; state: Record<string, unknown> | null }) => void;
  /** My shares; `share` maps a share link's token to the item it opens. */
  shares?: StoreShare[];
  share?: Record<string, string>;
  /** Our pick and the starters, by item id; none: a store from before them. */
  picks?: { pick: string | null; current: boolean; starters: string[] };
  /** The "count my panels" switch as it stands. */
  counting?: { on: boolean; said: boolean };
  /** Whether the panel an install goes to is online (store_install's `online`). */
  online?: boolean;
  delay?: number;
} = {}): Partial<Api> & { items: MockItem[]; published: unknown[]; shares: StoreShare[] } {
  const items = opts.items ?? sampleStore();
  const shares = opts.shares ?? [];
  const published: unknown[] = [];
  const counting = { on: true, said: false, ...opts.counting };
  const lineage = new Map<string, { item: string; seq: number }>();
  const wait = <T>(v: T) => new Promise<T>((r) => setTimeout(() => r(clone(v)), opts.delay ?? 0));
  const find = (id: string) => {
    const it = items.find((x) => x.item.id === id);
    if (!it) throw new ApiError("not_found", "not_found");
    return it;
  };
  const byVersion = (version: string) => {
    const it = items.find((x) => version in x.docs);
    if (!it) throw new ApiError("not_found", "not_found");
    return it;
  };
  const rated = (it: MockItem) => {
    const rows = [...it.ratings, ...(it.mine ? [{ stars: it.mine.stars }] : [])];
    const sum = rows.reduce((a, r) => a + r.stars, 0);
    return { avg: rows.length ? Math.round((sum / rows.length) * 10) / 10 : null, count: rows.length, score: score(sum, rows.length) };
  };
  const row = (it: MockItem): StoreItem => {
    const { description: _d, versions: _v, ...r } = it.item;
    const have = new Set(Object.keys(opts.hass?.()?.states ?? {}).map((e) => e.split(".")[0]));
    const missing = [...new Set(r.ports.filter((p) => p.required && p.domain !== "*" && !have.has(p.domain)).map((p) => p.domain))];
    return { ...r, rating: rated(it), bindable: !missing.length, missing_domains: missing };
  };
  const entry = (id: string) => {
    const e = opts.entries?.().find((x) => x.id === id);
    if (!e) throw new ApiError("not_found", "no_entry");
    return e;
  };
  const proposed = (document: unknown): PublishPort[] => {
    const keys = new Set(docKeys(document).filter((k) => /^[a-z_]+\.[a-z0-9_]+/.test(k)));
    const used = new Map<string, number>();
    const hass = opts.hass?.();
    return [...keys].sort().map((from) => {
      const [domain] = from.split(".");
      const a = hass?.states[from.split(".").slice(0, 2).join(".")]?.attributes ?? {};
      const stem = a.device_class ?? domain;
      const n = (used.get(stem) ?? 0) + 1;
      used.set(stem, n);
      const hint = `${String(stem).replace(/_/g, " ").replace(/^./, (c: string) => c.toUpperCase())} ${domain === "sensor" ? "sensor" : ""}`.trim();
      return { from, key: n > 1 ? `${SLUG(stem)}_${n}` : SLUG(stem), domain, device_class: a.device_class ?? null, unit: a.unit_of_measurement ?? null, attribute: from.split(".")[2] ?? null, as: null, name_hint: hint, required: true };
    });
  };
  const rewrite = (v: unknown, map: Map<string, string>): unknown => {
    if (typeof v === "string") return renameKeys(v, (k) => map.get(k));
    if (Array.isArray(v)) return v.map((x) => rewrite(x, map));
    if (v && typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, k === "$" && typeof x === "string" && map.has(x) ? map.get(x) : rewrite(x, map)]));
    return v;
  };
  /** The mock keeps no design to compile: anything but an assistant's version shows its newest one. */
  const entryOf = (s: ShareSource) => (s.kind === "assist" ? s.id : opts.entries?.()[0]?.id ?? s.id);
  const preview = (id: string, ports?: PublishPort[]) => {
    const e = entry(id);
    const ps = ports ?? proposed(e.document);
    const map = new Map(ps.map((p) => [p.from, p.key]));
    const document = rewrite(e.document, map);
    const state = Object.fromEntries(Object.entries(e.state ?? {}).map(([k, x]) => [map.get(k) ?? k, x]));
    const bindings = { format: 1 as const, ports: ps.map(({ from: _f, ...p }) => ({ ...p, placeholder: `{{${p.key}}}`, direction: "in" })) };
    const leaks: { path: string; why: string }[] = [];
    const scan = (v: unknown, path: string) => {
      if (typeof v === "string" && /^(sensor|light|switch|binary_sensor|climate|weather|lock|cover)\.[a-z0-9_]+/.test(v)) leaks.push({ path, why: "entity_id" });
      else if (Array.isArray(v)) v.forEach((x, i) => scan(x, `${path}[${i}]`));
      else if (v && typeof v === "object") Object.entries(v).forEach(([k, x]) => { if (/^(sensor|light)\./.test(k)) leaks.push({ path: `${path}.${k}`, why: "entity_id" }); scan(x, `${path}.${k}`); });
    };
    scan(document, "document");
    scan(state, "state");
    ps.forEach((p, i) => scan(p.name_hint, `bindings.ports[${i}].name_hint`));
    const texts = Object.entries(state).map(([k, x]) => ({ path: `state/sample.json#/${k}`, field: k, value: String(x) }));
    return { ports: ps, document, bindings, state, leaks, texts, title: "", design: null, left_out: [], shows: ps.map((p) => ({ domain: p.domain, device_class: p.device_class })), pages: 1, boards: ["480x480"] };
  };
  const installedAs = (file: string) => {
    const it = items.find((x) => x.item.installed?.file === file);
    if (!it) throw new ApiError("not_store", "not_store");
    return it;
  };
  return {
    items,
    published,
    shares,
    storeList: async (q) => {
      let list = items.map(row);
      if (q.q) { const w = q.q.toLowerCase(); list = list.filter((r) => `${r.title} ${r.summary} ${r.tags.join(" ")}`.toLowerCase().includes(w)); }
      if (q.tag) list = list.filter((r) => r.tags.includes(q.tag!));
      if (q.board) list = list.filter((r) => !r.boards.length || r.boards.includes(q.board!));
      if (q.bindable_only) list = list.filter((r) => r.bindable);
      const sort = q.sort ?? "rating";
      list.sort((a, b) => sort === "installs" ? b.installs - a.installs : sort === "new" ? String(b.updated_at).localeCompare(String(a.updated_at)) : (b.rating?.score ?? M) - (a.rating?.score ?? M) || b.installs - a.installs);
      const at = q.cursor ? Number(q.cursor) : 0;
      const PAGE = 3;
      return wait({ state: "ok" as const, items: list.slice(at, at + PAGE), next: at + PAGE < list.length ? String(at + PAGE) : null });
    },
    storeItem: async (id, share) => {
      const it = find(id);
      if (share && opts.share?.[share] !== id) throw new ApiError("not_found", "not_found");
      const r = rated(it);
      const hist = [1, 2, 3, 4, 5].map((s) => [...it.ratings, ...(it.mine ? [it.mine] : [])].filter((x) => x.stars === s).length);
      return wait({ item: { ...row(it), description: it.item.description, versions: it.item.versions }, ratings: { summary: { avg: r.avg, count: r.count, hist }, ratings: [...it.ratings].sort((a, b) => b.updated_at.localeCompare(a.updated_at)), next: null }, mine: it.mine ?? null, account: opts.account !== false });
    },
    storeRate: async ({ item, stars, comment }) => {
      const it = find(item);
      if (opts.account === false) throw new ApiError("no_account", "no_account");
      if (it.own) throw new ApiError("store-rating-own-item", "store-rating-own-item");
      if (!it.used && !it.item.installed) throw new ApiError("store-rating-needs-use", "store-rating-needs-use");
      const now = new Date().toISOString();
      it.mine = { stars, comment: comment ?? null, created_at: it.mine?.created_at ?? now, updated_at: now };
      return wait(it.mine);
    },
    storeUnrate: async (item) => { find(item).mine = null; await wait(null); },
    storePorts: async (version) => {
      const it = byVersion(version);
      const hass = opts.hass?.();
      const ports = (it.ports[version] ?? []).map((p) => {
        const safety = isSafety(p);
        const candidates = candidatesFor(hass, p).filter((c) => !safety || !SAFETY_CLASSES.has(String(hass?.states[c.entity_id]?.attributes?.device_class)) || p.device_class);
        const strong = candidates.filter((c) => c.why.includes("device_class") || p.domain !== "sensor");
        return { ...p, safety, candidates, auto: !safety && strong.length === 1 ? strong[0].entity_id : null };
      });
      return wait({ source: "bindings" as const, ports });
    },
    storeCheck: async ({ version, mapping }) => {
      const findings = checkMapping(opts.hass?.(), byVersion(version).ports[version] ?? [], mapping);
      return wait({ ok: !findings.some((f) => f.level === "error"), findings });
    },
    storeDocument: async (version) => wait({ document: byVersion(version).docs[version] }),
    storeUpdates: async () => wait(items.filter((x) => x.item.installed && x.item.update).map((x) => {
      const pin = x.item.installed!, next = x.item.update!.version;
      const before = new Map((x.ports[pin.version] ?? []).map((p) => [p.key, p]));
      return {
        file: pin.file, panel_ids: pin.panel_ids ?? [], pin, title: x.item.title, mapping: pin.mapping ?? {},
        latest: { id: next, seq: x.item.update!.seq ?? 0, label: x.item.update!.label, changelog: x.item.versions.find((v) => v.id === next)?.changelog ?? null },
        // New, or the same key with another domain or unit (store_ports.changed_ports).
        new_ports: (x.ports[next] ?? []).filter((p) => !before.has(p.key) || before.get(p.key)!.domain !== p.domain || before.get(p.key)!.unit !== p.unit).map((p) => p.key),
      };
    })),
    storeInstalled: async () => wait(items.filter((x) => x.item.installed).map((x) => x.item.installed!)),
    storeRemap: async ({ file, mapping }) => {
      const it = installedAs(file), pin = it.item.installed!;
      const ports = it.ports[pin.version] ?? [];
      const findings = checkMapping(opts.hass?.(), ports, mapping);
      if (findings.some((f) => f.level === "error")) throw new ApiError("mapping_invalid", "mapping_invalid");
      pin.mapping = { ...mapping };
      return wait({ file, findings, unmapped: ports.filter((p) => !mapping[p.key]).map((p) => p.key) });
    },
    storeRemove: async (file) => {
      const it = installedAs(file);
      const panels = it.item.installed!.panel_ids ?? [];
      it.item.installed = null;
      it.item.update = null;
      return wait({ removed: [file, file.replace(/\.json$/, ".yaml")], panels, kept: [] });
    },
    storeShares: async () => {
      if (opts.account === false) throw new ApiError("no_account", "no_account");
      return wait({ items: shares, more: false });
    },
    storeUnlist: async (id) => {
      const s = shares.find((x) => x.id === id);
      if (!s) throw new ApiError("not_found", "not_found");
      s.visibility = "private";
      s.share_url = null;
      await wait(null);
    },
    storeOpenShare: async (url) => {
      const token = /\/s\/([A-Za-z0-9_-]{16,64})\/?$/.exec(url.trim())?.[1] ?? (/^[A-Za-z0-9_-]{16,64}$/.test(url.trim()) ? url.trim() : null);
      if (!token) throw new ApiError("bad_link", "bad_link");
      const id = opts.share?.[token];
      if (!id) throw new ApiError("not_found", "not_found");
      return wait({ ...row(find(id)), share: token } as StoreItem);
    },
    storePicks: async () => {
      const p = opts.picks;
      const of = (id: string) => ({ ...row(find(id)), used_here: !!find(id).used });
      return wait({ pick: p?.pick ? of(p.pick) : null, current: !!p?.current, starters: (p?.starters ?? []).map(of), absent: !p });
    },
    storeCounting: async (change) => {
      Object.assign(counting, change);
      return wait({ ...counting, available: opts.account !== false });
    },
    storeMake: async ({ item, version, panelId, name, mapping = {} }) => {
      const it = find(item);
      const file = `${name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "store"}.lumi.json`;
      it.used = true;
      const entry_id = `copy-${published.length + 1}`;
      opts.addEntry?.({ id: entry_id, time: new Date().toISOString(), link: entry_id, board: null, errors: 0, warnings: 0, touch_errors: null, findings: [], pictures: 0, caught_up: false, source: { item, version, copy: entry_id }, document: it.docs[version], state: {} });
      return wait({ file, panel_id: panelId ?? null, pin: null, replaced: false, shown: !!panelId, online: !!panelId && opts.online !== false, problem: null, entry_id, unmapped: (it.ports[version] ?? []).filter((p) => !mapping[p.key]).map((p) => p.key) });
    },
    storeInstall: async ({ item, version, panelId, name, mapping = {} }) => {
      const it = find(item);
      const ports = it.ports[version] ?? [];
      const findings = checkMapping(opts.hass?.(), ports, mapping);
      if (findings.some((f) => f.level === "error")) throw new ApiError(findings.find((f) => f.level === "error")!.code, "refused");
      const file = `${name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "store"}.lumi.json`;
      const pin = { item, version, sha256: "b".repeat(64), label: it.item.versions.find((v) => v.id === version)?.label, seq: it.item.versions.find((v) => v.id === version)?.seq };
      it.item.installed = { ...pin, file, mapping: { ...mapping }, panel_ids: [panelId] };
      if (it.item.update?.version === version) it.item.update = null;
      it.used = true;
      return wait({ file, sidecar: file.replace(".json", ".yaml"), folder: "lumilang/screens", panel_id: panelId, pin, replaced: false, shown: true, online: opts.online !== false, problem: null, findings, unmapped: ports.filter((p) => !mapping[p.key]).map((p) => p.key) });
    },
    assistEntry: async (id) => wait(entry(id)),
    assistCheck: async ({ document }) => {
      const errors: { path: string; message: string }[] = [];
      if (!document || typeof document !== "object") errors.push({ path: "$", message: "not an object" });
      else {
        if ((document as any).lumilang !== 1) errors.push({ path: "$.lumilang", message: "must be 1" });
        if (!(document as any).root) errors.push({ path: "$.root", message: "required" });
      }
      return wait({ errors, findings: [] });
    },
    assistSave: async ({ entry_id, document, state }) => {
      const e = entry(entry_id);
      const id = Math.random().toString(36).slice(2, 10);
      opts.addEntry?.({ ...clone(e), id, time: new Date().toISOString(), document, state: state ?? e.state, edited: true, version: id, base_version: e.version ?? e.id, pictures: 0, caught_up: true, findings: [], errors: 0, warnings: 0 });
      return wait(id);
    },
    sharePreview: async (source, ports) => wait(preview(entryOf(source), ports)),
    shareWorksWith: async (ask) => wait("domains" in ask || !("source" in ask) ? ((ask.domains as string[] | undefined) ?? ["hue", "tasmota"]).map((d) => ({ domain: d, name: d.charAt(0).toUpperCase() + d.slice(1), custom: false })) : [{ domain: "hue", name: "Philips Hue", custom: false }]),
    sharePhoto: async () => wait(Math.random().toString(16).slice(2)),
    dropSharePhoto: async () => wait(undefined),
    // Confirmed on the store's page as soon as it is asked about: the mock has no page to press on.
    shareResult: async (id) => wait({ status: "approved", share_url: `https://store.example/s/${id}` }),
    sharing: async () => wait("open"),
    sharePublish: async (input) => {
      if (opts.account === false) throw new ApiError("no_account", "no_account");
      const p = preview(entryOf(input.source), input.ports);
      if (p.leaks.length) throw new ApiError("leak", p.leaks[0].path);
      const e = entry(entryOf(input.source));
      const known = lineage.get(e.link) ?? { item: `20000000-0000-4000-8000-${String(lineage.size + 1).padStart(12, "0")}`, seq: 0 };
      known.seq += 1;
      lineage.set(e.link, known);
      published.push({ ...input, files: p });
      const version = `30000000-0000-4000-8000-${String(published.length).padStart(12, "0")}`;
      return wait({ item_id: known.item, version_id: version, seq: known.seq, created: known.seq === 1,
        submission: { id: `s${published.length}`, status: "pending", approve_url: `https://store.example/approve/${version}` } });
    },
  };
}
