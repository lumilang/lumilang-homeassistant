/* The dashboard card's editor (HA-110): choose a screen by its picture, then say which devices it shows. Loaded when
 * the card's dialog opens. The pictures are the cards themselves, drawn with this home's devices. */
const PICTURED = ["lights", "blinds", "heating", "music", "room", "printer"];

/* `photos`, `talk`: photos.js and talk.js, which the editor has too. */
export function defineEditor(fit, Card, { photos, talk }) {
    if (customElements.get("lumilang-card-editor")) return;

    customElements.define("lumilang-card-editor", class extends HTMLElement {
        constructor() {
            super();
            this.attachShadow({ mode: "open" });
            this.find = "";
            this.photos = [];   // beside the sentence, until it is sent (HA-320)
        }

        connectedCallback() { if (this.config) this.draw(); }

        /* The dialog closed: an AI that still draws for it stops. */
        disconnectedCallback() {
            this.unmake?.();
            this.turn?.done("stopped");
            this.unmake = this.busy = this.run = null;
        }

        setConfig(config) {
            const own = JSON.stringify(config) === JSON.stringify(this.config);
            if (!this.config) {
                const { ready, entities } = config;
                this.fresh = JSON.stringify({ ready, entities }) === Card.offered;
                Card.offered = null;
            }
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
            fit.printersOf(this.h).then((found) => { this.printers = found; if (found.length && !this.busy) this.draw(); }, () => {});
            this.h.callWS({ type: "lumilang/draft/agents" }).then((r) => { this.ai = r; if (!this.busy) this.draw(); }, () => {});   // an administrator's
            // The list is an administrator's; anyone else who may edit a dashboard still has the ready screens.
            const [designs, files] = await Promise.all([this.h.callWS({ type: "lumilang/designs/list" }).then((r) => r.designs ?? r, () => []), this.h.callWS({ type: "lumilang/screens/list" }).then((r) => r.screens, () => [])]);
            this.mine = [...designs.map((d) => ({ name: d.name, config: { screen: d.design_id ?? d.id } })), ...files.map((f) => ({ name: fit.fileName(f.file), config: fit.fileCard(f) }))];
            this.draw();
        }

        change(config) {
            this.config = config;
            this.dispatchEvent(new CustomEvent("config-changed", { bubbles: true, composed: true, detail: { config } }));
            this.draw();
        }

        /* A card's own keys go with the choice; where it stands on the dashboard stays. */
        rest() {
            const { screen, file, ready, entities, panel_id: _p, mirror: _m, page: _g, ...rest } = this.config;
            return rest;
        }

        draw() {
            if (!this.say || !this.config) return;
            const c = this.config, chosen = c.screen || c.file || c.ready, field = this.shadowRoot.activeElement;
            this.typing = field?.matches("textarea") ? [field.selectionStart, field.selectionEnd] : null;   // a limit may be read meanwhile
            this.shadowRoot.innerHTML = `<style>
                :host { display: block; position: relative; color: var(--primary-text-color); font-size: 14px; line-height: 1.4; }
                h3 { margin: 20px 0 8px; font-size: 16px; font-weight: 500; } h4 { margin: 16px 0 8px; font-size: 14px; font-weight: 500; color: var(--secondary-text-color); }
                .find { width: 100%; box-sizing: border-box; height: 48px; padding: 0 12px; font: inherit; border-radius: 8px; border: 1px solid var(--outline-color, var(--divider-color));
                    background: var(--card-background-color); color: inherit; }
                textarea { width: 100%; box-sizing: border-box; min-height: 76px; padding: 12px; font: inherit; border-radius: 8px; border: 1px solid var(--outline-color, var(--divider-color));
                    background: var(--card-background-color); color: inherit; resize: vertical; } textarea:focus-visible, .find:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -1px; }
                .act { display: flex; align-items: center; gap: 12px; margin: 8px 0; flex-wrap: wrap; } .act .lead { margin: 0; flex: 1; min-width: 180px; font-size: 12px; }
                .go { min-height: 40px; padding: 0 20px; border: 0; border-radius: 20px; background: var(--primary-color); color: var(--text-primary-color, #fff); font: inherit; font-weight: 500; cursor: pointer; }
                .go[disabled] { opacity: .45; cursor: default; } .eg { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0; }
                .eg button { min-height: 44px; padding: 8px 14px; border-radius: 22px; border: 1px solid var(--outline-color, var(--divider-color)); background: none; color: inherit; font: inherit; text-align: left; cursor: pointer; }
                .eg button:hover { border-color: var(--primary-color); } .said { padding: 12px; border-radius: 8px; background: var(--secondary-background-color); margin: 8px 0; }
                select { min-height: 40px; padding: 0 8px; border-radius: 8px; border: 1px solid var(--outline-color, var(--divider-color)); background: var(--card-background-color); color: inherit; font: inherit; }
                .try { position: absolute; left: 0; top: 0; transform: scale(.01); transform-origin: 0 0; opacity: 0; pointer-events: none; }
                .now { margin: 8px 0 16px; }
                .use { margin-bottom: 12px; } .use small { display: block; margin: 4px 0 0 12px; color: var(--secondary-text-color); }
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
                .head { display: flex; align-items: center; justify-content: space-between; margin-top: 12px; } .head h3 { margin: 0; } .lead { color: var(--secondary-text-color); margin: 0 0 8px; }
                .photos { display: flex; flex-wrap: wrap; gap: 12px; list-style: none; margin: 8px 0; padding: 8px 8px 0 0; } .photos li { position: relative; }
                .photos img, .pics img { display: block; width: 64px; height: 64px; object-fit: cover; border-radius: 8px; border: 1px solid var(--divider-color); }
                .photos button { position: absolute; top: -20px; right: -20px; width: 44px; height: 44px; padding: 0; border: 0; background: none; cursor: pointer; display: grid; place-items: center; }
                .photos button span { width: 24px; height: 24px; line-height: 22px; text-align: center; border-radius: 50%; border: 1px solid var(--divider-color); box-sizing: border-box; background: var(--card-background-color); color: var(--primary-text-color); font-size: 16px; }
                .photos button:focus-visible span { outline: 2px solid var(--primary-color); }
                .talk { list-style: none; margin: 8px 0; padding: 0; display: grid; gap: 16px; } .talk li { display: grid; gap: 8px; }
                .talk .me, .talk .ai { max-width: 88%; box-sizing: border-box; padding: 10px 14px; border-radius: 14px; display: grid; gap: 4px; overflow-wrap: anywhere; white-space: pre-wrap; }
                .talk .me { justify-self: end; background: color-mix(in srgb, var(--primary-color) 14%, transparent); } .talk .ai { justify-self: start; justify-items: start; background: var(--secondary-background-color); }
                .talk small { color: var(--secondary-text-color); } .pics { display: flex; flex-wrap: wrap; gap: 6px; }
                label.own { display: flex; align-items: center; gap: 12px; min-height: 44px; cursor: pointer; } label.own input { width: 20px; height: 20px; margin: 0; accent-color: var(--primary-color); }
            </style><div class="body"></div>`;
            const body = this.shadowRoot.querySelector(".body");
            if (this.busy) return this.drawBusy(body);
            if (this.talking) return this.drawTalk(body);
            if (chosen && !this.fresh) this.drawChosen(body, c); else this.drawChoice(body, c);
        }

        el(tag, props = {}, ...kids) {
            const el = Object.assign(document.createElement(tag), props);
            el.append(...kids);
            return el;
        }

        drawChoice(body, c) {
            const { el } = this;
            if (this.fresh) this.drawPreview(body, c);
            if (c.panel_id || c.mirror) body.append(el("p", { className: "lead", textContent: this.say("ed_panel") }));
            if (this.earlier) {
                const back = el("button", { type: "button", className: "link", textContent: this.say("ed_keep") });
                back.onclick = () => { const { config, drawn } = this.earlier; this.earlier = this.failed = null; this.drawn = drawn; this.asked = config.screen; this.change(config); };
                body.append(back);
            }
            this.drawWish(body, "ed_wish", this.examples());
            body.append(el("h3", { textContent: this.say(this.ai ? "ed_choose" : "ed_choose_first") }));
            const find = el("input", { className: "find", type: "search", placeholder: this.say("ed_find"), value: this.find });
            find.setAttribute("aria-label", this.say("ed_find"));
            const lists = el("div");
            find.oninput = () => { this.find = find.value; this.drawLists(lists); };
            body.append(find, lists);
            this.drawLists(lists);
            body.append(el("h3", { textContent: this.say("ed_open") }), el("p", { className: "lead", textContent: this.say("ed_open_lead") }),
                el("a", { className: "link", href: "/lumilang", target: "_blank", rel: "noopener", textContent: this.say("ed_open") }));
        }

        // --- a screen from a sentence (HA-117) -------------------------------------------------

        /* Three wishes this very home could have. */
        examples() {
            const { h } = this, name = (id) => h.states[id]?.attributes.friendly_name, room = fit.bestRoom(h)?.name;
            const music = fit.devicesFor(h, "music")[0], warm = Object.keys(h.states).filter((id) => h.states[id].attributes.device_class === "temperature" || id.startsWith("climate."));
            return [room && this.say("ed_eg_room", { room }), music && this.say("ed_eg_music", { name: name(music) }), warm.length > 1 && this.say("ed_eg_warm")].filter(Boolean);
        }

        drawWish(body, title, examples = []) {
            if (!this.ai) return;
            const { el } = this;
            body.append(el("h3", { textContent: this.say(title) }));
            if (!this.ai.agents.length) {
                body.append(el("p", { className: "lead", textContent: this.say("ed_no_ai") }), el("a", { className: "link", href: "/config/integrations/dashboard", target: "_blank", textContent: this.say("ed_add_ai") }));
                return;
            }
            const wish = el("textarea", { value: this.wish || "", maxLength: 1000 }), ready = () => !!this.wish?.trim() && this.canSee !== false && !this.adding;
            const go = el("button", { type: "button", className: "go", textContent: this.say("ed_make"), disabled: !ready() });
            wish.setAttribute("aria-label", this.say(title));
            wish.oninput = () => { this.wish = wish.value; go.disabled = !ready(); };
            wish.onkeydown = (e) => { e.stopPropagation(); if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && ready()) this.make(); };
            go.onclick = () => this.make();
            if (this.failed) body.append(el("div", { className: "said", role: "status", textContent: this.failed }));
            body.append(wish);
            this.drawPhotos(body, wish);
            const typing = this.typing;
            if (typing) setTimeout(() => { wish.focus(); wish.setSelectionRange(...typing); });
            if (examples.length && !this.wish) body.append(el("div", { className: "eg" }, ...examples.map((text) => {
                const b = el("button", { type: "button", textContent: text });
                b.onclick = () => { this.wish = text; this.draw(); this.shadowRoot.querySelector("textarea").focus(); };
                return b;
            })));
            const agent = this.agent || this.ai.preferred, act = el("div", { className: "act" }, go);
            // Before and after each drawing, where the AI task's output limit is known to be too small (HA-290).
            const limit = this.limitOf(agent), name = limit?.model || this.say("ed_limit_no_model");
            const said = (v) => (v ?? 0).toLocaleString(this.h.locale?.language || "en");
            if (limit?.small) {
                // Send sent nothing: the first sentence says so, and the limit is read again until it is raised.
                const note = el("div", { className: "said", role: this.held ? "alert" : "note", tabIndex: -1 }, this.say(this.held ? "ed_limit_held" : "ed_limit", { model: name, limit: said(limit.limit) }), el("br"), this.limitDocs());
                body.append(note);
                if (this.held === "now") { this.held = true; setTimeout(() => note.focus()); }
            } else if (this.held && limit) {
                this.held = false;
                if (limit.limit) body.append(el("div", { className: "said", role: "status", textContent: this.say("ed_limit_done") }));
                if (!typing) setTimeout(() => go.focus());
            }
            if (!limit?.small && this.cut) body.append(this.limitDocs());
            if (/haiku/i.test(limit?.model ?? "")) body.append(el("p", { className: "lead" }, this.say("ed_haiku"), el("br"), this.limitDocs("ed_haiku_how", "")));
            if (this.ai.agents.length > 1) {
                const pick = el("select", {}, ...this.ai.agents.map((a) => el("option", { value: a.id, textContent: a.name, selected: a.id === agent })));
                pick.setAttribute("aria-label", this.say("ed_which_ai"));
                pick.onchange = () => { this.agent = pick.value; this.held = false; clearTimeout(this.again); this.draw(); };   // what was held was the other AI's
                act.append(pick);
            }
            act.append(el("p", { className: "lead", textContent: this.say(this.photos.length ? "ed_sends_photos" : "ed_sends", { name: this.ai.agents.find((a) => a.id === agent)?.name || agent }) }));
            body.append(act);
            if (this.kept?.turns.length) {
                const open = el("button", { type: "button", className: "link", textContent: this.say("ed_talk") });
                open.onclick = () => { this.talking = true; this.opened = null; this.draw(); this.shadowRoot.querySelector(".body button")?.focus(); };
                body.append(open);
            }
        }

        // --- photos beside the sentence (HA-320) -----------------------------------------------

        get agentNow() { return this.agent || this.ai.preferred; }

        /* Whether this AI can be given photos; null while that is unread, and with no photos. Without it nothing is sent. */
        get canSee() {
            if (!this.photos.length) return null;
            return this.readers ? !!this.readers[this.agentNow] : false;
        }

        /* `again`: only who can be given photos is asked anew, as an answer has shown that one cannot. */
        async addPhotos(files, again = false) {
            if ((!files.length && !again) || this.adding) return;
            this.adding = true;
            const got = await photos.withFiles(this.photos, files);
            Object.assign(this, { photos: got.photos, photoProblem: got.problem, adding: false });
            if (this.photos.length) this.readers = await this.h.callWS({ type: "lumilang/draft/readers", agents: this.ai.agents.map((a) => a.id) }).catch(() => ({}));
            if (!this.busy) this.draw();
        }

        drawPhotos(body, wish) {
            const { el } = this, file = el("input", { type: "file", accept: "image/*", multiple: true, hidden: true });
            const add = el("button", { type: "button", className: "link", textContent: this.say("ed_photos"), disabled: this.photos.length >= photos.MOST });
            add.onclick = () => file.click();
            file.onchange = () => this.addPhotos([...file.files]);
            wish.onpaste = (e) => { const files = photos.filesOf(e.clipboardData); if (files.length && !e.clipboardData.getData("text/plain")) { e.preventDefault(); this.addPhotos(files); } };
            wish.ondragover = (e) => { if (e.dataTransfer?.types.includes("Files")) e.preventDefault(); };
            wish.ondrop = (e) => { const files = photos.filesOf(e.dataTransfer); if (files.length) { e.preventDefault(); this.addPhotos(files); } };
            if (this.photos.length) body.append(el("ul", { className: "photos" }, ...this.photos.map((p, i) => {
                const gone = el("button", { type: "button", title: this.say("ed_photo_remove", { n: i + 1 }) }, el("span", { textContent: "×" }));
                gone.setAttribute("aria-label", gone.title);
                gone.onclick = () => { this.photos = this.photos.filter((x) => x !== p); this.photoProblem = null; this.draw(); this.shadowRoot.querySelector(".photos button, .addphoto")?.focus(); };
                return el("li", {}, el("img", { src: photos.src(p.small), alt: this.say("ed_photo", { n: i + 1 }) }), gone);
            })));
            add.classList.add("addphoto");
            body.append(add, file);
            if (this.photoProblem) body.append(el("div", { className: "said", role: "alert", textContent: this.say(`ed_photos_${this.photoProblem}`) }));
            if (this.canSee === false) {
                const name = (id) => this.ai.agents.find((a) => a.id === id)?.name || id, other = this.ai.agents.find((a) => this.readers?.[a.id]);
                const note = el("div", { className: "said", role: "alert" }, this.say(other ? "ed_blind_other" : "ed_blind", { name: name(this.agentNow), other: other?.name }), el("br"));
                const key = (text, run) => { const b = el("button", { type: "button", className: "link", textContent: text }); b.onclick = () => { run(); this.draw(); }; note.append(b); };
                if (other) key(this.say("ed_blind_use", { other: other.name }), () => { this.agent = other.id; this.held = false; });
                key(this.say("ed_photos_without"), () => { this.photos = []; });
                body.append(note);
            }
        }

        // --- the conversation about this card (HA-321) -----------------------------------------

        async loadTalk() {
            const of = this.drawn && this.config.screen, at = this.about ? { talk: this.about } : {};
            const got = of || this.about ? await this.h.callWS({ type: "lumilang/talk/get", ...(of ? { of } : {}), ...at }).catch(() => null) : null;
            if (JSON.stringify(got) === JSON.stringify(this.kept ?? null)) return;
            this.kept = got;
            if (got?.talk) this.about = got.talk;
            if (!this.busy && this.isConnected) this.draw();
        }

        drawTalk(body) {
            const { el } = this, key = (text, run, name = "link") => { const b = el("button", { type: "button", className: name, textContent: text }); b.onclick = run; return b; };
            if (this.opened) {
                const { turn, draft, rows } = this.opened, card = document.createElement("lumilang-card"), box = el("div", { className: "now" }, card);
                card.layout = "grid";
                card.setConfig({ screen: draft });
                card.hass = this.h;
                box.style.height = `${64 * rows - 8}px`;
                body.append(key(this.say("ed_talk_list"), () => { this.opened = null; this.draw(); this.shadowRoot.querySelector(`[data-turn="${turn.id}"]`)?.focus(); }), el("h3", { textContent: this.say("ed_talk_version", { n: turn.n }) }),
                    el("p", { className: "lead", textContent: turn.wish }), box, el("div", { className: "act" }, key(this.say("ed_talk_use"), () => this.useVersion(), "go")));
                return;
            }
            const when = (at) => (at ? new Date(at).toLocaleString(this.h.locale?.language, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "");
            body.append(key(this.say("ed_talk_close"), () => { this.talking = false; this.talkSaid = null; this.draw(); }), el("h3", { textContent: this.say("ed_talk") }));
            if (this.talkSaid) body.append(el("div", { className: "said", role: "alert", textContent: this.talkSaid }));
            const { turns, dropped } = this.kept ?? { turns: [] };
            if (dropped) body.append(el("p", { className: "lead", textContent: this.say("ed_talk_dropped", { n: dropped }) }));
            body.append(el("ol", { className: "talk" }, ...turns.map((x) => {
                if (x.state === "back") return el("li", {}, el("small", { textContent: `${this.say("ed_talk_back", { n: x.back })} ${when(x.at)}` }));
                const me = el("div", { className: "me" }), ai = el("div", { className: "ai" }, el("small", { textContent: x.ai || this.say("ed_talk_ai") }));
                if (x.photos?.length) me.append(el("div", { className: "pics" }, ...x.photos.map((p, i) => el("img", { src: photos.src(p), alt: this.say("ed_photo", { n: i + 1 }) }))));
                me.append(el("div", { textContent: x.wish }), el("small", { textContent: when(x.at) }));
                ai.append(el("div", { textContent: x.state === "asked" ? this.say("ed_talk_none") : x.state === "stopped" ? this.say("ed_talk_stopped") : x.said || this.say(x.state === "made" ? "ed_talk_made" : "ai_cannot") }));
                if (x.seen) ai.append(el("small", { textContent: this.say("ed_seen", { seen: x.seen }) }));
                if (x.kind) {
                    const look = key(this.say("ed_talk_look", { n: x.n }), () => this.openVersion(x));
                    look.dataset.turn = x.id;
                    ai.append(look);
                } else if (x.state === "made") ai.append(el("small", { textContent: this.say("ed_talk_lost") }));
                return el("li", {}, me, ai);
            })));
            if (!this.kept?.talk) return;
            // Deleting asks once more in its own place: a dashboard dialog has no second window.
            body.append(this.clearing ? el("div", { className: "said", role: "alert" }, this.say("ed_talk_sure"), el("br"), key(this.say("ed_talk_clear"), () => this.clearTalk()), " ", key(this.say("ed_talk_keep"), () => { this.clearing = false; this.draw(); }))
                : key(this.say("ed_talk_clear"), () => { this.clearing = true; this.draw(); }));
        }

        /* An older version drawn here; the card stays as it is until the person goes back to it. */
        async openVersion(turn) {
            const got = await this.h.callWS({ type: "lumilang/talk/open", talk: this.kept.talk, turn: turn.id, ...(this.drawn ? { draft: this.config.screen } : {}) }).catch(() => null);
            const made = got?.draft && await this.h.callWS({ type: "lumilang/draft/get", draft: got.draft }).catch(() => null);
            this.talkSaid = made ? null : this.say(got?.pages ? "ed_talk_page" : "ed_talk_lost");
            if (made) await this.look(made).catch(() => []);   // as high as its content
            this.opened = made ? { turn, draft: made.screen, rows: made.rows, made } : null;
            this.draw();
            this.shadowRoot.querySelector(".body button")?.focus();
        }

        useVersion() {
            const { turn, draft, rows, made } = this.opened;
            talk.began((m) => this.h.callWS(m), { talk: this.kept.talk, back: turn.n }).talk.then(() => this.loadTalk());
            Object.assign(this, { drawn: made, asked: draft, opened: null, talking: false, failed: null, hint: null, fresh: false });
            const { colours: _c, ...rest } = this.rest();
            this.change({ ...rest, screen: draft, grid_options: { ...rest.grid_options, columns: 12, rows } });
        }

        async clearTalk() {
            const gone = await this.h.callWS({ type: "lumilang/talk/clear", talk: this.kept.talk }).then(() => true, () => false);
            if (gone && this.drawn) Object.assign(this, { drawn: { ...this.drawn, note: "" }, hint: null });   // the AI's words on the card itself
            Object.assign(this, { clearing: false, talking: false, about: null, kept: null });
            this.draw();
            this.loadTalk();
        }

        /* Asked once for each AI task, and every few seconds while Send waits for more; null while unread. Where Home
         * Assistant does not tell it, nothing is said and nothing stopped. */
        limitOf(agent) {
            this.limits ??= {};
            if (!(agent in this.limits)) {
                this.limits[agent] = null;
                this.readLimit(agent);
            }
            return this.limits[agent];
        }

        readLimit(agent) {
            clearTimeout(this.again);
            this.h.callWS({ type: "lumilang/draft/limit", agent }).then((r) => {
                const was = this.limits[agent];
                this.limits[agent] = r;
                if (!this.busy && (r.small || r.model || this.held) && JSON.stringify(was) !== JSON.stringify(r)) this.draw();
            }, () => {}).finally(() => {
                if (this.held && this.isConnected) this.again = setTimeout(() => this.readLimit(this.agent || this.ai.preferred), 4000);
            });
        }

        limitDocs(key = "ed_limit_how", at = "#token-limit") {
            const de = (this.h.locale?.language || "en").startsWith("de") ? "/de" : "";
            return this.el("a", { className: "link", href: `https://lumilang.ai${de}/home-assistant/ai/${at}`, target: "_blank", rel: "noopener", textContent: this.say(key) });
        }

        drawBusy(body) {
            const { el } = this, stop = el("button", { type: "button", className: "link", textContent: this.say("ed_stop") });
            stop.onclick = () => this.stop();
            this.told = el("div", { textContent: this.say(`ed_step_${this.busy}`) });
            const wait = document.createElement("ha-spinner");
            wait.size = "small";
            body.append(el("h3", { textContent: this.wish }), el("div", { className: "act", role: "status" }, wait, this.told, stop));
        }

        stop() {
            this.unmake?.();
            this.turn?.done("stopped").then(() => this.loadTalk());
            this.unmake = this.busy = null;
            this.draw();
        }

        /* One ask. `faults`: what the browser found in the drawing, for the one time it is mended. */
        async make(faults) {
            // The answer would mostly be cut off and billed: nothing is sent, and the note says why (HA-290).
            const agent = this.agent || this.ai.preferred;
            if (!faults && this.limitOf(agent)?.small) {
                this.held = "now";
                this.draw();
                return this.readLimit(agent);
            }
            const chosen = faults?.screen ?? (this.drawn ? this.config.screen : null), from = this.config.ready && !this.fresh;
            this.failed = this.cut = null;
            this.busy = faults ? "correcting" : "drawing";
            this.draw();
            const wish = faults?.wish ?? this.wish.trim(), run = this.run = {}, shots = this.photos;
            if (!faults) this.turn = talk.began((m) => this.h.callWS(m), { ...(chosen ? { of: chosen } : {}), ...(this.about ? { talk: this.about } : {}), wish, ai: this.ai.agents.find((a) => a.id === agent)?.name || agent,
                ...(shots.length ? { photos: shots.map((p) => p.small) } : {}) });
            const turn = this.turn;
            turn.talk.then((id) => { if (id) this.about = id; });
            const end = (key, vars) => { this.unmake?.(); this.unmake = this.busy = null; this.failed = key && this.say(key, vars); turn.done("failed", { said: this.failed }).then(() => this.loadTalk()); if (key === "ai_blind") this.addPhotos([], true); this.cut = key === "ai_cut_off" || key === "ai_unfinished"; this.draw(); };
            const off = this.h.connection.subscribeMessage(async (ev) => {
                if (run !== this.run || !this.busy) return;
                if (ev.step) { this.busy = ev.step; this.told.textContent = this.say(`ed_step_${ev.step}`); return; }
                // A mending that fails leaves the drawing it was to mend, shown as a try that did not succeed.
                if (ev.made && shots.length) ev.made.saw = ev.made.seen || faults?.saw || "";
                if (ev.failed) return faults ? this.take(faults, "ed_flawed") : end(ev.failed, ev.with);
                const bad = await this.checked(ev.made);
                if (run !== this.run || !this.busy) return;
                this.unmake?.();
                if (bad?.length && !ev.made.mended && !faults) return this.make({ ...ev.made, wish, faults: bad });
                this.take(ev.made, bad ? bad.length > 0 && "ed_flawed" : "ed_unchecked");
            }, { type: "lumilang/draft/make", wish, width: 460, language: this.h.locale?.language || "en", agent: this.agent || this.ai.preferred,
                ...(chosen ? { draft: chosen } : from ? { ready: this.config.ready, entities: this.config.entities ?? [], ...(this.place ? { grid_options: this.place } : {}) } : {}), ...(faults ? { faults: faults.faults } : {}), ...(shots.length ? { photos: shots.map((p) => p.full) } : {}) }, { resubscribe: false });
            this.unmake = () => off.then((f) => f()).catch(() => {});
            off.catch((e) => end("ai_failed", { reason: e?.message || String(e) }));
        }

        /* Where the person put the ready card, as far as a way back has to know it. */
        get place() {
            const { columns, rows } = this.config.grid_options ?? {}, given = Object.entries({ columns, rows }).filter(([, v]) => v !== undefined);
            return given.length ? Object.fromEntries(given) : null;
        }

        /* `but`: what is said over the sentence, such as that something is still cut off or too small (HA-117). */
        take(made, but = null) {
            this.unmake?.();
            this.unmake = this.busy = null;
            this.failed = but ? this.say(but) : null;
            this.cut = null;
            this.wish = "";
            this.drawn = made;
            this.earlier = null;
            this.fresh = false;
            this.hint = [made.saw ? this.say("ed_seen", { seen: made.saw }) : made.saw === "" && this.say("ed_unseen"), made.unshared?.length && this.say("ed_unshared", { name: made.unshared.join(", ") })].filter(Boolean).join(" ") || null;
            this.photos = [];
            this.turn?.done("made", { draft: made.screen, ...(made.note ? { said: made.note } : {}), ...(made.saw ? { seen: made.saw } : {}) }).then(() => this.loadTalk());
            const { colours: _c, ...rest } = this.rest();
            this.change({ ...rest, screen: made.screen, grid_options: { ...rest.grid_options, columns: 12, rows: made.rows } });
            this.drawnOf(made.screen);
        }

        /* What `look` finds; null where the page cannot draw it. A tab nobody sees draws nothing: it is looked at later. */
        async checked(made) {
            for (;;) {
                if (document.hidden) await new Promise((r) => document.addEventListener("visibilitychange", r, { once: true }));
                let away = false;
                const left = () => { away = true; };
                document.addEventListener("visibilitychange", left);
                try { return await this.look(made); } catch { if (!away) return null; } finally { document.removeEventListener("visibilitychange", left); }
            }
        }

        /* Draw it out of sight as wide as a dashboard column and as a phone, as high as its content asks for, and say
         * what does not fit. */
        async look(made) {
            for (let again = true; ; again = false) {
                const h = 64 * made.rows - 8, trees = [];   // a card of whole devices: the server knows its rows
                for (const w of [460, 360]) trees.push([w, await this.treeAt(made.screen, w, h)]);
                const rows = made.measured ? made.rows : Math.max(...trees.map(([, tree]) => fit.rowsOf(tree)));
                if (again && rows !== made.rows) { made.rows = rows; continue; }
                return trees.flatMap(([w, tree]) => fit.faultsOf(tree, w, h)).slice(0, 12);
            }
        }

        async treeAt(screen, w, h) {
            const card = document.createElement("lumilang-card"), box = this.el("div", { className: "try" }, card);
            Object.assign(box.style, { width: `${w}px`, height: `${h}px` });
            card.layout = "grid";
            card.setConfig({ screen });
            card.hass = this.h;
            this.shadowRoot.append(box);
            try { return await card.drawnTree(8000); } finally { box.remove(); }
        }

        /* What a drawn screen uses; null for one made otherwise. */
        async drawnOf(screen, back = false) {
            const made = await this.h.callWS({ type: "lumilang/draft/get", draft: screen, back }).catch(() => null);
            if (back) this.failed = this.hint = null;
            if (back && made?.ready) {   // the ready card this one was made from, as it was
                const { ready, entities, grid_options } = made.ready, { grid_options: _g, colours: _c, ...rest } = this.rest();
                this.drawn = this.asked = null;
                this.loadTalk();
                this.change({ ...rest, ready, entities, ...(grid_options ? { grid_options } : {}) });
                return;
            }
            this.asked = made?.screen ?? screen;
            if (back && made) await this.look(made).catch(() => []);   // as high as this step's content, not the last one's
            this.drawn = made;
            this.loadTalk();
            if (back && made) { this.change({ ...this.config, screen: made.screen, grid_options: { ...this.config.grid_options, rows: made.rows } }); return; }
            this.draw();
        }

        drawDrawn(body) {
            const { el, drawn } = this;
            if (drawn.note) body.append(el("p", { className: "lead", textContent: drawn.note }));
            if (this.hint) body.append(el("div", { className: "said", textContent: this.hint }));
            this.drawWish(body, "ed_change");
            if (drawn.back) {
                const back = el("button", { type: "button", className: "link", textContent: this.say("ed_back") });
                back.onclick = () => this.drawnOf(this.config.screen, true);
                body.append(back);
            }
            body.append(el("h4", { textContent: this.say("ed_uses") }), ...drawn.uses.map(({ entity, does }) => {
                const pick = document.createElement("ha-selector");
                Object.assign(pick, { hass: this.h, selector: { entity: { domain: entity.split(".")[0] } }, value: entity, required: true });
                pick.addEventListener("value-changed", async (e) => {
                    e.stopPropagation();
                    const now = e.detail.value && await this.h.callWS({ type: "lumilang/draft/connect", draft: this.config.screen, old: entity, new: e.detail.value }).catch(() => null);
                    this.hint = now && !now.unfit ? now.words_for && this.say("ed_words", { name: now.words_for }) : this.say("ed_unfit");
                    if (now && !now.unfit) { this.drawn = now; this.asked = now.screen; this.change({ ...this.config, screen: now.screen }); } else this.draw();
                });
                const can = does.map((d) => this.say(`does_${d}`)).join(", ");
                return el("div", { className: "use" }, pick, el("small", { textContent: can ? this.say("ed_does", { what: can }) : this.say("ed_shows") }));
            }));
        }

        drawLists(into) {
            const { el } = this, want = this.find.trim().toLowerCase(), fits = (s) => s.toLowerCase().includes(want);
            into.replaceChildren();
            const ready = PICTURED.map((id) => ({ id, name: this.say(`ready_${id}`), entities: fit.devicesFor(this.h, id) }))
                .map((r) => (r.id === "printer" && this.printers?.length ? { ...r, ...this.printers[0].config } : r)).filter((r) => fits(r.name));
            // What this home can use comes first; what it lacks a device for says which.
            ready.sort((a, b) => Boolean(b.entities.length) - Boolean(a.entities.length));
            if (ready.length) into.append(el("h4", { textContent: this.say("ed_ready") }), el("div", { className: "grid" }, ...ready.map((r) => this.tile(r.name,
                r.entities.length ? { ready: r.id, entities: r.entities, ...(r.grid_options && { grid_options: r.grid_options }) } : null, r.entities.length ? "" : this.say("ed_needs", { what: this.say(`needs_${r.id}`) })))));
            const mine = (this.mine || []).filter((d) => fits(d.name));
            if (mine.length) into.append(el("h4", { textContent: this.say("ed_mine") }), el("div", { className: "grid" }, ...mine.map((d) => this.tile(d.name, d.config, ""))));
            if (!ready.length && !mine.length) into.append(el("p", { className: "lead", textContent: this.say("ed_nothing") }));
        }

        tile(name, config, needs) {
            const { el } = this, shot = el("div", { className: config ? "shot" : "none", textContent: config ? "" : needs });
            if (config) {
                const card = document.createElement("lumilang-card");
                card.layout = "grid";
                card.setConfig(config);
                card.hass = this.h;
                const high = 64 * (Number(config.grid_options?.rows) || card.getGridOptions().rows) - 8, k = Math.min(0.6, 132 / high), whole = el("div", {}, card);   // all of it, however tall
                Object.assign(whole.style, { height: `${high}px`, width: `${100 / k}%`, transform: `scale(${k})` });
                shot.append(whole);
            }
            const pick = el("button", { type: "button", className: "pick", disabled: !config }, shot, el("div", { className: "name", textContent: name }));
            pick.onclick = () => { this.fresh = false; this.about = this.kept = null; this.photos = []; this.wish = ""; this.failed = null; this.change({ ...this.rest(), ...config }); };
            return pick;
        }

        drawChosen(body, c) {
            const { el } = this;
            if (c.screen && this.asked !== c.screen) { this.asked = c.screen; this.drawn = null; this.drawnOf(c.screen); }
            const name = c.ready ? this.say(`ready_${c.ready}`) : this.drawn?.title || (c.file ? fit.fileName(c.file) : (this.mine || []).find((d) => d.config.screen === c.screen)?.name) || "";
            const again = el("button", { type: "button", className: "link", textContent: this.say("ed_another") });
            again.onclick = () => { this.earlier = { config: this.config, drawn: this.drawn }; this.find = this.wish = ""; this.failed = this.hint = this.drawn = this.asked = this.about = this.kept = null; this.photos = []; const { colours: _c, grid_options: _o, ...rest } = this.rest(); this.config = rest; this.draw(); };
            body.append(el("div", { className: "head" }, el("h3", { textContent: name }), again));
            this.drawPreview(body, c);
            if (c.ready === "printer") this.drawPrinters(body, c);
            else if (c.ready) { this.drawWish(body, "ed_change"); this.drawDevices(body, c); }
            if (this.drawn && c.screen) this.drawDrawn(body);
            const own = el("input", { type: "checkbox", checked: c.colours === "own" });
            own.onchange = () => { const { colours: _c, ...rest } = this.config; this.change(own.checked ? { ...rest, colours: "own" } : rest); };
            if (c.screen || c.file) body.append(el("label", { className: "own" }, own, this.say("ed_colours")));
            if (c.screen) body.append(el("a", { className: "link", href: `/lumilang/design/${c.screen}`, target: "_blank", rel: "noopener", textContent: this.say("ed_open") }));
        }

        /* Home Assistant's own picture of the card stands under all of this on a narrow page: there it is here too. */
        drawPreview(body, c) {
            if (!matchMedia("(max-width: 1000px)").matches) return;
            const { el } = this, card = document.createElement("lumilang-card");
            card.layout = "grid";
            card.setConfig(c);
            card.hass = this.h;
            const rows = Number(c.grid_options?.rows) || card.getGridOptions().rows, box = el("div", { className: "now" }, card);
            box.style.height = `${64 * rows - 8}px`;
            body.append(box);
        }

        /* Which printer, where the home has more than one. */
        drawPrinters(body, c) {
            if (!(this.printers?.length > 1)) return;
            const { el } = this, pick = el("select", {}, ...this.printers.map((p) => el("option", { value: p.entity, textContent: p.name, selected: p.entity === c.entities?.[0] })));
            pick.setAttribute("aria-label", this.say("ready_printer"));
            pick.onchange = () => this.change({ ...this.config, entities: [pick.value] });
            body.append(el("h4", { textContent: this.say("ready_printer") }), pick);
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
