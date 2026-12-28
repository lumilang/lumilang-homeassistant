/* Components in the editor: an instance's parameters completed and hovered, and
 * go-to-definition from an instance, one of its parameters or a `{"param": …}` to
 * where the component declares it, a library's in its own file (FMT-5). On JSON
 * paths; xml.js maps XML onto them. @req UI-58 @req UI-69 @req FMT-5 */
import { CompletionItemKind, MarkupKind } from "vscode-languageserver";
import { NODE_TYPES } from "@lumilang/check";
import { PLACEMENT, componentOf } from "@lumilang/check/lumilangexpand";
import { visible } from "@lumilang/check/lumilanglib";
import { ownClasses } from "@lumilang/check/lumilangwalk";
import { isStyleRef, prop, val } from "./tree.js";

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const valueAt = (data, path) => path.reduce((v, s) => (v === null || v === undefined ? v : v[s]), data);
const paramsOf = (def) => (isObj(def?.params) ? def.params : {});
const shown = (d) => (d === null ? "required" : `default \`${JSON.stringify(d)}\``);

/** `[name, def, node, seen]` when the object at `path` is an instance node, `seen` a library's
 * `{lib, name, qualified}` (null for the document's own), else null. */
export function instanceAt(data, path, libs = []) {
  const node = valueAt(data, path);
  const def = componentOf(data, node, NODE_TYPES);
  if (def) return [node.type, def, node, null];
  const seen = isObj(node) && typeof node.type === "string" ? visible(data, libs).components.get(node.type) : null;
  return seen ? [node.type, seen.def, node, seen] : null;
}

/** The component whose body `path` is inside, or null. */
export const bodyOf = (path) => (path[0] === "components" && typeof path[1] === "string" && path[2] === "root" ? path[1] : null);

/** The names a node's `type` may take for a component: the document's own and its libraries' as written. */
export const componentNames = (data, libs = []) => [...Object.keys(isObj(data?.components) ? data.components : {}), ...visible(data, libs).components.keys()];

/** The style names a class read at `path` may take: its component's own, the document's and its libraries'. */
export const styleNames = (path, data, libs = []) => [...Object.keys(ownClasses(data.components?.[bodyOf(path)])), ...Object.keys(data.classes || {}), ...visible(data, libs).classes.keys()];

/** Where style `name`, read at `path`, is defined: its component's own, else the document's; `{owner, body, at}` or null. */
export function styleHome(data, path, name) {
  const comp = bodyOf(path);
  const own = ownClasses(data.components?.[comp]);
  if (Object.hasOwn(own, name)) return { owner: comp, body: own[name], at: ["components", comp, "classes", name] };
  if (isObj(data.classes) && Object.hasOwn(data.classes, name)) return { owner: null, body: data.classes[name], at: ["classes", name] };
  return null;
}

/** A component, as hover shows it: its qualified name and library, its parameters and what an instance takes. */
export function componentDoc(name, def, seen = null) {
  const rows = Object.entries(paramsOf(def)).map(([p, d]) => `- \`${p}\`: ${shown(d)}`);
  const title = seen ? `**${seen.qualified}** · component of ${seen.lib.lib}@${seen.lib.version}` : `**${name}** · component`;
  return [title, rows.length ? rows.join("\n") : "no parameters",
    "`id` scopes every state key, verb and id inside; `width`, `height`, `min-*`, `max-*`, `grow`, `span`, `at`, `hidden` and `when` place it."].join("\n\n");
}

/** Completion items for a key of an instance node: its undeclared-yet parameters, `id` and the placement keys. */
export function instanceKeys(def, present, item) {
  const params = Object.entries(paramsOf(def)).filter(([p]) => !present.includes(p))
    .map(([p, d]) => item(p, CompletionItemKind.Property, { detail: shown(d).replaceAll("`", "") }));
  const own = ["id", ...PLACEMENT].filter((k) => !present.includes(k)).map((k) => item(k, CompletionItemKind.Field));
  return [...params, ...own];
}

/** Completion items for a `{"param": …}` inside component `name`'s body. */
export const paramNames = (data, name, item) => Object.entries(paramsOf(data.components?.[name]))
  .map(([p, d]) => item(JSON.stringify(p), CompletionItemKind.Variable, { detail: shown(d).replaceAll("`", "") }));

/** Hover markdown for a spot on the JSON path `path` (the key or value under the cursor). */
export function componentHover(data, path, atKey, libs = []) {
  const key = path[path.length - 1];
  const inst = instanceAt(data, path.slice(0, -1), libs);
  if (inst && key === "type" && !atKey) return componentDoc(inst[0], inst[1], inst[3]);
  if (inst && atKey && key in paramsOf(inst[1])) return `**${key}** · parameter of \`${inst[0]}\`, ${shown(paramsOf(inst[1])[key])}`;
  const body = bodyOf(path);
  if (body && key === "param" && !atKey) {
    const name = valueAt(data, path);
    return `**${name}** · parameter of \`${body}\`, ${name in paramsOf(data.components[body]) ? shown(paramsOf(data.components[body])[name]) : "not declared"}`;
  }
  return null;
}

/** A library component's file and the JSON path in it a definition lies at, for the spot at `path`, or null. */
export function libDefinition(data, path, atKey, libs = []) {
  const key = path[path.length - 1];
  const inst = instanceAt(data, path.slice(0, -1), libs);
  const file = inst?.[3]?.lib.files?.[inst[3].name];
  if (!file || !(key === "type" || atKey)) return null;
  return { file, at: key === "type" ? [] : ["params", key] };
}

/** The tree node a definition lies at, for the spot at `path`: a component's name, one of its params, or a style. */
export function definitionNode(tree, data, path, atKey) {
  const key = path[path.length - 1];
  const comps = val(tree, "components");
  const inst = instanceAt(data, path.slice(0, -1));
  if (inst && key === "type") return prop(comps, inst[0])?.children[0];   // XML's tag name maps onto the key
  if (inst && atKey) return prop(val(val(comps, inst[0]), "params"), key)?.children[0];
  const body = bodyOf(path);
  if (body && key === "param" && !atKey) return prop(val(val(comps, body), "params"), valueAt(data, path))?.children[0];
  const name = !atKey && isStyleRef(path) && valueAt(data, path);
  const home = typeof name === "string" && styleHome(data, path, name);
  return home ? prop(home.at.slice(0, -1).reduce((n, seg) => val(n, seg), tree), name)?.children[0] : undefined;
}
