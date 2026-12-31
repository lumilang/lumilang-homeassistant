/* What a design holds where the home has no device for a wish: a drawn tile that says so, reads nothing and does nothing,
 * until the person chooses a device for it.  @req HA-292 */
import type { Tile } from "../api/types";
import type { T } from "../i18n";

/** What an answer may say is missing (draft_missing.py `KINDS`), each with its symbol. */
const SYMBOL = { camera: "cctv", button: "gesture-tap-button", switch: "toggle-switch-outline", light: "lightbulb-outline", sensor: "gauge", device: "help-circle-outline" } as const;
export type Kind = keyof typeof SYMBOL;
const ID = /^choose_([a-z]+)$/;

export const kindOf = (v: unknown): Kind => (typeof v === "string" && Object.hasOwn(SYMBOL, v) ? (v as Kind) : "device");

/** The kind of device a placeholder waits for; null for every other tile. */
export function waitsFor(tile?: Tile): Kind | null {
  const found = tile?.tile === "lumilang" && typeof tile.node?.id === "string" ? ID.exec(tile.node.id) : null;
  return found && Object.hasOwn(SYMBOL, found[1]) ? (found[1] as Kind) : null;
}

export function placeholder(kind: Kind, name: string, t: T): Tile {
  const said = t("missing.pick", { kind }), large = kind === "camera";
  const texts = [
    ...(name ? [{ type: "label", text: name.replace(/[{}]/g, ""), "max-lines": 1, style: { font: "label", color: "fg" } }] : []),
    { type: "label", text: said, "max-lines": 2, style: { font: "caption", color: "muted" } },
  ];
  return {
    tile: "lumilang", size: large ? "2x1" : "1x1", ...(large ? { rows: 2 } : {}), ...(name ? { name } : {}),
    node: {
      type: large ? "col" : "row", id: `choose_${kind}`, width: "fill", height: "fill", align: "center", justify: large ? "center" : "start", gap: large ? 4 : 10, padding: large ? 4 : 10,
      style: { "border-width": 1, "border-color": "outline", "border-radius": "2mm" },
      children: [
        { type: "image", src: `mdi:${SYMBOL[kind]}`, alt: said, style: { color: "muted" } },
        ...(large ? texts : [{ type: "col", width: "fill", align: "start", children: texts }]),
      ],
    },
  };
}
