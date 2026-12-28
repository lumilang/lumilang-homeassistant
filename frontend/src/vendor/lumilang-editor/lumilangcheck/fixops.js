/* A finding's fix as doc_patch operations (RFC 6902: add, replace, remove, move), and the same operations
 * applied to a document, so a tool sends the fix unchanged and `lumilangcheck --fix` makes it. Browser-safe. */

const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const escapeSegment = (segment) => String(segment).replace(/~/g, "~0").replace(/\//g, "~1");
const unescapeSegment = (segment) => segment.replace(/~1/g, "/").replace(/~0/g, "~");

/** The JSON pointer of a finding's node path (`root/1/0`, `classes/btn`) plus `property` segments in `doc`, or null where the document has no such place. */
export function pointerOfPath(doc, path, property = []) {
  let value = doc, pointer = "";
  const steps = [...String(path ?? "").split("/").filter(Boolean), ...property];
  for (const [index, step] of steps.entries()) {
    const inPath = index < steps.length - property.length;
    if (Array.isArray(value)) {
      value = value[step];
      pointer += `/${step}`;
    } else if (isObject(value)) {
      if (inPath && /^\d+$/.test(String(step)) && Array.isArray(value.children)) {
        value = value.children[step];
        pointer += `/children/${step}`;
      } else {
        value = value[step];
        pointer += `/${escapeSegment(step)}`;
      }
    } else return null;
    if (value === undefined) return null;
  }
  return pointer;
}

/** The decoded segments of a JSON pointer, with or without the leading `#` a schema error's pointer has. */
export const segmentsOf = (pointer) => pointer.replace(/^#/, "").split("/").slice(1).map(unescapeSegment);

/** The value at a JSON pointer in `doc`, or undefined. */
export const valueAtPointer = (doc, pointer) => segmentsOf(pointer).reduce((value, segment) => (value == null ? undefined : value[segment]), doc);

/** The property a pointer ends in: its last segment that is not a list index. */
export const propertyOf = (pointer) => segmentsOf(pointer).filter((segment) => !/^\d+$/.test(segment)).at(-1) ?? "";

/** The JSON pointer of decoded segments. */
export const pointerOf = (segments) => segments.map((segment) => `/${escapeSegment(segment)}`).join("");

/** The container at `segments` minus its last, and that last segment; null where a step is missing. */
function holderOf(doc, segments) {
  let value = doc;
  for (const segment of segments.slice(0, -1)) {
    if (value === null || typeof value !== "object" || !(segment in value)) return null;
    value = value[segment];
  }
  return value !== null && typeof value === "object" ? { holder: value, last: segments.at(-1) } : null;
}

/** The holders an operation reads and writes in `doc`, or null when it does not apply: nothing is changed. */
function placesOf(doc, operation) {
  const target = holderOf(doc, segmentsOf(operation.path));
  if (!target) return null;
  const { holder, last } = target;
  const present = Array.isArray(holder) ? /^\d+$/.test(last) && Number(last) < holder.length : last in holder;
  if (operation.op === "replace") return present ? { target } : null;
  if (operation.op === "add") return Array.isArray(holder) || last in holder ? null : { target };
  if (operation.op === "remove") return present ? { target } : null;
  if (operation.op !== "move") return null;
  const from = holderOf(doc, segmentsOf(operation.from));
  return !from || Array.isArray(from.holder) || Array.isArray(holder) || !(from.last in from.holder) || last in holder ? null : { target, from };
}

/** Whether `operation` applies to `doc` as it stands, without copying it. */
const canApply = (doc, operation) => placesOf(doc, operation) !== null;

/** `doc` with one operation applied, or null when it does not apply (nothing is changed in `doc` itself). */
export function applyOperation(doc, operation) {
  const copy = structuredClone(doc);
  const places = placesOf(copy, operation);
  if (!places) return null;
  const { target: { holder, last }, from } = places;
  if (operation.op === "remove") { if (Array.isArray(holder)) holder.splice(Number(last), 1); else delete holder[last]; }
  else if (operation.op === "move") {
    const moved = from.holder[from.last];
    delete from.holder[from.last];
    holder[last] = moved;
  } else holder[last] = structuredClone(operation.value);
  return copy;
}

/** `doc` with every operation applied in order, or null if one does not apply. */
export function applyOperations(doc, operations) {
  let current = doc;
  for (const operation of operations) {
    current = applyOperation(current, operation);
    if (current === null) return null;
  }
  return current;
}

/**
 * Findings with `fix_ops` that apply to `doc` kept as they are, the rest without it: a fix for another
 * document (a component expanded, a library inlined) must not reach a tool as if it were for this one.
 */
export function keepApplicable(doc, findings) {
  return findings.map((finding) => {
    if (!finding.fix_ops) return finding;
    const applies = finding.fix_ops.length === 1 ? canApply(doc, finding.fix_ops[0]) : applyOperations(doc, finding.fix_ops) !== null;
    if (applies) return finding;
    const rest = { ...finding };
    delete rest.fix_ops;
    delete rest.fix_safe;
    return rest;
  });
}
