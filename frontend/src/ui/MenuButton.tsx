import { useApp } from "../context";

/** HA's ☰ on narrow screens: opens HA's own sidebar. */
export function MenuButton({ onMenu }: { onMenu?: () => void }) {
  const { narrow, t } = useApp();
  if (!narrow || !onMenu) return null;
  return (
    <button class="icb menu" aria-label={t("common.menu")} title={t("common.menu")} onClick={onMenu}>
      <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M3,6H21V8H3V6M3,11H21V13H3V11M3,16H21V18H3V16Z" /></svg>
    </button>
  );
}
