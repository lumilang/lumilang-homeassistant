/**
 * The pictures the renderer's page fetches for `image` nodes whose `src` is a link (HA-170, the firmware's WEB-133).
 * A link is Home Assistant's own address for a panel; the browser fetches it through the address the page was loaded
 * from, which it reaches and does not refuse as mixed content (a panel's address may be neither). Any other link is
 * the page's fetch as it is, but never one to the person's own machine or a link-local address: the renderer leaves that
 * to a fetcher it is given, and a document can come from elsewhere. (card.js `pictureFetch` is the same rule.)
 */
import type { Key, T } from "../i18n";

export const CAMERA_LINK = /\/api\/lumilang\/camera\/[\w-]+$/;
const OWN_MACHINE = /^(localhost|.*\.localhost|0\..*|127\..*|169\.254\..*|\[.*\])\.?$/i;

export function pictureFetch(url: string, init?: RequestInit): Promise<Response> {
  let u: URL;
  try { u = new URL(url, location.href); } catch { return fetch(url, init); } // not a link: the page's fetch says so
  if (CAMERA_LINK.test(u.pathname)) return fetch(`${location.origin}${u.pathname}${u.search}`, init);
  if (u.origin !== location.origin && OWN_MACHINE.test(u.hostname)) return Promise.reject(new TypeError("not a link this page asks"));
  return fetch(url, init);
}

/** The fetcher of the hidden renderer that draws previews and the picture an AI is asked to look at (editor/looks.ts):
 * no camera's or player's picture is ever in those, whatever link a document holds (HA-170, HA-257). */
export function previewFetch(url: string, init?: RequestInit): Promise<Response> {
  let camera = false;
  try { camera = CAMERA_LINK.test(new URL(url, location.href).pathname); } catch { /* not a link */ }
  return camera ? Promise.reject(new TypeError("no camera in a preview")) : pictureFetch(url, init);
}

/** What the renderer says of a link image on the glass (panel.js `onPictures`). */
export interface PictureState { slot: number; state: "ok" | "waiting" | "failed"; code?: string; reason?: string }

/** The pictures that failed, one finding each: the editor's "No issues" never stands beside a picture that is not there. */
export function pictureFaults(list: PictureState[]): PictureState[] {
  return list.filter((p) => p.state === "failed");
}

/** The faults the checks do not explain already: for each of the `offline` cameras of the page (the list calls them
 * unavailable or missing) one picture that could not be reached. A picture that failed for another reason always stays. */
export function unexplained(faults: PictureState[], offline: number): PictureState[] {
  return faults.filter((f) => f.reason !== "source unreachable" || offline-- <= 0);
}

// The camera feed's own words (camera_feed.py Slot.error), in the person's.
const REASONS: Record<string, string> = { "source timed out": "timed_out", "source unreachable": "unreachable", "not an image": "not_image", "too large": "too_large", "too many pixels": "too_many", truncated: "truncated" };
const reasonWords = (reason: string, t: T) => (REASONS[reason] ? t(`picture.reason.${REASONS[reason]}` as Key) : reason);

const CODES = ["source", "refused", "ended", "unreachable", "insecure", "format", "address", "many", "panel"];

/** A failed picture in words: its code's text, with the reason the source gave where the text asks for it. */
export function pictureWords(f: PictureState, t: T): string {
  const code = CODES.includes(f.code ?? "") ? f.code : "source";
  return t(`picture.fault.${code}` as Key, { reason: reasonWords(f.reason ?? "", t) });
}
