/* The slice of HA's frontend `hass` object the editor reads. */
import { useEffect, useState } from "preact/hooks";

export interface HassEntityState {
  entity_id: string;
  state: string;
  attributes: Record<string, any>;
  last_changed?: string;
}

export interface HassEntityEntry {
  entity_id: string;
  name?: string | null;
  icon?: string | null;
  device_id?: string | null;
  area_id?: string | null;
  hidden?: boolean;
  entity_category?: string | null;
  translation_key?: string | null;
  /** The decimals Home Assistant shows of it, where it or a person set them. */
  display_precision?: number | null;
  /** The integration that made it. */
  platform?: string;
}

export interface HassConnection {
  subscribeMessage<T>(cb: (msg: T) => void, msg: Record<string, unknown>, opts?: { resubscribe?: boolean }): Promise<() => Promise<void>>;
}

export interface Hass {
  states: Record<string, HassEntityState>;
  entities?: Record<string, HassEntityEntry>;
  devices?: Record<string, { id: string; area_id?: string | null; name?: string | null; name_by_user?: string | null }>;
  areas?: Record<string, { area_id: string; name: string; icon?: string | null }>;
  language?: string;
  /** HA's profile: its language, and its time format ("language" follows the language, "system" the browser's, else 12 or 24). */
  locale?: { language?: string; time_format?: "language" | "system" | "12" | "24" | string };
  themes?: { darkMode?: boolean };
  user?: { id?: string; is_admin?: boolean };
  connection: HassConnection;
  callWS<T>(msg: Record<string, unknown>): Promise<T>;
  /** A request to Home Assistant with the person's own sign-in. */
  fetchWithAuth?(path: string, init?: RequestInit): Promise<Response>;
  callService?(domain: string, service: string, data?: Record<string, unknown>): Promise<unknown>;
  /** The state as HA words it in the person's language (a select's option, translated). */
  formatEntityState?(state: HassEntityState, value?: string): string;
  /** HA's: loads a category of an integration's translations, resolving to `localize` that includes them. */
  loadBackendTranslation?(category: string, integration?: string): Promise<(key: string, vars?: Record<string, unknown>) => string>;
}

/** The devices LumiLang's panels are: those carrying an entity of its own. */
const panelDevices = new WeakMap<object, Set<string>>();

/** A panel's own entity (its buttons, its status): LumiLang's, or on a panel's device. Never a tile candidate;
 * spec.py's `ours` says the same for the integration. */
export function ours(hass: Hass, entityId: string): boolean {
  const entities = hass.entities ?? {}, e = entities[entityId];
  if (!e) return false;
  if (e.platform === "lumilang") return true;
  let devices = panelDevices.get(entities);
  if (!devices) panelDevices.set(entities, (devices = new Set(Object.values(entities).filter((x) => x.platform === "lumilang" && x.device_id).map((x) => x.device_id!))));
  return !!e.device_id && devices.has(e.device_id);
}

/** A domain as Home Assistant names it ("binary_sensor" → "Binary sensor"): its integration title once loaded. */
export function useDomainTitles(hass: Hass, domains: string[]): (domain: string) => string {
  const [loc, setLoc] = useState<((key: string) => string) | null>(null);
  const key = domains.join(",");
  useEffect(() => {
    let on = true;
    if (domains.length) hass?.loadBackendTranslation?.("title", domains as any).then((f) => on && setLoc(() => f)).catch(() => {});
    return () => { on = false; };
  }, [key]);
  return (d) => (loc && loc(`component.${d}.title`)) || (d.charAt(0).toUpperCase() + d.slice(1)).replace(/_/g, " ");
}

export function friendlyName(hass: Hass, entityId: string): string {
  return hass.states[entityId]?.attributes?.friendly_name ?? hass.entities?.[entityId]?.name ?? entityId.split(".")[1].replace(/_/g, " ");
}

export function areaOf(hass: Hass, entityId: string): string | null {
  const e = hass.entities?.[entityId];
  if (!e) return null;
  if (e.area_id) return e.area_id;
  const d = e.device_id ? hass.devices?.[e.device_id] : undefined;
  return d?.area_id ?? null;
}

/** The room an entity is in, by the name the person gave it. */
export function roomOf(hass: Hass, entityId: string): string {
  const id = areaOf(hass, entityId);
  return (id && hass.areas?.[id]?.name) || "";
}

/** A time (and with `date`, the day) as Home Assistant shows it to this person: in their language, 24 h or 12 h as
 * their profile says (German is 24 h), never in the browser's own locale. */
export function formatTime(hass: Pick<Hass, "locale" | "language"> | undefined, at: Date | number | string, opts: { date?: boolean; seconds?: boolean } = {}): string {
  const lang = hass?.locale?.language ?? hass?.language ?? undefined;
  const tf = hass?.locale?.time_format;
  const hour12 = tf === "12" ? true : tf === "24" ? false : tf === "system" ? new Intl.DateTimeFormat([], { hour: "numeric" }).resolvedOptions().hour12 : undefined;
  const d = at instanceof Date ? at : new Date(at);
  try {
    return d.toLocaleString(lang, { hour: "2-digit", minute: "2-digit", ...(opts.seconds ? { second: "2-digit" } : {}), ...(opts.date ? { day: "numeric", month: "short" } : {}), ...(hour12 === undefined ? {} : { hour12 }) });
  } catch {
    return d.toLocaleString(undefined, { hour: "2-digit", minute: "2-digit" }); // a language the browser doesn't know
  }
}
