/* A stand-in for the bundle's draw_mode.js (display-fleet tools/websim/draw_mode.js): the choice per view in localStorage, and
 * the switch as one button per mode. */
const key = (view) => `lumilang-draw-mode:${view}`;
export const chosenMode = (view) => localStorage.getItem(key(view)) || "exact";
export const rememberMode = (mode, view) => localStorage.setItem(key(view), mode);
export function modeSwitch(host, { view, onChange, names, label }) {
    const group = Object.assign(document.createElement("span"), { className: "drawmode", title: label });
    for (const mode of ["accelerated", "exact", "diff"]) {
        const button = Object.assign(document.createElement("button"), { type: "button", textContent: names[mode] });
        button.dataset.mode = mode;
        button.setAttribute("aria-checked", String(mode === chosenMode(view)));
        button.onclick = () => { rememberMode(mode, view); onChange(mode); };
        group.append(button);
    }
    const note = Object.assign(document.createElement("em"), { className: "drawmode-note" });
    group.append(note);
    host.append(group);
    return { mode: () => chosenMode(view), explain(why) { note.textContent = why; } };
}
