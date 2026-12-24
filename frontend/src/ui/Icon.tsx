import { useEffect, useRef } from "preact/hooks";
import type { Hass, HassEntityState } from "../hass";
import { domainOf } from "../model/tiles";
import { PATHS } from "./paths";

/** One of the editor's own icons, drawn inline so it never waits for HA's icon sets. */
export function Icon({ name, size, label }: { name: string; size?: number; label?: string }) {
  return (
    <svg class="i" viewBox="0 0 24 24" style={size ? { width: size, height: size } : undefined} aria-hidden={label ? undefined : "true"} role={label ? "img" : undefined} aria-label={label}>
      <path d={PATHS[name] ?? PATHS["information-outline"]} />
    </svg>
  );
}

const DOMAIN_ICON: Record<string, string> = {
  light: "lightbulb", switch: "toggle-switch-outline", input_boolean: "toggle-switch-outline", fan: "fan", climate: "thermostat",
  cover: "window-shutter", lock: "lock", media_player: "speaker", script: "script-text-outline", scene: "palette",
  alarm_control_panel: "shield-home", sensor: "thermometer", binary_sensor: "motion-sensor", weather: "weather-partly-cloudy",
  vacuum: "robot-vacuum", person: "account", automation: "flash", button: "gesture-tap", input_button: "gesture-tap",
};

const defined = (tag: string) => typeof customElements !== "undefined" && !!customElements.get(tag);

/**
 * An entity's icon as HA draws it (ha-state-icon: its own icon, else its domain's for its state), or ours outside HA.
 * `icon` overrides it (the tile's own icon).
 */
export function EntityIcon({ hass, entityId, icon }: { hass?: Hass; entityId?: string; icon?: string }) {
  const st: HassEntityState | undefined = entityId ? hass?.states[entityId] : undefined;
  const own = icon || hass?.entities?.[entityId ?? ""]?.icon || st?.attributes?.icon;
  const useHa = !!((own?.startsWith("mdi:") && defined("ha-icon")) || (!own && st && hass && defined("ha-state-icon")));
  if (!useHa) {
    const fallback = own?.startsWith("mdi:") && PATHS[own.slice(4)] ? own.slice(4) : DOMAIN_ICON[entityId ? domainOf(entityId) : ""] ?? "information-outline";
    return <Icon name={fallback} />;
  }
  return <HaIcon hass={hass} st={st} icon={own} />;
}

/** HA's own icon element in a host of its own, so Preact never renders into what the element owns. */
function HaIcon({ hass, st, icon }: { hass?: Hass; st?: HassEntityState; icon?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const host = ref.current;
    if (!host) return;
    const tag = icon?.startsWith("mdi:") ? "ha-icon" : "ha-state-icon";
    let el = host.firstElementChild as any;
    if (!el || el.localName !== tag) {
      el = document.createElement(tag);
      host.replaceChildren(el);
    }
    if (tag === "ha-icon") el.icon = icon;
    else {
      el.hass = hass;
      el.stateObj = st;
    }
  }, [icon, st, hass]);
  return <span ref={ref} style={{ display: "contents" }} />;
}
