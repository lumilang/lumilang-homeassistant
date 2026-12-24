import { useEffect, useMemo, useState } from "preact/hooks";
import type { Board, Compiled, Design } from "../api/types";
import { useApp } from "../context";
import type { Key } from "../i18n";
import { inches, mm, productBoards } from "../model/boards";
import { localCompile } from "../model/layout";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { thumbScale } from "./Glass";
import { RenderedThumb, useDrawInfo } from "../setup/draw";
import { isPaper } from "./paper";

const SITE = "https://lumilang.ai/";

/** [Compare boards] (editor.md): the page on every product board, one millimetre scale, with the compile's verdict. */
export function CompareSheet({ design, page, onUse, onClose }: { design: Design; page: number; onUse: (board: string) => void; onClose: () => void }) {
  const { t, hass, boards, api } = useApp();
  const info = useDrawInfo(api);
  const list = productBoards(boards);
  const local = useMemo(() => Object.fromEntries(list.map((b) => [b.id, localCompile(design, b, hass)])), [design, list]);
  const [remote, setRemote] = useState<Record<string, Compiled>>({});
  useEffect(() => {
    let live = true;
    if (api.kind === "ws") for (const b of list) api.compile(design, b.id).then((c) => live && c.layout?.length && setRemote((m) => ({ ...m, [b.id]: c }))).catch(() => {});
    return () => { live = false; };
  }, []);
  const compiled = (b: Board) => remote[b.id] ?? local[b.id];
  // Every board side by side at one thumbnail width; each glass in the design's own look (light where it is light).
  const light = (b: Board) => design.theme === "ha_light" || isPaper(b);
  // Prices only when every board has one: a missing price next to others reads as "free".
  const priced = list.every((b) => b.price_usd != null);
  const verdict = (b: Board) => {
    const c = compiled(b);
    const fell = c.findings.find((f) => f.code === "layout_fallback" && f.to && f.to !== "focus");
    if (fell) return <span class="chip warn">{t("compare.fallback", { layout: t(`layout.${fell.to!}` as Key) })}</span>;
    if (c.verdict === "scrolls") return <span class="chip ok"><Icon name="check" size={14} />{t("compare.scrolls")}</span>;
    if (c.verdict === "focus") return <span class="chip warn">{t("compare.focus")}</span>;
    if (c.verdict === "split") return <span class="chip warn">{t("compare.split", { n: c.pages })}</span>;
    return <span class="chip ok"><Icon name="check" size={14} />{t("compare.fits")}</span>;
  };
  const key = (e: KeyboardEvent) => {
    const host = e.currentTarget as HTMLElement;
    const cards = [...host.querySelectorAll<HTMLElement>(".cmpcard")];
    const i = cards.indexOf((host.getRootNode() as ShadowRoot | Document).activeElement as HTMLElement);
    if (e.key === "ArrowRight" || e.key === "ArrowDown") { e.preventDefault(); cards[Math.min(cards.length - 1, i + 1)]?.focus(); }
    if (e.key === "ArrowLeft" || e.key === "ArrowUp") { e.preventDefault(); cards[Math.max(0, i - 1)]?.focus(); }
    if (e.key === "Enter" && i >= 0 && (e.target as HTMLElement).classList.contains("cmpcard")) { e.preventDefault(); onUse(list[i].id); }
  };
  return (
    <Dialog title={t("compare.title")} onClose={onClose} wide>
      <p class="muted" style={{ margin: "0 0 12px" }}>{t("compare.body", { page: page + 1 })}</p>
      <div class="cmp" onKeyDown={key}>
        {list.map((b) => {
          const [w, h] = mm(b);
          return (
            <div class={`cmpcard${b.id === design.board ? " cur" : ""}`} tabIndex={0} aria-label={`${b.name}${b.id === design.board ? `, ${t("compare.current")}` : ""}`}>
              <div class="gl">
                <RenderedThumb api={api} board={b} design={design} hass={hass} info={info} page={page} px={thumbScale(b)} label={b.name} light={light(b)} />
              </div>
              <h4>{b.name}</h4>
              <div>{verdict(b)}</div>
              <dl>
                <dt>{t("compare.size")}</dt><dd>{(w / 10).toFixed(1)} × {(h / 10).toFixed(1)} cm · {inches(b).toFixed(1)}"</dd>
                <dt>{t("compare.touch")}</dt><dd>{b.touch ? t("compare.yes") : t("compare.no")}</dd>
                <dt>{t("compare.colour")}</dt><dd>{b.kind === "epaper" || b.color === "mono" || b.color === "grey" ? t("compare.epaper") : b.kind === "amoled" ? t("compare.amoled") : t("compare.lcd")}</dd>
                {priced && <><dt>{t("compare.price")}</dt><dd>{t("board.price", { price: b.price_usd!.toFixed(2) })}</dd></>}
              </dl>
              <div class="acts">
                {b.id === design.board ? <span class="chip info">{t("compare.current")}</span> : <button class="btn out" onClick={() => onUse(b.id)}>{t("compare.use")}</button>}
                <a class="btn text" href={b.info_url ?? `${SITE}choose/`} target="_blank" rel="noopener noreferrer"><Icon name="cart-outline" />{t("compare.get")}</a>
              </div>
            </div>
          );
        })}
      </div>
    </Dialog>
  );
}
