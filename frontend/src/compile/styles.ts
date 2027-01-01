/* A design's look (styles.py: Standard, Material, Glass), by name. */
import { D } from "./data";

export const { STANDARD, STYLES, DIRECTIONS } = D.styles as { STANDARD: string; STYLES: string[]; DIRECTIONS: Record<string, string | null> };

/** The theme direction a look wears (Material: enamel, Glass: lumen); null for Standard, which wears the theme's own. */
export const directionOf = (style: string | null | undefined): string | null => DIRECTIONS[style || STANDARD] ?? null;
