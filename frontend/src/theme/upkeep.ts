import { useEffect } from "preact/hooks";
import type { Api, CustomTheme } from "../api/types";
import { PIN, rederive } from "./custom";
import { deriveKey, setStyledSink } from "./styled";

/**
 * Keeps every theme derived with this editor's lumilang-theme: once the Displays page loads, a theme derived with another
 * pin (the library was updated) is derived again and saved, which the list says ("updated") and the panels wearing it
 * are sent; a YAML theme not derived yet (or changed) is derived and kept by the integration. Each one once a page load.
 * A look's colours (theme/styled.ts) are handed to the integration as they are derived, and those it waits for derived.
 */
export function useThemeUpkeep(api: Api): void {
  useEffect(() => {
    const tried = new Set<string>();
    const keep = (themes: CustomTheme[]) => {
      for (const x of themes) {
        const at = JSON.stringify([x.id, x.pin, x.key]);
        if (x.pin === PIN || tried.has(at)) continue;
        tried.add(at);
        const variants = rederive(x);
        if (!variants) continue; // no longer derives: it keeps what it was sent until someone changes it
        const done = x.read_only
          ? api.deriveTheme(x.id, x.key ?? "", PIN, Object.fromEntries(Object.entries(variants).map(([m, v]) => [m, { message: v!.message, shown: v!.shown }])))
          : api.updateTheme(x.id, { variants, pin: PIN }, true);
        done.catch(() => { /* changed meanwhile, or an older integration: the next load tries again */ });
      }
    };
    let off: (() => void) | undefined, gone = false;
    api.subscribeThemes(keep).then((u) => (gone ? u() : (off = u))).catch(() => {});
    // A look's colours (styles.py): each the editor derives goes to the integration, and those a panel waits for are
    // derived now, so a panel wearing Material or Glass is sent its direction's colours.
    if (api.setStyled) {
      const set = api.setStyled;
      setStyledSink((x) => void set(x.key, PIN, x.message, x.shown).catch(() => { /* an older integration */ }));
      api.styledWanted?.().then((keys) => keys.forEach((k) => deriveKey(k))).catch(() => {});
    }
    return () => { gone = true; off?.(); setStyledSink(null); };
  }, [api]);
}
