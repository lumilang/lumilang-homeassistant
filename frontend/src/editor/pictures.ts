/**
 * The pictures the renderer's page fetches for `image` nodes whose `src` is a link (HA-170, the firmware's WEB-133).
 * A link is Home Assistant's own address for a panel; the browser fetches it through the address the page was loaded
 * from, which it reaches and does not refuse as mixed content (a panel's address may be neither). Any other link is
 * the page's fetch as it is.
 */
import type { Key, T } from "../i18n";

export const CAMERA_LINK = /\/api\/lumilang\/camera\/[\w-]+$/;

export function pictureFetch(url: string, init?: RequestInit): Promise<Response> {
  try {
    const u = new URL(url, location.href);
    if (CAMERA_LINK.test(u.pathname)) return fetch(`${location.origin}${u.pathname}${u.search}`, init);
  } catch { /* not a link: the page's fetch says so */ }
  return fetch(url, init);
}

/** What the renderer says of a link image on the glass (panel.js `onPictures`). */
export interface PictureState { slot: number; state: "ok" | "waiting" | "failed"; code?: string; reason?: string }

/** The pictures that failed, one finding each: the editor's "No issues" never stands beside a picture that is not there. */
export function pictureFaults(list: PictureState[]): PictureState[] {
  return list.filter((p) => p.state === "failed");
}

const CODES = ["source", "refused", "ended", "unreachable", "insecure", "format", "address", "many", "panel"];

/** A failed picture in words: its code's text, with the reason the source gave where the text asks for it. */
export function pictureWords(f: PictureState, t: T): string {
  const code = CODES.includes(f.code ?? "") ? f.code : "source";
  return t(`picture.fault.${code}` as Key, { reason: f.reason ?? "" });
}
