/* The Displays page's text: one ICU MessageFormat catalogue per language (en.json is the source; i18n/ at the repo
 * root holds the glossary, translator notes and review state). The language is HA's (`hass.locale.language`); a key a
 * language lacks falls back to English, never to the key. scripts/translate.py fills new languages. */
import de from "./de.json";
import en from "./en.json";
import { format } from "./icu";

export type Key = keyof typeof en;
export type Vars = Record<string, string | number>;
export type T = (key: Key, vars?: Vars) => string;
type Table = Partial<Record<string, string>>;

export const STRINGS: Record<string, Table> & { en: typeof en } = { en, de };

/** A catalogue for a language this build doesn't ship (the pseudo-locale in tests and perf/pseudo.mjs). */
export function addCatalogue(lang: string, table: Table): void {
  STRINGS[lang] = table;
}

/** The catalogue for `lang`: exact (`en-XA`), else its language (`de-CH` → `de`), else English. */
export function pickLanguage(lang: string | undefined): string {
  if (lang && STRINGS[lang]) return lang;
  const base = (lang ?? "").split("-")[0].toLowerCase();
  return STRINGS[base] ? base : "en";
}

export function translator(lang: string | undefined): T {
  const code = pickLanguage(lang);
  const table = STRINGS[code], locale = code === "en-XA" ? "en" : code;
  return (key, vars = {}) => {
    const text = table[key] ?? (en as Table)[key];
    if (text == null) return ""; // a key built at runtime that no catalogue has: nothing rather than the key
    try {
      return format(text, vars, locale);
    } catch {
      return format((en as Table)[key] ?? "", vars, "en");
    }
  };
}
