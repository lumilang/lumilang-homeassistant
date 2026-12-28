/* The format's words grouped by the role a checker or an editor gives them;
 * every word is names.json's, which test_lumilangcheck.mjs holds. @req FMT-4 @req WEB-12 */

/** The device classes a `when` patch is keyed by. */
export const DEVICE_CLASSES = ["round", "compact", "regular", "wide", "portrait", "landscape"];

/** Keys that size or place a node, which a class or a `when` patch carries into layout. */
export const LAYOUT_KEYS = [
  "width", "height", "min-width", "min-height", "max-width", "max-height", "grow", "span",
  "gap", "align", "justify", "wrap", "columns",
  "max-lines", "text-align", "text-overflow", "reserve", "scroll", "scroll-snap",
  "margin", "margin-top", "margin-right", "margin-bottom", "margin-left",
];

/** Keys that say what a touch does. */
export const EVENT_KEYS = ["on", "tap", "hold", "change", "dismiss", "swipe", "emit", "nav", "set"];

export const ARC_KEYS = ["arc-color", "track-color", "arc-width", "from", "to", "arc-knob", "arc-mode"];
export const LINE_KEYS = ["stroke-color", "stroke-width", "fill-color"];
