/* spec.py's filled page, which the editor's layout reads too: kept apart from the compiler so the layout needs none of it. */

/** spec.py `_lone`: the screen's only tile, on a filled page, is drawn as a focus page's. */
export const lone = (pages: { fill?: boolean; tiles: unknown[] }[]): boolean => pages.length === 1 && !!pages[0].fill && pages[0].tiles.length === 1;

/** Tiles as [column, row, columns, rows], each grown right, then down, over the cells left free in the rows they take. */
export function grow(tiles: number[][], columns: number): { rows: number; tiles: number[][] } {
  const rows = Math.max(...tiles.map(([, row, , high]) => row + high));
  const taken = new Set<number>();
  const cellsOf = ([col, row, wide, high]: number[]) => Array.from({ length: wide * high }, (_, k) => (row + Math.floor(k / wide)) * columns + col + (k % wide));
  const take = (box: number[]) => cellsOf(box).forEach((c) => taken.add(c));
  tiles.forEach(take);
  return {
    rows,
    tiles: tiles.map(([col, row, wide, high]) => {
      for (let next; col + wide < columns && !cellsOf((next = [col + wide, row, 1, high])).some((c) => taken.has(c)); wide++) take(next);
      for (let next; row + high < rows && !cellsOf((next = [col, row + high, wide, 1])).some((c) => taken.has(c)); high++) take(next);
      return [col, row, wide, high];
    }),
  };
}
