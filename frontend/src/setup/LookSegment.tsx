/* The widget style (styles.py: Standard, Material, Glass) as a row of three: the setup's colours bar and the editor's
 * design settings. The setup's style step draws each on the board as a card (Setup.tsx). */
import { STYLES } from "../compile/styles";
import { useApp } from "../context";
import type { Key } from "../i18n";

export function LookSegment({ value, onPick, id }: { value: string | undefined; onPick: (look: string) => void; id?: string }) {
  const { t } = useApp();
  const now = value || STYLES[0];
  return (
    <div class="seg" role="radiogroup" id={id} aria-label={t("look.title")}>
      {STYLES.map((s) => (
        <button role="radio" aria-checked={now === s} aria-pressed={now === s} title={t(`look.${s}.hint` as Key)} onClick={() => onPick(s)}>{t(`look.${s}` as Key)}</button>
      ))}
    </div>
  );
}
