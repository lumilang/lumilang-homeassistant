/* The dashboard card's editor (HA-110): choose a screen by its picture, then say which devices it shows. Loaded when
 * the card's dialog opens. The pictures are the cards themselves, drawn with this home's devices. */
const PICTURED = ["lights", "blinds", "heating", "music", "room"];

export function defineEditor(fit, Card) {
    if (customElements.get("lumilang-card-editor")) return;

    customElements.define("lumilang-card-editor", class extends HTMLElement {
        constructor() {
            super();
            this.attachShadow({ mode: "open" });
            this.find = "";
        }

        setConfig(config) {
            const own = JSON.stringify(config) === JSON.stringify(this.config);
            this.config = config;
            if (!own) this.draw();
        }

        set hass(hass) {
            const first = !this.h;
            this.h = hass;
            if (first) this.start(); else for (const el of this.shadowRoot.querySelectorAll("ha-selector, lumilang-card")) el.hass = hass;
        }

        async start() {
            const lang = (this.h.locale?.language || "en").split("-")[0];
            const all = await Card.texts();
            this.say = (key, vars = {}) => Object.entries(vars).reduce((s, [k, v]) => s.replace(`{${k}}`, v), (all[lang] || all.en)[key] || all.en[key]);
            this.draw();
            // The list is an administrator's; anyone else who may edit a dashboard still has the ready screens.
            this.mine = await this.h.callWS({ type: "lumilang/designs/list" }).then((r) => r.designs ?? r, () => []);
            this.draw();
        }

        change(config) {
            this.config = config;
            this.dispatchEvent(new CustomEvent("config-changed", { bubbles: true, composed: true, detail: { config } }));
            this.draw();
        }

        /* A card's own keys go with the choice; where it stands on the dashboard stays. */
        kept() {
            const { screen, ready, entities, panel_id: _p, mirror: _m, page: _g, ...rest } = this.config;
            return rest;
        }

        draw() {
            if (!this.say || !this.config) return;
            const c = this.config, chosen = c.screen || c.ready;
            this.shadowRoot.innerHTML = `<style>
                :host { display: block; color: var(--primary-text-color); font-size: 14px; line-height: 1.4; }
                h3 { margin: 20px 0 8px; font-size: 16px; font-weight: 500; } h4 { margin: 16px 0 8px; font-size: 14px; font-weight: 500; color: var(--secondary-text-color); }
                .find { width: 100%; box-sizing: border-box; height: 48px; padding: 0 12px; font: inherit; border-radius: 8px; border: 1px solid var(--outline-color, var(--divider-color));
                    background: var(--card-background-color); color: inherit; }
                .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 12px; }
                .pick { position: relative; display: flex; flex-direction: column; padding: 0; border-radius: 12px; border: 1px solid var(--outline-color, var(--divider-color)); overflow: hidden;
                    background: var(--secondary-background-color); color: inherit; font: inherit; text-align: left; cursor: pointer; }
                .pick:hover, .pick:focus-visible { border-color: var(--primary-color); outline: none; box-shadow: 0 0 0 1px var(--primary-color); }
                .pick[disabled] { cursor: default; opacity: .6; box-shadow: none; border-color: var(--divider-color); }
                .shot { height: 132px; overflow: hidden; pointer-events: none; background: var(--ha-card-background, var(--card-background-color)); }
                .shot > div { transform-origin: 0 0; }
                .name { padding: 10px 12px; background: var(--card-background-color); } .name small { display: block; color: var(--secondary-text-color); }
                .none { height: 132px; display: grid; place-items: center; color: var(--secondary-text-color); padding: 12px; box-sizing: border-box; text-align: center; }
                .row { display: flex; align-items: center; gap: 4px; margin-bottom: 8px; } .row ha-selector { flex: 1; min-width: 0; }
                .icon { width: 44px; height: 44px; border: 0; border-radius: 50%; background: none; color: var(--secondary-text-color); font-size: 22px; cursor: pointer; }
                .link { display: inline-flex; align-items: center; min-height: 44px; padding: 0 12px; margin-left: -12px; border: 0; border-radius: 22px; background: none; color: var(--primary-color);
                    font: inherit; font-weight: 500; cursor: pointer; text-decoration: none; }
                .link:hover, .icon:hover { background: color-mix(in srgb, currentColor 10%, transparent); }
                .head { display: flex; align-items: center; justify-content: space-between; } .lead { color: var(--secondary-text-color); margin: 0 0 8px; }
                label.own { display: flex; align-items: center; gap: 12px; min-height: 44px; cursor: pointer; } label.own input { width: 20px; height: 20px; margin: 0; accent-color: var(--primary-color); }
            </style><div class="body"></div>`;
            const body = this.shadowRoot.querySelector(".body");
            if (chosen) this.drawChosen(body, c); else this.drawChoice(body, c);
        }

        el(tag, props = {}, ...kids) {
            const el = Object.assign(document.createElement(tag), props);
            el.append(...kids);
            return el;
        }

        drawChoice(body, c) {
            const { el } = this;
            if (c.panel_id || c.mirror) body.append(el("p", { className: "lead", textContent: this.say("ed_panel") }));
            body.append(el("h3", { textContent: this.say("ed_choose_first") }));
            const find = el("input", { className: "find", type: "search", placeholder: this.say("ed_find"), value: this.find });
            find.setAttribute("aria-label", this.say("ed_find"));
            const lists = el("div");
            find.oninput = () => { this.find = find.value; this.drawLists(lists); };
            body.append(find, lists);
            this.drawLists(lists);
            body.append(el("h3", { textContent: this.say("ed_open") }), el("p", { className: "lead", textContent: this.say("ed_open_lead") }),
                el("a", { className: "link", href: "/lumilang", target: "_blank", rel: "noopener", textContent: this.say("ed_open") }));
        }

        drawLists(into) {
            const { el } = this, want = this.find.trim().toLowerCase(), fits = (s) => s.toLowerCase().includes(want);
            into.replaceChildren();
            const ready = PICTURED.map((id) => ({ id, name: this.say(`ready_${id}`), entities: fit.devicesFor(this.h, id) })).filter((r) => fits(r.name));
            // What this home can use comes first; what it lacks a device for says which.
            ready.sort((a, b) => Boolean(b.entities.length) - Boolean(a.entities.length));
            if (ready.length) into.append(el("h4", { textContent: this.say("ed_ready") }), el("div", { className: "grid" }, ...ready.map((r) => this.tile(r.name,
                r.entities.length ? { ready: r.id, entities: r.entities } : null, r.entities.length ? "" : this.say("ed_needs", { what: this.say(`needs_${r.id}`) })))));
            const mine = (this.mine || []).filter((d) => fits(d.name));
            if (mine.length) into.append(el("h4", { textContent: this.say("ed_mine") }), el("div", { className: "grid" }, ...mine.map((d) => this.tile(d.name, { screen: d.design_id ?? d.id }, ""))));
            if (!ready.length && !mine.length) into.append(el("p", { className: "lead", textContent: this.say("ed_nothing") }));
        }

        tile(name, config, needs) {
            const { el } = this, shot = el("div", { className: config ? "shot" : "none", textContent: config ? "" : needs });
            if (config) {
                const card = document.createElement("lumilang-card");
                card.layout = "grid";
                card.setConfig(config);
                card.hass = this.h;
                const high = 64 * card.getGridOptions().rows - 8, k = Math.min(0.6, 132 / high), whole = el("div", {}, card);   // all of it, however tall
                Object.assign(whole.style, { height: `${high}px`, width: `${100 / k}%`, transform: `scale(${k})` });
                shot.append(whole);
            }
            const pick = el("button", { type: "button", className: "pick", disabled: !config }, shot, el("div", { className: "name", textContent: name }));
            pick.onclick = () => this.change({ ...this.kept(), ...config });
            return pick;
        }

        drawChosen(body, c) {
            const { el } = this;
            const name = c.ready ? this.say(`ready_${c.ready}`) : (this.mine || []).find((d) => (d.design_id ?? d.id) === c.screen)?.name || "";
            const again = el("button", { type: "button", className: "link", textContent: this.say("ed_another") });
            again.onclick = () => { this.find = ""; const { colours: _c, ...rest } = this.kept(); this.config = rest; this.draw(); };
            body.append(el("div", { className: "head" }, el("h3", { textContent: name }), again));
            if (c.ready) this.drawDevices(body, c);
            const own = el("input", { type: "checkbox", checked: c.colours === "own" });
            own.onchange = () => { const { colours: _c, ...rest } = this.config; this.change(own.checked ? { ...rest, colours: "own" } : rest); };
            if (c.screen) body.append(el("label", { className: "own" }, own, this.say("ed_colours")),
                el("a", { className: "link", href: `/lumilang/design/${c.screen}`, target: "_blank", rel: "noopener", textContent: this.say("ed_open") }));
        }

        drawDevices(body, c) {
            const { el } = this, ids = c.entities || [], most = c.ready === "room" ? 6 : fit.READY[c.ready][1];
            const domain = c.ready === "room" ? ["light", "cover", "climate", "media_player"] : [fit.READY[c.ready][0]];
            const set = (entities) => this.change({ ...this.config, entities });
            body.append(el("h4", { textContent: this.say("ed_devices") }));
            const row = (id, i) => {
                const pick = document.createElement("ha-selector");
                Object.assign(pick, { hass: this.h, selector: { entity: { domain, exclude_entities: ids.filter((x) => x !== id) } }, value: id, required: false });
                pick.addEventListener("value-changed", (e) => {
                    e.stopPropagation();
                    const v = e.detail.value;
                    set(i === ids.length ? (v ? [...ids, v] : ids) : v ? ids.map((x, j) => (j === i ? v : x)) : ids.filter((_, j) => j !== i));
                });
                return el("div", { className: "row" }, pick);
            };
            body.append(...ids.map(row));
            if (ids.length < most) {
                if (ids.length) body.append(el("h4", { textContent: this.say("ed_add") }));
                body.append(row(undefined, ids.length));
            }
        }
    });
}
