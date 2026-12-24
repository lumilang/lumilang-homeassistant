/* What the setup's cards read from Home Assistant where only HA knows it (a week's forecast, an alarm's state and who
 * changed it): a fixed demo, so no card is drawn with dashes. Drawn only, never saved. */
import type { Json, Obj } from "../compile/py";
import type { T } from "../i18n";

// forecast.py `parts` on a week of this: [condition, high, low].
const WEEK: [string, number, number][] = [["partlycloudy", 18, 9], ["sunny", 21, 10], ["rainy", 14, 8], ["cloudy", 15, 9], ["sunny", 19, 7], ["pouring", 12, 7], ["partlycloudy", 16, 6]];
const deg = (v: number) => `${v}°`;

function forecast(b: Obj): Json | undefined {
  const n = Math.min(Number(b.days) || WEEK.length, WEEK.length), days = WEEK.slice(0, n);
  const top = Math.max(...days.map((d) => d[1])), bottom = Math.min(...days.map((d) => d[2]));
  const y = (v: number) => Math.round(((top - v) * 10000) / (top - bottom)) / 100;
  const names = (b.names as string[] | undefined) ?? [];
  const map = (b.map as Obj | undefined) ?? {};
  switch (b.part) {
    case "days": return days.map((_, i) => names[i] ?? "");
    case "glyphs": return days.map(([c]) => (map[c] ?? map.exceptional ?? "") as string);
    case "highs": return days.map((d) => deg(d[1]));
    case "lows": return days.map((d) => deg(d[2]));
    case "pos": return days.map((d) => Math.round(((y(d[1]) + y(d[2])) / 2) * 100) / 100);
    case "size": return days.map((d) => Math.round((y(d[2]) - y(d[1])) * 100) / 100);
    case "has": return days.map(() => 2);
  }
  return undefined;
}

/** The compile's `known`: a source binding's value from the demo, undefined for every other binding. */
export const demoKnown = (t: T) => (b: Obj): Json | undefined => {
  if (b.forecast) return forecast(b);
  if (b.alarm) return b.part === "by" ? "Anna" : t("setup.demo.armed");
  return undefined;
};
