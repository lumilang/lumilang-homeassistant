/* Credit and the count (HA-284, HA-285): whose design one was made from, and on how many panels it shows. */
import type { BasedOn } from "../api/types";
import { useApp } from "../context";

export function Credit({ of }: { of?: (Pick<BasedOn, "author"> & Partial<BasedOn>) | null }) {
  const { t } = useApp();
  if (!of) return null;
  const words = of.gone ? t("credit.gone") : of.author ? t("credit.based_on", { author: of.author }) : t("credit.member");
  return <span class="muted credit">{of.url && !of.gone ? <a href={of.url} target="_blank" rel="noopener noreferrer">{words}</a> : words}</span>;
}

/** Nothing at 0. */
export function OnPanels({ n }: { n?: number }) {
  const { t } = useApp();
  return n ? <span class="muted on-panels">{t("credit.on_panels", { n })}</span> : null;
}
