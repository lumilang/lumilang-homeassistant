/* What the editor sends for custom themes, from the vendored lumilang-theme (frontend/src/vendor/lumilang-theme): written to
 * tests/fixtures/custom_themes.json, where pytest holds the integration's contract check to it (nothing a panel refuses
 * is sent, nothing the editor sends is refused) and requires the file to be this script's output.
 *
 *     node scripts/custom_theme_cases.mjs > tests/fixtures/custom_themes.json
 */
import { MODES, TOKENS, derive, randomTheme, toThemeMessage } from "../frontend/src/vendor/lumilang-theme/theme.js";

/** A seeded uniform [0, 1): the same random themes on every run. */
function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const themes = [
  { seed: "#c9743a", direction: "hearth", mode: "dark", overrides: {} },
  { seed: "#03a9f4", direction: "lumen", mode: "light", overrides: { accent: "#0055aa" } },
  // A white ground leaves no room for the surface ladder above it in Lumen light: underivable, as a seed can be.
  { seed: "#03a9f4", direction: "lumen", mode: "light", overrides: { bg: "#ffffff" } },
  // muted too close to bg: the panel walks it, and the message carries where it walked to.
  { seed: "#5b8def", direction: "lumen", mode: "dark", overrides: { muted: "#444444" } },
  { seed: "#e8632b", direction: "instrument", mode: "night", overrides: { fg: "#ff0000" } },
  // No colour holds on-accent-container's floor: the editor refuses to send it.
  { seed: "#00ee66", direction: "signal", mode: "light", overrides: {} },
  // A panel's own token (an OS's contract, not lumilang-theme's): sent as given, beside the derived ones.
  { seed: "#c9743a", direction: "hearth", mode: "dark", overrides: { glow: "#ffcc00", fg: "#ffffff" } },
];
const r = rng(46);
for (let i = 0; i < 12; i++) themes.push({ ...randomTheme({ rng: r, mode: MODES[i % MODES.length] }), overrides: {} });

/** As the editor's theme/custom.ts `grade`: lumilang-theme's message for its own tokens, a panel's own token as given;
 * `shown`, every token as the panel shows it (at night its own night colours). */
const cases = themes.map((theme) => {
  const own = Object.fromEntries(Object.entries(theme.overrides).filter(([k]) => TOKENS.includes(k)));
  const extra = Object.fromEntries(Object.entries(theme.overrides).filter(([k]) => !TOKENS.includes(k)));
  try {
    const message = toThemeMessage({ ...theme, overrides: own });
    if (message.colors) Object.assign(message.colors, extra);
    return { theme, message, shown: derive({ ...theme, overrides: own }).tokens };
  } catch (e) {
    return { theme, error: e.message };
  }
});
process.stdout.write(JSON.stringify(cases, null, 1) + "\n");
