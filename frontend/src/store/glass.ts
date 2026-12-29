/* Which glass a store design's preview is drawn on (HA-164): one it was made for, never just the home's first panel.
 * The store names a design's boards by glass size ("400x300"); a design with a `colour` tag is drawn in colour. */
import type { Board, StoreEntry } from "../api/types";
import { isPaper } from "../editor/paper";
import { boardById, customBoard, customId, productBoards, recommended } from "../model/boards";
import { fits } from "./StoreCard";

/** A panel of the home where one suits the design, else a catalogue board that does, else a glass of the design's
 * first size. A design that names no boards suits any. */
export function glassFor(item: Pick<StoreEntry, "boards" | "tags">, boards: Board[], panelBoards: Board[]): Board {
  const rec = boardById(boards, recommended(productBoards(boards)));
  const paper = item.tags.some((t) => t === "epaper" || t === "e-paper") && !item.tags.includes("colour");
  const known = [...panelBoards, rec, ...productBoards(boards), ...boards];
  const suits = (b: Board) => fits(item, [b]);
  const found = known.find((b) => suits(b) && isPaper(b) === paper) ?? known.find(suits);
  if (found) return found;
  const size = item.boards.map((x) => /^(\d+)x(\d+)$/.exec(x)).find(Boolean);
  if (!size) return rec;
  const glass = { w: Number(size[1]), h: Number(size[2]), dpi: 165, ...(paper ? { color: "bw" } : {}) };
  return customBoard(customId(glass), glass);
}

/** The Board filter's choices: the store knows glass sizes, not board ids, so each size once, named by its boards. */
export function boardSizes(boards: Board[], panelBoards: Board[], items: Pick<StoreEntry, "boards">[]): { value: string; label: string }[] {
  const sizes = new Set<string>(panelBoards.map((b) => `${b.w}x${b.h}`));
  for (const x of items.flatMap((i) => i.boards)) {
    const b = boards.find((y) => y.id === x);
    sizes.add(b ? `${b.w}x${b.h}` : x);
  }
  return [...sizes].map((value) => {
    const names = [...panelBoards, ...boards].filter((b) => `${b.w}x${b.h}` === value).map((b) => b.name);
    const words = value.replace("x", " × ");
    return { value, label: names.length ? `${words} · ${names[0]}` : words };
  });
}
