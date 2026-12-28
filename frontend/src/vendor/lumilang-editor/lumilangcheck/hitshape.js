/* A node's `hit` shape (UI-88): the same integer rules as panel/main/lumilang_hit_math.h, so what lumilangcheck accepts the
 * panel builds and what it refuses the panel logs. Units are 1/100 % of the node's box; no dependencies. */

export const HIT_ONE = 10000;
export const HIT_MIN = -HIT_ONE;
export const HIT_MAX = 2 * HIT_ONE;
export const HIT_MAX_PIECES = 8;
export const HIT_MAX_VERTS = 8;
/** Percent as box units, rounded the way the panel rounds (half up). */
export const hitUnits = (v) => Math.floor(v * 100 + 0.5);

const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);

/** Sign changes round a closed ring of edge components, zeros skipped: 2 for a convex ring, more once it winds twice. */
function flips(p, axis) {
  let first = 0, last = 0, n = 0;
  for (let i = 0; i < p.length; i++) {
    const d = p[(i + 1) % p.length][axis] - p[i][axis];
    const s = Math.sign(d);
    if (!s) continue;
    if (!first) first = s;
    else if (s !== last) n++;
    last = s;
  }
  return first && last !== first ? n + 1 : n;
}

/**
 * Whether `ring` (integer box units) is one convex ring, collinear vertices allowed, wound either way.
 * @returns {"ok"|"degenerate"|"concave"|"twisted"}
 */
export function hitRingStatus(ring) {
  const n = ring.length;
  if (n < 3) return "degenerate";
  let area2 = 0;
  for (let i = 0; i < n; i++) {
    const a = ring[i], b = ring[(i + 1) % n];
    if (a[0] === b[0] && a[1] === b[1]) return "degenerate";
    area2 += a[0] * b[1] - b[0] * a[1];
  }
  if (area2 === 0) {
    for (let i = 2; i < n; i++) if (cross(ring[0], ring[1], ring[i])) return "twisted";
    return "degenerate";
  }
  const sign = Math.sign(area2);
  for (let i = 0; i < n; i++) if (cross(ring[i], ring[(i + 1) % n], ring[(i + 2) % n]) * sign < 0) return "concave";
  return flips(ring, 0) > 2 || flips(ring, 1) > 2 ? "twisted" : "ok";
}

const isPct = (v) => typeof v === "number" && Number.isFinite(v) && hitUnits(v) >= HIT_MIN && hitUnits(v) <= HIT_MAX;
const isPair = (v) => Array.isArray(v) && v.length === 2 && v.every(isPct);

/**
 * The faults of one hit piece, each [what is wrong, the fix] (MESSAGES.md); empty when the panel will build it.
 * @param {unknown} piece
 * @param {number} i the piece's place in the node's `hit`
 * @returns {[string, string][]}
 */
export function hitPieceFaults(piece, i) {
  const at = `hit piece ${i}`;
  const coords = "two plain numbers from -100 to 200 (percent of the box)";
  if (!piece || typeof piece !== "object" || Array.isArray(piece)) return [[`${at} is not an object with a \`shape\``, "Write it as {\"shape\": \"poly\", \"points\": [...]}"]];
  const { shape, points, at: centre, radius } = piece;
  if (shape === "poly") {
    if (!Array.isArray(points) || points.length < 3 || points.length > HIT_MAX_VERTS) {
      return [[`${at} has ${Array.isArray(points) ? points.length : 0} points, outside 3 to ${HIT_MAX_VERTS}`, `Split it into poly pieces of up to ${HIT_MAX_VERTS} points`]];
    }
    if (!points.every(isPair)) return [[`${at} has a point that is not [x, y]`, `Write each point as ${coords}`]];
    const why = hitRingStatus(points.map(([x, y]) => [hitUnits(x), hitUnits(y)]));
    if (why === "concave") return [[`${at} is concave`, "Split the outline into convex pieces, such as a star into a pentagon and tips"]];
    if (why === "twisted") return [[`${at} crosses itself`, "List the points in order round the outline, as convex pieces"]];
    if (why === "degenerate") return [[`${at} has no area`, "Remove repeated points, or points on one straight line"]];
    return [];
  }
  if (shape === "circle" || shape === "ellipse") {
    if (!isPair(centre)) return [[`${at} has no valid \`at\``, `Give it \`at\`: [x, y], ${coords}`]];
    const want = shape === "circle" ? typeof radius === "number" && isPct(radius) && hitUnits(radius) > 0 : isPair(radius) && hitUnits(radius[0]) > 0 && hitUnits(radius[1]) > 0;
    if (!want) {
      return [[`${at}, ${shape === "circle" ? "a circle" : "an ellipse"}, has no valid \`radius\``, shape === "circle"
        ? "Give it a radius above 0 and up to 200, percent of the shorter side" : "Give it [rx, ry], each above 0 and up to 200 percent"]];
    }
    return [];
  }
  return [[`${at} has the shape ${JSON.stringify(shape)}`, "Use poly, circle or ellipse"]];
}

/** The faults of a node's whole `hit` (one piece or an array), the cap on pieces first: [what, fix] each. */
export function hitFaults(hit) {
  const pieces = Array.isArray(hit) ? hit : [hit];
  if (pieces.length < 1 || pieces.length > HIT_MAX_PIECES) {
    return [[`\`hit\` has ${pieces.length} pieces, outside 1 to ${HIT_MAX_PIECES}`, "Merge pieces, or use a circle or an ellipse for a round part"]];
  }
  return pieces.flatMap((p, i) => hitPieceFaults(p, i));
}

/**
 * Whether the pixel (px, py) of a w x h box is in `hit`: the panel's own test, for a generator or a test to ask.
 * A pixel counts by its centre; edges are inside; a circle's radius is of the shorter side. Rounds toward zero as the panel's C does:
 * lumilang/test_hit_golden.mjs in display-fleet holds this to it.
 */
export function hitContains(hit, w, h, px, py) {
  if (!(w >= 1 && h >= 1)) return false;
  const u = [Math.trunc(((2 * px + 1) * (HIT_ONE / 2)) / w), Math.trunc(((2 * py + 1) * (HIT_ONE / 2)) / h)];
  for (const p of Array.isArray(hit) ? hit : [hit]) {
    if (p.shape === "poly") {
      const ring = p.points.map(([x, y]) => [hitUnits(x), hitUnits(y)]);
      const sign = Math.sign(ring.reduce((a, q, i) => a + q[0] * ring[(i + 1) % ring.length][1] - ring[(i + 1) % ring.length][0] * q[1], 0)) || 1;
      if (ring.every((q, i) => cross(q, ring[(i + 1) % ring.length], u) * sign >= 0)) return true;
    } else {
      const cx = hitUnits(p.at[0]), cy = hitUnits(p.at[1]);
      let rx, ry;
      if (p.shape === "circle") {
        const side = Math.min(w, h), r = hitUnits(p.radius);
        rx = Math.trunc((r * side + Math.trunc(w / 2)) / w);
        ry = Math.trunc((r * side + Math.trunc(h / 2)) / h);
      } else {
        [rx, ry] = [hitUnits(p.radius[0]), hitUnits(p.radius[1])];
      }
      const dx = BigInt(u[0] - cx), dy = BigInt(u[1] - cy), bx = BigInt(rx), by = BigInt(ry);
      if (rx > 0 && ry > 0 && (dx * by) ** 2n + (dy * bx) ** 2n <= (bx * by) ** 2n) return true;
    }
  }
  return false;
}
