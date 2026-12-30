/* The picture an AI is asked to look at (@req HA-257): the drawn screen as the panel shows it, drawn by the editor's own
 * hidden renderer at twice its size, with a strip under the glass that carries four letters the server chose. The AI
 * echoes them, which shows it read this picture and not a guess. Nothing leaves here but the PNG, and only when the
 * integration asked for it for a drawing the person asked to have looked at. */
import type { Api, Board, Design, Header, Page } from "../api/types";
import { drawOnBoard } from "../setup/Snapshots";

/** px under the glass, as `draft_look.STRIP_PX`. */
export const STRIP = 40;

/** The page drawn whole on `board`'s glass at twice its size, the code under it, as base64 PNG; null where nothing can be drawn. */
export async function pictureOf(api: Api, board: Board, page: Page, code: string, wears: { theme?: string; look?: string; header?: Header } = {}): Promise<string | null> {
  const design = { id: "look", name: "", board: board.id, rev: 0, pages: [page], ...(wears.theme ? { theme: wears.theme } : {}), ...(wears.look ? { look: wears.look } : {}), ...(wears.header ? { header: wears.header } : {}) } as Design;
  const shot = await drawOnBoard(api, board, async () => (await api.compile(design, board.id, { page: 0, preview: true })).screen ?? null, { gone: false });
  if (!shot?.bitmap || typeof OffscreenCanvas === "undefined") return null;
  const w = board.w * 2, h = board.h * 2;
  const canvas = new OffscreenCanvas(w, h + STRIP), ctx = canvas.getContext("2d");
  if (!ctx) return null;
  ctx.imageSmoothingEnabled = false;
  ctx.fillStyle = "white";
  ctx.fillRect(0, h, w, STRIP);
  ctx.drawImage(shot.bitmap, 0, 0, w, h);
  ctx.fillStyle = "black";
  ctx.font = "bold 28px monospace";
  ctx.textBaseline = "middle";
  ctx.fillText(code.split("").join(" "), 12, h + STRIP / 2);
  const blob = await canvas.convertToBlob({ type: "image/png" });
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}
