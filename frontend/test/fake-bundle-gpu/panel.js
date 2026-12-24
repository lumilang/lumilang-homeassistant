/* The fake bundle's panel.js (../fake-bundle) in a bundle that carries the GPU drawing modes (display-fleet WEB-109): each
 * start records whether it was given render.list.wasm, and each drawMode() call. */
import { startPanel as plain } from "../fake-bundle/panel.js";

export const listed = [];
export const modes = [];
export async function startPanel(options) {
    listed.push(!!options.listModule);
    const panel = await plain(options);
    return { ...panel, exactWhy: "", drawMode: (mode) => modes.push(mode), paint() {} };
}
