import type { Board, Layout } from "../api/types";
import { OFFERED } from "../api/types";
import { useApp } from "../context";
import { pickLayout } from "../model/layout";

export interface LayoutSelectProps {
  board: Board;
  /** The layout chosen, or undefined: a design's grid, a page's "as the design". */
  value: Layout | undefined;
  /** A page's select: the first option keeps whatever the design chose (named by `inherited`). */
  inherited?: Layout;
  onChange: (layout: Layout | undefined) => void;
  id?: string;
  class?: string;
}

/** The layout choice: a select, the only HTML of it (the canvas draws the result). A layout the board can't show as asked says so in its option. */
export function LayoutSelect(p: LayoutSelectProps) {
  const { t } = useApp();
  const name = (l: Layout) => {
    const why = pickLayout(l, p.board)[1];
    return why ? t(why === "touch" ? "layout.unsuited_touch" : "layout.unsuited", { layout: t(`layout.${l}`) }) : t(`layout.${l}`);
  };
  const title = t("layout.title");
  return (
    <select
      id={p.id}
      class={p.class}
      aria-label={p.id ? undefined : title}
      title={title}
      value={!p.inherited && p.value === "grid" ? "" : p.value ?? ""}
      onChange={(e) => p.onChange(((e.target as HTMLSelectElement).value || undefined) as Layout | undefined)}
    >
      {p.inherited ? <option value="">{t("layout.as_design", { layout: name(p.inherited) })}</option> : <option value="">{name("grid")}</option>}
      {OFFERED.filter((l) => l !== (p.inherited ? "flow" : "grid")).map((l) => <option value={l}>{name(l)}</option>)}
      {/* One tile at a time is offered no more; a design that chose it keeps it, said, until another is picked. */}
      {p.value === "focus" && <option value="focus">{t("layout.focus_kept")}</option>}
    </select>
  );
}
