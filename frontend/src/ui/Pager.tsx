import type { ComponentChildren } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";
import { useApp } from "../context";
import { Icon } from "./Icon";

/** What the keys beside a design take of the width and the row under it of the height, in px (styles.ts `.pager`): in a narrow room both are smaller. */
export const pagerRoom = (small: boolean, turns: boolean, adds: boolean) => ({ w: turns ? 2 * (small ? 46 : 56) : 0, h: small && adds ? 48 : 32 });
/** Below this width of the room it stands in the keys are small (styles.ts: the same number). */
export const PAGER_SMALL = 560;

export interface PagerProps {
  /** The page shown, from 0, and how many there are. It keeps no page of its own: a page turned on the glass comes in here. */
  at: number;
  count: number;
  onTurn: (step: -1 | 1) => void;
  /** The pages' own titles. */
  names?: (string | undefined)[];
  /** Where it is, in other words than "Page 2 of 3: Lights". */
  label?: string;
  /** Why it reads so, as the row's title. */
  why?: string;
  /** Adds a page after the last: a key in the row on every page, and the key on the right at the last. */
  add?: { label: string; onPress: () => void };
  /** A line under the row, out of the flow: it moves nothing. */
  note?: ComponentChildren;
  /** Small keys; left out, the room it stands in decides. */
  small?: boolean;
  /** The design. */
  children: ComponentChildren;
}

/** A design with its page keys right beside it, never over it. A key is there only where a page is. */
export function Pager(p: PagerProps) {
  const { t } = useApp();
  const back = p.at > 0, on = p.at < p.count - 1, add = !on && p.at === p.count - 1 ? p.add : undefined;
  const box = useRef<HTMLDivElement>(null), pressed = useRef(false);
  // The key pressed is gone at an end: the focus goes to the other one, not to nowhere.
  useLayoutEffect(() => {
    if (!pressed.current) return;
    pressed.current = false;
    const keys = [...(box.current?.querySelectorAll<HTMLButtonElement>(".page-key") ?? [])];
    if (keys.length && !keys.includes((box.current!.getRootNode() as Document).activeElement as HTMLButtonElement)) keys[0].focus();
  }, [p.at]);
  const turn = (step: -1 | 1) => { pressed.current = true; p.onTurn(step); };
  const name = p.names?.[p.at];
  return (
    <div class={`pager${p.small === undefined ? " auto" : p.small ? " small" : ""}${p.count > 1 || p.add ? "" : " lone"}${p.add ? " adds" : ""}`} ref={box}>
      <div class="pager-in">
        <div class="pager-of">{p.children}</div>
        {back && <button key="back" type="button" class="page-key back" data-turn="-1" aria-label={t("editor.screen_back")} title={t("editor.screen_back")} onClick={() => turn(-1)}><Icon name="chevron-left" /></button>}
        {on && <button key="on" type="button" class="page-key on" data-turn="1" aria-label={t("editor.screen_on")} title={t("editor.screen_on")} onClick={() => turn(1)}><Icon name="chevron-right" /></button>}
        {add && <button key="add" type="button" class="page-key on add" data-turn="1" aria-label={add.label} title={add.label} onClick={add.onPress}><Icon name="plus" /></button>}
        {(p.count > 1 || p.label) && <div class="pager-at"><span class="pg-at" role="status" title={p.why}>{p.label ?? (name ? t("editor.where.pages", { n: p.at + 1, of: p.count, page: name }) : t("pager.at", { n: p.at + 1, of: p.count }))}</span>
          {/* At the last page the key on the right says it to a screen reader and the keyboard; this one stays, so the row keeps its shape. */}
          {p.add && p.at < p.count && <button type="button" class="page-add" aria-hidden={add ? true : undefined} tabIndex={add ? -1 : undefined} onClick={p.add.onPress}><Icon name="plus" />{p.add.label}</button>}
          {p.note && <div class="pager-note">{p.note}</div>}</div>}
      </div>
    </div>
  );
}
