/* What runs or switches is picked by itself only on one strong match (HA-30, HA-76). */
import { cleanup, screen } from "@testing-library/preact";
import { afterEach, expect, it } from "vitest";
import { FALLBACK_BOARDS } from "../src/model/boards";
import { AdoptSheet } from "../src/store/AdoptSheet";
import { KITCHEN, mountWith } from "./storeHelpers";

afterEach(cleanup);

it("picks the first suggestion for what only shows or lights, never for what runs or switches", async () => {
  const domains = ["light", "sensor", "script", "automation", "switch", "input_boolean", "scene", "button", "valve", "update", "fan", "humidifier"];
  const port = (domain: string, more: object = {}) => ({ key: `${domain}_1`, name_hint: domain, direction: "in", domain, required: true, safety: false, sample: null,
    candidates: [{ entity_id: `${domain}.a`, name: "A", area: null, state: "on", unit: null, score: 2, why: ["domain", "name"] }], ...more });
  const ports: any = { source: "design", ports: [...domains.map((d) => port(d)), { ...port("switch", { auto: "switch.a" }), key: "switch_2" }] };
  mountWith(<AdoptSheet item={{ id: "i", version: "v", title: "Hall", summary: "", boards: [], tags: [], licensed: true } as any} mode="adopt" panels={[KITCHEN]} board={Object.values(FALLBACK_BOARDS)[0] as any} onClose={() => {}} onDone={() => {}} />, { api: { storePorts: async () => ports } as any });
  await screen.findByRole("group", { name: "light" });
  const picked = [...document.querySelectorAll(".port-row")].filter((r) => r.querySelector("button[aria-pressed=true]")).map((r) => r.getAttribute("data-port"));
  expect(picked).toEqual(["light_1", "sensor_1", "switch_2"]);
});

it("names the device in the call of a step, not its slot", async () => {
  const ports: any = { source: "design", ports: [{ key: "script_1", name_hint: "Script", direction: "in", domain: "script", required: true, safety: false, sample: null, candidates: [] }],
    actions: [{ tile: "{{script_1}}", on: "data", call: "{{script_1}}", slots: [], reaches: [], data: '{"note": "hi"}' }] };
  mountWith(<AdoptSheet item={{ id: "i", version: "v", title: "Hall", summary: "", boards: [], tags: [], licensed: true } as any} mode="adopt" panels={[KITCHEN]} board={Object.values(FALLBACK_BOARDS)[0] as any} onClose={() => {}} onDone={() => {}} />, { api: { storePorts: async () => ports } as any });
  await screen.findByText("What its buttons do");
  expect(document.querySelector(".adopt-actions li")!.textContent).toBe('Script Script {"note": "hi"}');
});
