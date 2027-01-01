/* The integration's tables the editor reads (scripts/browser_compiler.py writes data.json; CI requires it current). */
import tables from "./data.json";
import type { Obj } from "./py";

export const D = tables as unknown as {
  tiles: Obj;
  /** wiring.py `offers_table`: each domain's typed parts, and what each tile kind draws. */
  wiring: { ROWS: Record<string, [string, string, number, string | null][]>; DEFAULT: [string, string, number, string | null][]; DIMMABLE: string; INPUTS: Obj };
  looks: Obj;
  spec: Obj;
  document: { SHAPES: Record<string, [number, number, number]> };
  styles: Obj;
  paper: string[];
  /** tile_kinds.json, and what its tiles need of Python's tables. */
  kinds: { kinds: string[]; steps: Obj; tones: Record<string, Record<string, number>>; lit: Record<string, string>; texts: Record<string, string>; icons: Record<string, string>; components: Obj; classes: Obj };
};
