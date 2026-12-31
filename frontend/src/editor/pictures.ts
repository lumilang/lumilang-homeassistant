/* The pictures of `image` nodes whose `src` is a link (HA-170, the firmware's WEB-133): which are asked for is picture_links.js. */
import { CAMERA, pictureGate } from "../../../custom_components/lumilang/frontend/picture_links.js";
import type { Key, T } from "../i18n";

const gate = pictureGate();

/** The fetcher of a glass where a screen is only looked at (a theme's, an assistant's): Home Assistant's cameras and nothing else. */
export async function lookFetch(url: string, init?: RequestInit): Promise<Response> {
  if (!CAMERA.test(new URL(url, location.href).pathname)) throw new TypeError("no linked picture where a screen is only looked at");
  return gate.fetch(url, init);
}

/** The fetcher of the hidden renderer that draws previews and the picture an AI is asked to look at (editor/looks.ts): nothing.
 * No camera or player is ever in those (HA-170, HA-257), and a design that is only looked at asks no address. */
export async function previewFetch(_url: string, _init?: RequestInit): Promise<Response> {
  throw new TypeError("nothing is fetched for a preview");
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
const REASONS: Record<string, string> = { "source timed out": "timed_out", "source unreachable": "unreachable", "not an image": "not_image", "too large": "too_large", "too many pixels": "too_many", truncated: "truncated", "no address": "no_address", "too many links": "too_many_links", "no new picture": "stale" };
const reasonWords = (reason: string, t: T) => (REASONS[reason] || !reason ? t(`picture.reason.${REASONS[reason] ?? "unknown"}` as Key) : /[.!?]$/.test(reason) ? reason : `${reason}.`);

const CODES = ["source", "refused", "ended", "unreachable", "insecure", "format", "address", "many", "panel"];

/** Why Home Assistant gives no picture of the camera `who`, or no link to one: one sentence. */
export const missingWords = (reason: string, t: T, who?: string): string =>
  pictureWords({ slot: -1, state: "failed", code: reason === "no address" || reason === "too many links" ? "refused" : "source", reason }, t, who);

/** A failed picture in words: its code's text, with the reason the source gave where the text asks for it. */
export function pictureWords(f: PictureState, t: T, who = t("picture.who")): string {
  const code = CODES.includes(f.code ?? "") ? f.code : "source";
  return t(`picture.fault.${code}` as Key, { who, reason: reasonWords(f.reason ?? "", t) });
}
