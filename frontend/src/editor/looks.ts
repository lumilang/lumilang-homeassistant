/* The picture an AI is asked to look at (@req HA-257): the drawn screen as the panel shows it, drawn by the editor's own
 * hidden renderer at twice its size, with a strip under the glass that carries four letters the server chose. The AI
 * echoes them, which shows it read this picture and not a guess. Nothing leaves here but the PNG, and only when the
 * integration asked for it for a drawing the person asked to have looked at. */
import type { Api, Board, Design, Header, Page } from "../api/types";
import { faultsOf } from "../../../custom_components/lumilang/frontend/card.js";
import { drawOnBoard } from "../setup/Snapshots";

/** How the design wears its screens: a drawing is looked at as it will stand in it. */
export interface Wears { theme?: string; look?: string; header?: Header }
const drawn = (api: Api, board: Board, page: Page, wears: Wears, crop: "glass" | "measured", state?: Record<string, number>) => {
  const design = { id: "look", name: "", board: board.id, rev: 0, pages: [page], ...(wears.theme ? { theme: wears.theme } : {}), ...(wears.look ? { look: wears.look } : {}), ...(wears.header ? { header: wears.header } : {}) } as Design;
  return drawOnBoard(api, board, async () => {
    const screen = (await api.compile(design, board.id, { page: 0, preview: true })).screen ?? null;
    // The page a drawing opens on comes with the values, which the renderer reads over the state.
    return screen && state ? { ...screen, values: { ...screen.values, ...state } } : screen;
  }, { gone: false }, crop);
};

/** The pages of a drawing, as the integration found them: the key that chooses, its number for each, and how many there are. */
export interface Pages { key: string; values: number[]; total: number }

export interface Fault { say: string; texts: string[] }

/** What the drawn page does wrong on this glass (a text cut off or on another, a key past the edge or too small, nothing
 * to read), as the engine measured it: the sentences the AI is asked to mend, once. [] where it is good, or cannot be
 * drawn here. Of a drawing with `pages` each is measured, and a fault not on all of them says where it is.  @req HA-270 */
export async function faultsIn(api: Api, board: Board, page: Page, wears: Wears = {}, pages?: Pages): Promise<Fault[]> {
  const found: (Fault[] | null)[] = [];  // null: a page that could not be drawn, of which nothing is known
  for (const n of pages?.values ?? [null]) {
    const shot = await drawn(api, board, page, wears, "measured", pages && n !== null ? { [pages.key]: n } : undefined).catch(() => null);
    const d = shot?.density ?? 1, tree = (shot?.tree ?? []).map((n) => ({ ...n, x: n.x / d, y: n.y / d, w: n.w / d, h: n.h / d }));
    found.push(tree.length ? faultsOf(tree, board.w, board.h, Math.ceil((6.5 * board.dpi) / 25.4)) : null);
  }
  if (!pages) return found[0] ?? [];
  const same = (f: Fault) => JSON.stringify([f.say, f.texts]), measured = found.filter((on) => on !== null), everywhere = (measured[0] ?? []).filter((f) => measured.length > 1 && measured.every((on) => on.some((o) => same(o) === same(f))));
  const own = found.map((on, i) => (on ?? []).filter((f) => !everywhere.some((e) => same(e) === same(f))).map((f) => ({ ...f, say: `where ${pages.key} is ${pages.values[i]}: ${f.say}` })));
  // The worst of each page before the rest of the first: the integration takes twelve in all.
  return [...everywhere, ...own.flatMap((on) => on.slice(0, 1)), ...own.flatMap((on) => on.slice(1))].slice(0, 12);
}

/** px under the glass, and above each page of several, as `draft_look.STRIP_PX` and `NAME_PX`. */
export const STRIP = 40, NAME = 28;
/** The page drawn whole on `board`'s glass, the code under it, as base64 PNG: at twice its size, or, of a drawing with
 * `pages`, each of them at its real size, two beside each other, its name above it. Null where nothing can be drawn. */
export async function pictureOf(api: Api, board: Board, page: Page, code: string, wears: Wears = {}, pages?: Pages): Promise<string | null> {
  const shots = [];
  for (const n of pages?.values ?? [null]) {
    const shot = await drawn(api, board, page, wears, "glass", pages && n !== null ? { [pages.key]: n } : undefined);
    if (!shot?.bitmap || typeof OffscreenCanvas === "undefined") return null;
    shots.push(shot.bitmap);
  }
  const scale = pages ? 1 : 2, name = pages ? NAME : 0, w = board.w * scale, h = board.h * scale;
  const under = Math.ceil(shots.length / (pages ? 2 : 1)) * (h + name);
  const canvas = new OffscreenCanvas(board.w * 2, under + STRIP), ctx = canvas.getContext("2d");
  if (!ctx) return null;
  ctx.fillStyle = "white";
  ctx.fillRect(0, 0, board.w * 2, under + STRIP);
  ctx.fillStyle = "black";
  ctx.textBaseline = "middle";
  shots.forEach((bitmap, i) => {
    const x = (i % 2) * w, y = Math.floor(i / 2) * (h + name);
    ctx.imageSmoothingEnabled = bitmap.width > w;
    ctx.drawImage(bitmap, x, y + name, w, h);
    if (!pages) return;
    ctx.font = "bold 16px monospace";
    ctx.fillText(`Page ${i + 1} of ${pages.total} (${pages.key} = ${pages.values[i]})`, x + 6, y + name / 2, w - 12);
  });
  ctx.font = "bold 28px monospace";
  ctx.fillText(code.split("").join(" "), 12, under + STRIP / 2);
  const blob = await canvas.convertToBlob({ type: "image/png" });
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}
