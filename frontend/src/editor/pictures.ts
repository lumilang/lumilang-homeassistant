/* The pictures of `image` nodes whose `src` is a link (HA-170, the firmware's WEB-133): which are asked for is picture_links.js. */
import { isIcon, pictureGate } from "../../../custom_components/lumilang/frontend/picture_links.js";
import type { Key, T } from "../i18n";

/** The fetcher of a glass with no key to press (a theme's, an assistant's screen opened for a look): a link into the home is not asked. */
export const pictureFetch: (url: string, init?: RequestInit) => Promise<Response> = pictureGate().fetch;

/** The fetcher of the hidden renderer that draws previews and the picture an AI is asked to look at (editor/looks.ts): its
 * icons, and no linked picture at all. No camera or player is ever in those (HA-170, HA-257), and a design that is only looked at asks no other address. */
export async function previewFetch(url: string, init?: RequestInit): Promise<Response> {
  if (!isIcon(new URL(url, location.href))) throw new TypeError("no linked picture in a preview");
  return pictureFetch(url, init);
}

/** What the renderer says of a link image on the glass (panel.js `onPictures`). */
export interface PictureState { slot: number; state: "ok" | "waiting" | "failed"; code?: string; reason?: string }

/** The pictures that failed, one finding each: the editor's "No issues" never stands beside a picture that is not there. */
export function pictureFaults(list: PictureState[]): PictureState[] {
  return list.filter((p) => p.state === "failed");
}

/** What the glass says beyond what is said by name: Home Assistant names each camera that gives no picture (usePictures.ts)
 * and the checks each offline one, `named` in all, so as many of the glass's nameless ones are theirs. Try it draws by links
 * of its own, and there the glass may know first. What went wrong on this side (blocked, too many) always stays. */
export function unnamed(faults: PictureState[], named: number): PictureState[] {
  return faults.filter((f) => f.code !== "source" || named-- <= 0);
}

// The camera feed's own words (camera_feed.py Slot.error), in the person's.
const REASONS: Record<string, string> = { "source timed out": "timed_out", "source unreachable": "unreachable", "not an image": "not_image", "too large": "too_large", "too many pixels": "too_many", truncated: "truncated", "no address": "no_address", "too many links": "too_many_links" };
const reasonWords = (reason: string, t: T) => (REASONS[reason] ? t(`picture.reason.${REASONS[reason]}` as Key) : reason);

const CODES = ["source", "refused", "ended", "unreachable", "insecure", "format", "address", "many", "panel"];

/** Why Home Assistant gives no picture of a camera, or no link to one, in words. */
export const missingWords = (reason: string, t: T): string =>
  pictureWords({ slot: -1, state: "failed", code: reason === "no address" || reason === "too many links" ? "refused" : "source", reason }, t);

/** A failed picture in words: its code's text, with the reason the source gave where the text asks for it. */
export function pictureWords(f: PictureState, t: T): string {
  const code = CODES.includes(f.code ?? "") ? f.code : "source";
  return t(`picture.fault.${code}` as Key, { reason: reasonWords(f.reason ?? "", t) });
}
