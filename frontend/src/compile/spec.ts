/* What the editor works out of a screen by itself, as spec.py does (its tables are in data.json). */
import { D } from "./data";
import { get, type Obj } from "./py";

const { GAP, TILE_PAD } = D.spec as Record<string, number>;
/** display.py `PAPER`: a colour class whose glass is e-paper. */
export const isPaper = (d: { color: string }): boolean => D.paper.includes(d.color);
export const gridWidth = (g: { column_mm: number }, span: number) => span * g.column_mm + (span - 1) * GAP;

/** spec.py `_beside`: whether a component's feature fits beside its name, the name keeping NAME_MIN_MM. */
export function besideFits(component: string, widthMm: number): boolean {
  const inner = widthMm - 2 * TILE_PAD;
  const need: number = get(D.tiles.BESIDE_MM, component, D.tiles.SLIDER_SHARE * inner);
  return inner - D.tiles.CHIP_MM - 2 * GAP - need >= D.tiles.NAME_MIN_MM;
}

/** The page `turn`'s set writes from `page`, as the panel's system layer does on a swipe (the editor's glass is that
 * layer); null for any other action. `last`: the last page, where the screen's state says it. */
export function turnedTo(act: Obj | undefined, page: number, last = 0): number | null {
  const m = /^\{floor\(page\) (>=|<=) (\d+) \? (\d+) : floor\(page\) [+-] 1\}$/.exec((act?.set?.["page"] ?? "").replaceAll("last", String(last)));
  if (!m) return null;
  const k = Math.floor(page);
  return m[1] === ">=" ? (k >= +m[2] ? +m[3] : k + 1) : k <= +m[2] ? +m[3] : k - 1;
}
