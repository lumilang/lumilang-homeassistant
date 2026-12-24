/* A demo home for the setup's layout and style cards where Home Assistant has too few devices to fill them (every
 * layout preview is populated, 2026-10-05); only ever drawn, never added to a design. */
import type { EnergySetup } from "../compile/energy";
import type { HassEntityState } from "../hass";
import type { T } from "../i18n";

/** What the promoted designs are drawn with where Home Assistant has no entity of their domain. */
export function demoFeatured(t: T): Record<string, HassEntityState> {
  const st = (entity_id: string, state: string, attributes: Record<string, unknown>): [string, HassEntityState] =>
    [entity_id, { entity_id, state, attributes } as HassEntityState];
  return Object.fromEntries([
    st("weather.demo_home", "partlycloudy", { friendly_name: t("setup.demo.weather"), temperature: 18, temperature_unit: "°C", humidity: 64, wind_speed: 12, wind_speed_unit: "km/h" }),
    st("alarm_control_panel.demo_home", "armed_home", { friendly_name: t("setup.demo.alarm"), changed_by: "Anna", supported_features: 63 }),
  ]);
}

/** The demo home's Energy: sensors of the power flows (W; grid and battery are negative while exporting and charging). */
export const demoSetup = (t: T): EnergySetup => ({ solar: ["sensor.demo_solar_power"], grid: ["sensor.demo_grid_power"], battery: ["sensor.demo_battery_power"], devices: [["sensor.demo_oven_power", t("setup.demo.oven")], ["sensor.demo_fridge_power", t("setup.demo.fridge")]] });

export function demoEnergy(t: T): Record<string, HassEntityState> {
  const st = (entity_id: string, state: string, friendly_name: string): [string, HassEntityState] =>
    [entity_id, { entity_id, state, attributes: { friendly_name, unit_of_measurement: "W", device_class: "power" } } as HassEntityState];
  return Object.fromEntries([
    st("sensor.demo_solar_power", "3400", "Solar"), st("sensor.demo_grid_power", "-400", "Grid"), st("sensor.demo_battery_power", "-200", "Battery"),
    st("sensor.demo_oven_power", "1400", t("setup.demo.oven")), st("sensor.demo_fridge_power", "120", t("setup.demo.fridge")),
  ]);
}

export function demoStates(t: T): Record<string, HassEntityState> {
  const st = (entity_id: string, state: string, attributes: Record<string, unknown>): [string, HassEntityState] =>
    [entity_id, { entity_id, state, attributes } as HassEntityState];
  return Object.fromEntries([
    st("light.demo_ceiling", "on", { friendly_name: t("setup.demo.ceiling"), brightness: 204, supported_color_modes: ["brightness"], color_mode: "brightness" }),
    st("switch.demo_coffee", "off", { friendly_name: t("setup.demo.coffee") }),
    st("climate.demo_heating", "heat", { friendly_name: t("setup.demo.heating"), temperature: 21, current_temperature: 20.5, min_temp: 7, max_temp: 30, hvac_modes: ["off", "heat"] }),
    st("cover.demo_blind", "open", { friendly_name: t("setup.demo.blind"), current_position: 70, supported_features: 15 }),
    st("media_player.demo_tv", "playing", { friendly_name: t("setup.demo.tv"), media_title: "Night Drive", volume_level: 0.4, supported_features: 21437 }),
    st("sensor.demo_temperature", "21.4", { friendly_name: t("setup.demo.temperature"), unit_of_measurement: "°C", device_class: "temperature" }),
  ]);
}
