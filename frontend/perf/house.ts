/* The integration behind the browser checks and `npm run dev` (?renderer): `designs/compile` as tests/perf_house.py serves it. */
import type { Api, Board, CustomTheme } from "../src/api/types";
import type { Hass } from "../src/hass";

/** A glass that is no catalogue board goes as its measures. */
const ref = (id: string, boards: Board[]) => {
  const b = boards.find((x) => x.id === id);
  return id === "epd-custom" && b ? { w: b.w, h: b.h, dpi: b.dpi, touch: b.touch, color: b.color } : id;
};

export const compiledBy = (hass: Hass, boards: Board[], themes: () => CustomTheme[] = () => []): Api["compile"] => async (d, id, opts = {}) => {
  const board = ref(id ?? d.board, boards);
  const states = Object.values(hass.states).map(({ entity_id, state, attributes }) => ({ entity_id, state, attributes }));
  const page = window as { __asking?: number };
  page.__asking = (page.__asking ?? 0) + 1; // an idle page waits for none (perf/cpu.mjs)
  const r = await fetch("http://127.0.0.1:8765", { method: "POST", body: JSON.stringify({ states, themes: themes(), message: { design: { ...d, board }, board, ...opts } }) }).finally(() => { page.__asking!--; });
  return r.json();
};
