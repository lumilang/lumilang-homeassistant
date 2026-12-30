/* icons.py: which glyph or `mdi:` icon an entity gets, and the text face. */
import { D } from "./data";
import { get, has } from "./py";

const I = D.icons;
const NOT_FACE = new RegExp(`[^${I.FACE}]`, "gu");

export const glyph = (name: string): string => String.fromCodePoint(get(I.GLYPHS, name) ?? I.GLYPHS.info);

export function pick(icon: string | null | undefined, domain: string, deviceClass?: string | null): string {
  if (icon) {
    let name = icon.replace(/^mdi:/, "").replace(/^ph:/, "");
    name = get(I.MDI, name, name)!;
    if (has(I.GLYPHS, name)) return glyph(name);
  }
  if (deviceClass && has(I.DEVICE_CLASS_ICON, deviceClass)) return glyph(I.DEVICE_CLASS_ICON[deviceClass]);
  return glyph(get(I.DOMAIN_ICON, domain, "info")!);
}

/** An outline this editor was not sent: the integration compiles the design. @req HA-280 */
export class NoOutline extends Error {}

/** icons.py `mdi_name`: an icon's Material Design name, bare; any other set's keeps its prefix. */
export const mdiName = (icon: string | null | undefined): string => (icon || "").replace(/^(?:mdi|hass|hassio|hademo):/, "");

const SUBSET = new Set<string>(I.MDI_SUBSET);

export function pickMdi(icon: string | null | undefined, domain: string, deviceClass?: string | null, outlines?: Record<string, string>): string {
  let name = mdiName(icon);
  if (outlines && has(outlines, name)) return `mdi:${name}`;
  if (outlines && /^[a-z0-9-]+$/.test(name) && !SUBSET.has(name)) throw new NoOutline(name);
  if (name.startsWith("ph:")) name = get(I.PH_MDI, name.slice(3), name)!;
  name = get(I.MDI_NEAR, name, name)!; // a name the panel lacks: the built-in drawing the same glyph
  if (SUBSET.has(name)) return `mdi:${name}`;
  if (deviceClass && has(I.DEVICE_CLASS_MDI, deviceClass)) return `mdi:${I.DEVICE_CLASS_MDI[deviceClass]}`;
  return `mdi:${get(I.DOMAIN_MDI, domain, "information-outline")}`;
}

export const mdiCapable = (caps: Set<string>): boolean => caps.has("mdi") && caps.has("tint_state");

/** `text` without the characters the text face lacks. */
const GAP_LEFT = new RegExp(I.GAP_LEFT, "gu");
// icons.py `face`: without the characters the text face lacks, nor the spaces they leave.
// A subscript or superscript digit is the plain digit (models write CO₂): dropped, a gas would read "CO".
const DIGIT = /[\u2070\u2074-\u2079\u2080-\u2089]/gu;
const plainDigit = (c: string): string => String((c.codePointAt(0)! >= 0x2080 ? c.codePointAt(0)! - 0x2080 : c === "\u2070" ? 0 : c.codePointAt(0)! - 0x2070));
export const face = (text: string): string => text.replace(DIGIT, plainDigit).replace(NOT_FACE, "").replace(GAP_LEFT, "").trim();
