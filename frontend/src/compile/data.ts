/* The Python compiler's tables (scripts/browser_compiler.py writes data.json; CI requires it current). */
import tables from "./data.json";
import type { Obj } from "./py";

export const D = tables as unknown as {
  tiles: Obj;
  /** wiring.py `offers_table`: each domain's typed parts, and what each tile kind draws. */
  wiring: { ROWS: Record<string, [string, string, number, string | null][]>; DEFAULT: [string, string, number, string | null][]; DIMMABLE: string; INPUTS: Obj };
  icons: Obj;
  /** vector_icons.py's limits and key lists. */
  vector: Obj;
  looks: Obj;
  spec: Obj;
  document: { SHAPES: Record<string, [number, number, number]> };
  library: { CAPS: string[]; PREFIX: string };
  boards: Obj;
  paper: string[];
};
