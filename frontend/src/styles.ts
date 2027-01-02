/* The Designs page's styles: HA's CSS variables only (docs/ux/look.md), so it follows the user's theme and dark mode.
 * The glass is the panel's own look, not HA's, so it is mixed from black and white rather than taken from the theme. */
export const css = `
:host([mode="light"]) { color-scheme: light; }
:host([mode="dark"]) { color-scheme: dark; }
:host {
  --savebar: 56px;
  display: block; height: 100%; min-height: 100dvh; box-sizing: border-box;
  background: var(--primary-background-color); color: var(--primary-text-color);
  font-family: inherit; font-size: 14px; line-height: 1.4; -webkit-font-smoothing: antialiased;
  --df-sel: color-mix(in srgb, var(--primary-color) 14%, transparent);
  --df-hover: color-mix(in srgb, var(--primary-text-color) 5%, transparent);
  --df-canvas: var(--secondary-background-color);
  --df-radius: var(--ha-card-border-radius, 12px);
  --df-shadow: 0 8px 24px color-mix(in srgb, black 18%, transparent);
  --df-tone-light: var(--state-light-active-color, var(--amber-color));
  --df-tone-heat: var(--state-climate-heat-color, var(--deep-orange-color));
  --df-tone-cool: var(--state-climate-cool-color, var(--blue-color));
  --df-tone-ok: var(--success-color);
  --df-tone-danger: var(--error-color);
  --df-tone-warn: var(--warning-color);
  --df-tone-shade: var(--state-cover-active-color, var(--purple-color));
  --df-tone-water: var(--state-fan-active-color, var(--cyan-color));
}
*, *::before, *::after { box-sizing: border-box; }
button { font: inherit; color: inherit; }
:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
svg.i { width: 24px; height: 24px; fill: currentColor; flex: none; }
.muted { color: var(--secondary-text-color); }
.ai-note { display: flex; gap: 8px; align-items: flex-start; margin: 0 0 12px; font-size: 14px; line-height: 1.4; color: var(--secondary-text-color); }
.ai-note > svg { flex: none; }
.own-line { display: block; width: fit-content; padding: 6px 0; font-size: 14px; font-weight: 500; color: var(--primary-color); text-decoration: none; }
.own-line:hover { text-decoration: underline; }
.fine { font-size: 12px; color: var(--secondary-text-color); }

/* app bar, like HA's */
.top { height: 56px; display: flex; align-items: center; gap: 4px; padding: 0 8px 0 4px; border-bottom: 1px solid var(--divider-color);
  background: var(--app-header-background-color, var(--primary-background-color)); color: var(--app-header-text-color, var(--primary-text-color)); flex: none; }
.top h1 { font-size: 20px; font-weight: 400; margin: 0 8px; flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.views { display: flex; gap: 2px; }
.views button { height: 36px; padding: 0 14px; border: 0; border-radius: 18px; background: none; color: var(--secondary-text-color); font: inherit; font-weight: 500; cursor: pointer; }
.views button:hover { background: var(--df-hover); }
.views button[aria-current="page"] { background: var(--df-sel); color: var(--primary-color); }
/* On the app bar, HA's header colours (blue with white text in HA's default light theme): its own text colour, not the page's. */
.top .views button { color: inherit; opacity: .78; }
.top .views button:hover, .top .icb:hover, .top .btn.text:hover { background: color-mix(in srgb, currentColor 10%, transparent); }
.top .views button[aria-current="page"] { background: color-mix(in srgb, currentColor 16%, transparent); opacity: 1; }
.top .icb, .top .btn.text { color: inherit; }
.app { display: flex; flex-direction: column; height: 100dvh; overflow-x: clip; } /* never a sideways page scroll */
.content { flex: 1; overflow: auto; min-height: 0; }
.pad { padding: 24px 16px 48px; max-width: 1120px; margin: 0 auto; }

/* controls */
.icb { width: 40px; height: 40px; border-radius: 50%; border: 0; background: none; display: inline-grid; place-items: center; cursor: pointer; color: var(--secondary-text-color); flex: none; }
.icb:hover { background: var(--df-hover); }
.icb:disabled { opacity: .38; cursor: default; background: none; }
.icb.menu { color: inherit; }
.btn { height: 36px; padding: 0 16px; border-radius: 18px; border: 0; background: var(--primary-color); color: var(--text-primary-color); font-weight: 500;
  cursor: pointer; display: inline-flex; align-items: center; justify-content: center; gap: 8px; letter-spacing: .1px; white-space: nowrap; text-decoration: none; }
.btn svg { width: 18px; height: 18px; }
.btn:disabled, .btn[aria-disabled="true"], .menu-pop button[aria-disabled="true"] { opacity: .5; cursor: default; }
.btn.text { background: none; color: var(--primary-color); padding: 0 12px; }
.btn.text:hover { background: var(--df-sel); }
.btn.out { background: none; color: var(--primary-color); border: 1px solid var(--divider-color); }
.btn.out:hover { background: var(--df-sel); }
.btn.danger { background: none; color: var(--error-color); padding: 0 8px; }
.btn.danger:hover { background: color-mix(in srgb, var(--error-color) 10%, transparent); }
.btn.big { height: 44px; padding: 0 22px; border-radius: 22px; font-size: 15px; }
.card { background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: var(--df-radius); }
.sect { font-size: 14px; font-weight: 500; text-transform: uppercase; letter-spacing: .4px; color: var(--secondary-text-color); margin: 0 0 12px; display: flex; align-items: center; gap: 8px; }
.chip { display: inline-flex; align-items: center; gap: 6px; height: 24px; padding: 0 10px; border-radius: 12px; font-size: 12px; font-weight: 500; background: var(--df-hover); color: var(--secondary-text-color); white-space: nowrap; }
.chip.ok { background: color-mix(in srgb, var(--success-color) 15%, transparent); color: var(--success-color); }
.chip.warn { background: color-mix(in srgb, var(--warning-color) 16%, transparent); color: color-mix(in srgb, var(--warning-color) 70%, var(--primary-text-color)); }
.chip.err { background: color-mix(in srgb, var(--error-color) 14%, transparent); color: var(--error-color); }
.chip.info { background: var(--df-sel); color: var(--primary-color); }
.dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; background: var(--success-color); flex: none; }
.dot.offline { background: var(--disabled-text-color); }
.dot.attention { background: var(--warning-color); }
.dot.unknown { background: none; box-shadow: inset 0 0 0 2px var(--disabled-text-color); }
.fld { display: grid; gap: 4px; margin-bottom: 12px; }
.fld label, .fld .lbl { font-size: 12px; color: var(--secondary-text-color); }
.fld input:not([type="radio"]):not([type="checkbox"]), .fld select, .inp { box-sizing: border-box; min-width: 0; height: 40px; border: 1px solid var(--divider-color); border-radius: 6px; background: var(--card-background-color);
  color: var(--primary-text-color); padding: 0 10px; font: inherit; width: 100%; }
.fld input:not([type="radio"]):not([type="checkbox"]):focus, .fld select:focus, .inp:focus { border-color: var(--primary-color); outline: none; box-shadow: 0 0 0 1px var(--primary-color); }
.row { display: flex; align-items: center; gap: 8px; }
.grow { flex: 1; min-width: 0; }
.alert { display: flex; gap: 10px; align-items: flex-start; padding: 10px 12px; border-radius: 8px; font-size: 13px; background: var(--df-sel); }
.alert.warn { background: color-mix(in srgb, var(--warning-color) 13%, transparent); }
.alert.err { background: color-mix(in srgb, var(--error-color) 12%, transparent); }
.studio-waiting { display: grid; gap: 8px; padding-bottom: 0; }
.studio-waiting .alert { align-items: center; flex-wrap: wrap; font-size: 14px; }
.studio-waiting .alert > .grow { flex: 1 1 200px; min-width: 0; overflow-wrap: anywhere; }
.waiting-look { display: grid; grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); gap: 16px 24px; align-items: start; }
.waiting-glass { display: grid; justify-items: center; min-width: 0; }
.waiting-facts { overflow-wrap: anywhere; }
.waiting-facts h3 { font-size: 14px; font-weight: 500; margin: 14px 0 2px; }
.waiting-facts p { margin: 4px 0; }
.waiting-facts ul { margin: 0; padding-left: 20px; }
@media (max-width: 700px) { .waiting-look { grid-template-columns: minmax(0, 1fr); } }
.alert svg { width: 20px; height: 20px; flex: none; }

/* home */
.hero { display: grid; grid-template-columns: 1fr auto; gap: 32px; align-items: center; padding: 32px; margin: 8px 0 24px; }
.hero h2 { margin: 0 0 8px; font-size: 24px; font-weight: 400; text-wrap: balance; }
.hero p { margin: 0 0 20px; color: var(--secondary-text-color); max-width: 52ch; line-height: 1.5; }
.hero .acts { display: flex; gap: 8px; flex-wrap: wrap; }
/* Cards of one width, each the whole glass scaled to fit (thumbScale), two to a row on a phone. */
.sect-head { gap: 8px; margin: 4px 0 12px; flex-wrap: wrap; }
.grid-d { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(260px, calc(50% - 6px)), 1fr)); align-items: start; gap: 12px; margin-bottom: 28px; }
.grid-d > .dcard, .grid-d > .dnew { min-width: 0; }
.dcard { overflow: hidden; display: flex; flex-direction: column; text-align: left; padding: 0; position: relative; transition: border-color .15s, box-shadow .15s; }
.dcard:hover, .dcard:focus-within { border-color: var(--primary-color); }
.dcard > button.open { all: unset; cursor: pointer; display: flex; flex-direction: column; }
.dcard > button.open:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; border-radius: var(--df-radius); }
.dthumb { background: var(--df-canvas); padding: 12px 8px; box-sizing: border-box; overflow: hidden; display: grid; place-items: center; border-bottom: 1px solid var(--divider-color); }
.dmeta { padding: 10px 14px 12px; display: grid; gap: 4px; min-width: 0; }
.dmeta .muted { font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dmeta .chip { max-width: 100%; overflow: hidden; text-overflow: ellipsis; }
.dmeta b { font-size: 16px; font-weight: 500; }
.dcard .more { position: absolute; right: 4px; top: 4px; background: color-mix(in srgb, var(--card-background-color) 85%, transparent); }
@media (max-width: 600px) { .dmeta { padding: 8px 10px 10px; } .dmeta b { font-size: 14px; } .sect-head > h2 { flex-basis: 100%; } }
.dnew { border-style: dashed; display: grid; place-items: center; align-content: center; min-height: 250px; color: var(--primary-color); font-weight: 500; gap: 8px; background: none; cursor: pointer; }
.dnew:hover { background: var(--df-sel); }
.plist .prow2 { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 16px; padding: 12px 16px; border-top: 1px solid var(--divider-color); }
.plist .prow2:first-child { border-top: 0; }
.plink { border: 0; background: none; padding: 0; font: inherit; color: inherit; text-align: left; cursor: pointer; }
.plink:hover b, .plink:focus-visible b { text-decoration: underline; }
.settings { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; max-width: 640px; }
.scard { padding: 16px; display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
.scard h2, .scard p { margin: 0; }
.scard form { display: grid; grid-template-columns: minmax(0, 1fr); gap: 4px; }
.scard form.row { display: flex; gap: 8px; }
.scard .fld { margin: 0 0 8px; }
.types { display: flex; flex-wrap: wrap; gap: 8px 16px; }
.types > span { flex-basis: 100%; }
.wrap { flex-wrap: wrap; }
.scard .row .grow { min-width: 30%; }
.scard .row select.inp { max-width: 60%; }
.scard form > .btn { justify-self: start; }
.top .toend { display: flex; align-items: center; gap: 4px; margin-left: auto; }
.live { max-width: 420px; }
.ptitle { margin: 0; font-size: 22px; font-weight: 400; }
.plist .prow2:first-child { border-radius: var(--df-radius) var(--df-radius) 0 0; }
.plist .prow2:last-child { border-radius: 0 0 var(--df-radius) var(--df-radius); }
.plist .prow2:only-child { border-radius: var(--df-radius); }
.plist label.prow { padding: 10px 16px; border-top: 1px solid var(--divider-color); margin: 0; }
.plist label.prow:first-child { border-top: 0; }
/* The home's top row: the account's note, then the actions. Sized by the panel's own width, which HA's sidebar narrows. */
.topwrap { container-type: inline-size; margin-bottom: 20px; }
.topbar { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
.topacts { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; margin-left: auto; }
.topacts .btn { justify-content: center; white-space: nowrap; }
/* Two short lines, as tall as a button: what the account is, and what one can do about it. */
.account { display: flex; flex: 1 1 190px; min-width: 0; flex-direction: column; align-items: flex-start; justify-content: center; font-size: 13px; line-height: 18px; color: var(--secondary-text-color); }
.account .btn { height: 18px; padding: 0; border: 0; border-radius: 4px; background: none; color: var(--primary-color); font-size: 13px; white-space: nowrap; }
.account .btn:hover { text-decoration: underline; }
.account .btn svg { display: none; }
.account:has(.sign-in .alert) { flex-basis: 100%; }
@container (max-width: 880px) {
  .topacts { display: grid; grid-template-columns: 1fr 1fr; width: 100%; }
  .topacts .btn:last-child:nth-child(odd) { grid-column: 1 / -1; }
}
@container (max-width: 440px) { .topacts { grid-template-columns: 1fr; } }
.plist + .sect, .plist + .sect-head { margin-top: 24px; }
.foot { flex-wrap: wrap; gap: 8px; margin-top: 24px; }
.pico { width: 40px; height: 40px; border-radius: 50%; background: var(--df-sel); color: var(--primary-color); display: grid; place-items: center; }
.pmeta { display: grid; gap: 2px; min-width: 0; }
.pmeta b { font-weight: 500; }
.pmeta .row { gap: 6px; font-size: 13px; color: var(--secondary-text-color); flex-wrap: wrap; }
.pacts { display: flex; gap: 4px; flex-wrap: wrap; justify-content: flex-end; }
.empty-p { padding: 20px 16px; color: var(--secondary-text-color); }
.live-preview select { height: 36px; border-radius: 18px; border: 1px solid var(--divider-color); background: none; color: var(--primary-text-color); padding: 0 10px; font: inherit; }
.live-preview { flex-wrap: wrap; justify-content: center; }
.live-preview .live-refused { flex-basis: 100%; margin: 4px 0 0; font-size: 13px; text-align: left; }
.checks-card .check { display: flex; gap: 12px; align-items: flex-start; padding: 12px 16px; border-top: 1px solid var(--divider-color); }
.checks-card .check:first-child { border-top: 0; }
.check > .btn { flex: none; margin: -8px -8px -8px 0; }
.check svg { width: 20px; height: 20px; flex: none; }
.check.ok svg { fill: var(--success-color); }
.check.warn svg { fill: var(--warning-color); }
.check.err svg { fill: var(--error-color); }
@media (max-width: 600px) { .plist .prow2 { grid-template-columns: auto 1fr; } .plist .pacts { grid-column: 2; justify-content: flex-start; } }
.menu-pop { position: fixed; z-index: 40; min-width: 180px; width: max-content; max-width: calc(100vw - 16px); max-height: calc(100vh - 16px); overflow-y: auto; background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 8px; box-shadow: var(--df-shadow); padding: 6px 0; }
.menu-pop button { display: flex; width: 100%; align-items: center; gap: 12px; border: 0; background: none; padding: 10px 16px; cursor: pointer; text-align: left; }
.menu-pop button:hover, .menu-pop button:focus-visible { background: var(--df-hover); outline: none; }
.menu-pop button.danger { color: var(--error-color); }
.menu-pop svg { width: 20px; height: 20px; color: var(--secondary-text-color); }

/* dialogs and sheets */
.scrim { position: fixed; inset: 0; background: var(--dialog-backdrop-color, var(--mdc-dialog-scrim-color, color-mix(in srgb, black 40%, transparent))); z-index: 30; display: grid; place-items: center; padding: 16px; animation: fade .15s ease-out; }
.dlg { background: var(--card-background-color); border-radius: 24px; width: 100%; max-width: 520px; max-height: calc(100dvh - 32px); overflow: hidden; box-shadow: var(--df-shadow);
  display: flex; flex-direction: column; animation: rise .18s ease-out; }
.dlg.wide { max-width: 1120px; border-radius: 16px; }
/* Only the body scrolls: the title and the actions (Back, Next, Finish) stay in view, as HA's dialogs keep theirs. */
.dlg header { display: flex; align-items: center; gap: 8px; padding: 20px 16px 8px 24px; flex: none; }
.dlg header h2 { flex: 1; margin: 0; font-size: 22px; font-weight: 400; min-width: 0; overflow-wrap: anywhere; }
.dlg .body { padding: 8px 24px 16px; overflow: auto; flex: 1 1 auto; min-height: 0; overscroll-behavior: contain; }
.dlg footer { display: flex; justify-content: flex-end; align-items: center; gap: 8px; padding: 8px 16px 16px; flex-wrap: wrap; flex: none; }
.dlg.wide footer { border-top: 1px solid var(--divider-color); padding-top: 12px; }
@media (max-width: 600px) {
  .scrim:has(.dlg.wide) { padding: 0; }
  .dlg.wide { max-height: 100dvh; height: 100dvh; border-radius: 0; }
  .dlg.wide header { padding: 12px 8px 4px 16px; }
  .dlg.wide .body { padding: 8px 16px 12px; }
  .dlg.wide footer { padding: 8px 12px calc(8px + env(safe-area-inset-bottom)); }
}
@keyframes fade { from { opacity: 0 } }
@keyframes rise { from { opacity: 0; transform: translateY(8px) } }
.toast { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); background: color-mix(in srgb, var(--primary-text-color) 88%, var(--primary-background-color));
  color: var(--primary-background-color); border-radius: 6px; padding: 12px 16px; display: flex; align-items: center; gap: 16px; z-index: 60; box-shadow: var(--df-shadow); max-width: calc(100% - 32px); animation: rise .18s ease-out; }
@media (max-width: 760px) { .toast { bottom: 96px; } } /* over a dialog's buttons, never on them */
.toast button { background: none; border: 0; color: color-mix(in srgb, var(--primary-color) 60%, var(--primary-background-color)); font-weight: 500; cursor: pointer; text-transform: uppercase; letter-spacing: .3px; }

/* board picker */
.bgrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 12px; margin: 8px 0 16px; }
.bcard { border: 1px solid var(--divider-color); border-radius: 14px; padding: 14px; display: grid; gap: 8px; cursor: pointer; background: var(--card-background-color); text-align: left; align-content: start; transition: border-color .15s, background-color .15s; }
.bcard:hover { border-color: color-mix(in srgb, var(--primary-color) 50%, var(--divider-color)); }
.bcard[aria-checked="true"] { border-color: var(--primary-color); box-shadow: 0 0 0 1px var(--primary-color); background: var(--df-sel); }
.bcard .gl { display: grid; place-items: center; height: 96px; }
.bcard h4 { margin: 0; font-size: 15px; font-weight: 500; }
.bcard .spec { font-size: 12px; color: var(--secondary-text-color); display: flex; gap: 6px 10px; flex-wrap: wrap; }
.setup-step { margin: 0 0 8px; font-size: 13px; }
/* A picker's thumbnails (the setup's steps): every choice at one width (thumbScale), two to a row on a phone. */
.bgrid.thumbs { grid-template-columns: repeat(auto-fill, minmax(min(214px, calc(50% - 6px)), 1fr)); gap: 10px; }
.bgrid.thumbs > .bcard { padding: 10px; gap: 6px; position: relative; min-width: 0; }
.bgrid.thumbs .gl { height: auto; min-height: 0; overflow: hidden; display: grid; place-items: center; }
.bgrid.thumbs .bcard h4 { font-size: 14px; }
.bgrid.thumbs .bcard .spec { font-size: 11.5px; }
.bcard[aria-checked="true"]::after { content: ""; position: absolute; top: 6px; right: 6px; width: 22px; height: 22px; border-radius: 50%; z-index: 2;
  background: var(--primary-color) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='white' d='M9 16.17 4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z'/%3E%3C/svg%3E") center / 16px no-repeat;
  box-shadow: 0 0 0 2px var(--card-background-color); }
.bcard { position: relative; }
.sect-more { margin: 4px 0 12px; }
.sect-more > summary { cursor: pointer; list-style: none; display: inline-flex; align-items: center; gap: 6px; color: var(--primary-color); font-weight: 500; font-size: 14px; padding: 6px 0; }
.sect-more > summary::-webkit-details-marker { display: none; }
.sect-more > summary svg { width: 18px; height: 18px; transition: transform .15s; }
.sect-more[open] > summary svg { transform: rotate(180deg); }
.shotwrap { position: absolute; inset: 0; overflow: hidden; border-radius: inherit; }
.shotwrap canvas.shot { display: block; image-rendering: auto; }
.setup-dev { display: grid; grid-template-columns: minmax(0, 1fr) var(--pvw, 380px); gap: 24px; align-items: start; }
.setup-dev .cat { min-width: 0; }
.setup-dev .room { display: flex; align-items: center; gap: 8px; }
.setup-dev .room > button:first-child { display: flex; flex: 1; align-items: center; gap: 6px; border: 0; background: none; padding: 8px 4px; font-size: 12px; font-weight: 500; text-transform: uppercase; letter-spacing: .5px; color: var(--secondary-text-color); cursor: pointer; border-radius: 6px; }
.setup-dev .room > button:first-child svg { width: 18px; height: 18px; transition: transform .15s ease-out; }
.setup-dev .room .n { margin-left: auto; font-weight: 400; }
.setup-dev .grp[data-open="false"] .room svg { transform: rotate(-90deg); }
.setup-dev .kind h4 { margin: 6px 2px 2px; font-size: 13px; font-weight: 500; color: var(--secondary-text-color); }
.setup-dev .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(var(--cell, 104px), 1fr)); gap: 10px 8px; margin-bottom: 8px; padding: 6px 6px 0 0; }
.setup-dev .dcard { border: 0; border-radius: 0; padding: 0; display: grid; gap: 4px; align-content: start; overflow: visible; }
/* A tile at its own aspect, as wide as its cell; the add toggle on its corner. */
.setup-dev .dcard .dt { position: relative; width: fit-content; max-width: 100%; border-radius: 8px; outline: 2px solid transparent; outline-offset: 1px; transition: outline-color .15s; }
.setup-dev .dcard .dt canvas { display: block; border-radius: 8px; }
.setup-dev .dcard.on .dt { outline-color: var(--primary-color); }
.setup-dev .dcard .dt .ph { display: block; width: var(--cell, 104px); aspect-ratio: 150 / 54; max-width: 100%; border-radius: 8px; background: var(--df-hover); }
.setup-dev .dcard .tog { position: absolute; top: -6px; right: -6px; width: 28px; height: 28px; padding: 0; border-radius: 50%; display: grid; place-items: center; cursor: pointer;
  border: 2px solid var(--card-background-color, var(--primary-background-color)); background: var(--secondary-background-color); color: var(--primary-text-color); }
.setup-dev .dcard .tog svg { width: 18px; height: 18px; }
.setup-dev .dcard .tog::before { content: ""; position: absolute; inset: -8px; }
.setup-dev .dcard .tog:hover, .setup-dev .dcard .tog:focus-visible { background: var(--primary-color); color: var(--text-primary-color); }
.setup-dev .dcard.on .tog { background: var(--primary-color); color: var(--text-primary-color); }
.setup-dev .dcard .t { min-width: 0; display: grid; font-size: 12px; line-height: 1.3; padding: 0 2px; }
/* A name and what a device can do wrap rather than lose their end (a longer language), within two lines. */
.setup-dev .dcard .t b, .setup-dev .dcard .t small { overflow: hidden; font-weight: 400; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow-wrap: anywhere; }
.setup-dev .dcard .t small { color: var(--secondary-text-color); font-size: 11px; -webkit-line-clamp: 3; }
.setup-dev .pv { position: sticky; top: 0; display: grid; gap: 10px; }
.setup-dev .pvglass { display: grid; place-items: safe center; min-height: 200px; max-width: 100%; overflow: auto; }
.setup-dev .fill p { margin: 0 0 6px; font-size: 13px; }
.setup-dev .fill .chip { height: auto; padding: 4px 10px; white-space: normal; }
.setup-dev .picked { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; max-height: 220px; overflow: auto; }
.setup-dev .picked li { display: flex; align-items: center; gap: 6px; font-size: 13px; padding-left: 4px; }
.setup-dev .picked li span { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
/* The setup's colours (journey.md §2 S8-S9): swatches over the page, and More's fields beside the tiles. */
.setup-dev .swbar { display: grid; gap: 8px; }
.setup-dev .swbar h3 { margin: 0; }
.setup-dev .swrow { display: flex; flex-wrap: wrap; gap: 8px; }
.setup-dev .sw { width: 36px; height: 36px; padding: 0; border: 0; border-radius: 50%; cursor: pointer; display: grid; place-items: center; box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--primary-text-color) 25%, transparent); }
.setup-dev .sw.own { background: var(--secondary-background-color, var(--df-sel)); color: var(--primary-text-color); }
.setup-dev .sw.own svg { width: 20px; height: 20px; }
.setup-dev .sw[aria-checked="true"] { outline: 3px solid var(--primary-color); outline-offset: 2px; }
.setup-dev .sw:focus-visible { outline: 3px solid var(--primary-color); outline-offset: 2px; }
.setup-dev .swtail { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.setup-dev .th-sheet { display: flex; flex-direction: column; gap: 10px; max-height: 46dvh; overflow: auto; padding-right: 4px; border-top: 1px solid var(--divider-color); padding-top: 10px; }
.setup-dev .th-sheet-head { display: flex; align-items: center; gap: 8px; position: sticky; top: 0; background: var(--card-background-color); z-index: 1; padding-bottom: 4px; }
.setup-dev .th-sheet-head h3 { flex: 1; margin: 0; font-size: 15px; font-weight: 500; }
.setup-dev .th-sheet .th-body { grid-template-columns: minmax(0, 1fr); }
.setup-dev .th-sheet .th-grid { grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }
.setup-dev .th-sheet .seg { flex-wrap: wrap; }
@media (max-width: 870px) { .setup-dev { grid-template-columns: minmax(0, 1fr); } .setup-dev .pv { position: static; order: -1; }
  .setup-dev .th-sheet { position: fixed; left: 0; right: 0; bottom: 0; max-height: 45dvh; z-index: 10; padding: 12px 16px; background: var(--card-background-color); box-shadow: var(--df-shadow); border-radius: 16px 16px 0 0; } }

/* editor */
/* The side columns give way first, so the glass keeps its width with the page keys beside it (HA-240); the least of the three together is TABS_BELOW (Editor.tsx). */
.ed { display: grid; grid-template-columns: minmax(244px, 280px) minmax(460px, 1fr) minmax(306px, 320px); min-height: 0; flex: 1; }
.pane { min-height: 0; overflow: auto; background: var(--primary-background-color); }
.pal { border-right: 1px solid var(--divider-color); padding: 16px 12px; }
.insp { border-left: 1px solid var(--divider-color); padding: 16px; }
.pane-title { font-size: 14px; font-weight: 500; text-transform: uppercase; letter-spacing: .4px; color: var(--secondary-text-color); margin: 0 4px 12px; }
.search { display: flex; align-items: center; gap: 8px; height: 40px; border-radius: 8px; background: var(--df-hover); padding: 0 10px; margin-bottom: 10px; color: var(--secondary-text-color); }
.search input { border: 0; background: none; outline: 0; flex: 1; font: inherit; color: var(--primary-text-color); min-width: 0; height: 100%; }
.search svg { width: 20px; height: 20px; }
.filters { display: flex; gap: 6px; margin-bottom: 12px; flex-wrap: wrap; }
.filters button { border: 1px solid var(--divider-color); background: none; border-radius: 14px; height: 30px; padding: 0 12px; font-size: 13px; cursor: pointer; color: var(--secondary-text-color); }
.filters button[aria-pressed="true"] { background: var(--df-sel); color: var(--primary-color); border-color: transparent; }
.grp { margin-bottom: 4px; }
.grp > button { display: flex; width: 100%; align-items: center; gap: 6px; border: 0; background: none; padding: 8px 4px; font-size: 12px; font-weight: 500; text-transform: uppercase; letter-spacing: .5px; color: var(--secondary-text-color); cursor: pointer; border-radius: 6px; }
.grp > button:hover { background: var(--df-hover); }
.grp > button svg { width: 18px; height: 18px; transition: transform .15s ease-out; }
.grp[data-open="false"] > button svg { transform: rotate(-90deg); }
.grp > button .n { margin-left: auto; font-weight: 400; }
.prow { display: grid; grid-template-columns: 36px 1fr auto; align-items: center; gap: 10px; padding: 6px 8px; border-radius: 8px; cursor: grab; user-select: none; -webkit-user-select: none; touch-action: pan-y; }
.prow:hover, .prow:focus-visible { background: var(--df-hover); outline: none; }
.prow:focus-visible { box-shadow: inset 0 0 0 2px var(--primary-color); }
.prow.dragging { opacity: .4; }
.ei { width: 36px; height: 36px; border-radius: 50%; display: grid; place-items: center; background: var(--df-hover); color: var(--state-icon-color, var(--secondary-text-color)); flex: none; }
.ei.on { color: var(--df-t, var(--state-icon-active-color, var(--primary-color))); background: color-mix(in srgb, var(--df-t, var(--primary-color)) 16%, transparent); }
.ei svg, .ei ha-icon, .ei ha-state-icon { width: 20px; height: 20px; --mdc-icon-size: 20px; }
.prow .t { min-width: 0; }
.prow .t div { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.prow .t small { color: var(--secondary-text-color); font-size: 12px; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.prow .onp { font-size: 11px; color: var(--primary-color); white-space: nowrap; }
.center { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow-y: auto; background: var(--df-canvas); }
.edbar { display: flex; align-items: center; gap: 6px; padding: 8px 12px; border-bottom: 1px solid var(--divider-color); background: var(--primary-background-color); flex-wrap: wrap; }
.nm-in { font-size: 16px; font-weight: 500; padding: 4px 8px; border-radius: 6px; border: 1px solid transparent; background: none; max-width: 220px; color: var(--primary-text-color); font-family: inherit; }
.nm-in:hover { border-color: var(--divider-color); }
.nm-in:focus { border-color: var(--primary-color); outline: none; }
.nm-wrap { position: relative; display: inline-flex; }
.nm-hint { position: absolute; top: 100%; left: 8px; z-index: 5; white-space: nowrap; font-size: 12px; padding: 2px 6px; border-radius: 4px; background: var(--card-background-color); color: var(--warning-color); box-shadow: var(--df-shadow); }
.sel-board, .sel-layout { height: 36px; border-radius: 18px; border: 1px solid var(--divider-color); background: var(--card-background-color); padding: 0 12px; font: inherit; color: var(--primary-text-color); max-width: 240px; }
.stage { --pb: 24px; flex: 1; display: grid; place-items: safe center; padding: 24px 6px var(--pb); min-height: 150px; overflow: auto; position: relative; }
.under { display: flex; align-items: center; gap: 12px; justify-content: center; padding: 8px 16px 14px; flex-wrap: wrap; }
.seg { display: inline-flex; border: 1px solid var(--divider-color); border-radius: 18px; overflow: hidden; background: var(--card-background-color); }
.seg button { border: 0; background: none; height: 34px; padding: 0 14px; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; color: var(--secondary-text-color); font-weight: 500; }
.seg button + button { border-left: 1px solid var(--divider-color); }
.seg button[aria-pressed="true"] { background: var(--df-sel); color: var(--primary-color); }
.seg button svg { width: 18px; height: 18px; }
.checks { display: inline-flex; align-items: center; gap: 6px; border: 0; background: none; cursor: pointer; color: var(--secondary-text-color); font-size: 13px; height: 34px; padding: 0 10px; border-radius: 17px; }
.checks:hover { background: var(--df-hover); }
.checks svg { width: 18px; height: 18px; }
.checks.ok svg { color: var(--success-color); }
.checks.bad svg { color: var(--warning-color); }
.checks.err svg { color: var(--error-color); }
/* A design with its page keys (ui/Pager.tsx, which names these sizes too): a key is its whole box, the circle drawn may be smaller. */
.pager { width: 100%; min-width: max-content; } /* a design wider than its room (real size) scrolls with its keys beside it */
.pager.auto { container-type: inline-size; }
.pager-in { display: grid; justify-content: center; align-items: center; justify-items: center; column-gap: 8px; grid-template: "back of on" auto / 48px auto 48px; }
.pager-of { grid-area: of; }
.pager-at { width: 0; min-width: 100%; height: 24px; margin-top: 8px; display: flex; justify-content: center; }
.pager-line { position: relative; min-width: 0; max-width: 100%; }
.pager.adds:not(.small, .auto) .pager-line { max-width: calc(100% - 320px); } /* the key to add a page hangs at its right */
.pg-at { display: block; text-align: center; max-width: 100%; font-size: 15px; font-weight: 500; line-height: 24px; color: var(--primary-text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pager-note { position: absolute; top: 100%; left: 50%; transform: translateX(-50%); width: max-content; max-width: 320px; text-align: center; font-size: 13px; color: var(--secondary-text-color); }
.page-add { position: absolute; left: calc(100% + 8px); top: 50%; transform: translateY(-50%); white-space: nowrap; display: inline-flex; align-items: center; gap: 4px; height: 28px; padding: 0 8px; border: 0; border-radius: 14px; background: none; color: var(--primary-color); font: inherit; font-size: 14px; font-weight: 500; cursor: pointer; }
.page-add svg { width: 18px; height: 18px; fill: currentColor; }
.page-add:hover { background: var(--df-hover); }
.page-key { width: 48px; height: 48px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--primary-text-color); cursor: pointer; display: grid; place-items: center; }
.page-key.back { grid-area: back; }
.page-key.on { grid-area: on; }
.page-key svg { box-sizing: border-box; width: 48px; height: 48px; border: 2px solid var(--primary-text-color); border-radius: 50%; background: var(--card-background-color); fill: currentColor; box-shadow: var(--df-shadow); }
.page-key:hover svg, .edge-l .page-key.back svg, .edge-r .page-key.on svg { background: var(--primary-text-color); color: var(--card-background-color); }
.page-key:focus-visible { outline: 3px solid var(--primary-color); outline-offset: 1px; }
.pager.small > .pager-in { column-gap: 2px; grid-template-columns: 44px auto 44px; }
.pager.small .page-key { width: 44px; height: 44px; }
.pager.small .page-key svg { width: 36px; height: 36px; }
.pager.small.adds > .pager-at { height: 46px; margin-top: 2px; }
.pager.small .page-add { position: relative; left: 0; top: 0; transform: none; display: flex; height: 26px; margin: 0 auto; } .pager.small .page-add::after { content: ""; position: absolute; inset: 0 -12px -14px; }
.pg-at:has(> .pg-name) { overflow: visible; }
.pg-name { position: relative; z-index: 1; display: inline-flex; align-items: center; gap: 4px; max-width: 100%; padding: 0; border: 0; background: none; color: inherit; font: inherit; cursor: pointer; } /* a touch on it reaches beyond the line */
.pg-name::after { content: ""; position: absolute; inset: -6px -10px; }
.pager.small .pg-name::after { inset: -2px -12px -7px; } /* up to the design, and down over what the key to add a page can spare */
.pg-name > span { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.pg-name svg { flex: none; width: 14px; height: 14px; fill: var(--secondary-text-color); }
.pager.small .pg-at { font-size: 14px; line-height: 20px; }
@container (max-width: 559px) {
  .pager.auto > .pager-in { column-gap: 2px; grid-template-columns: 44px auto 44px; }
  .pager.auto .page-key { width: 44px; height: 44px; }
  .pager.auto .page-key svg { width: 36px; height: 36px; }
  .pager.auto.adds > .pager-at { height: 46px; margin-top: 2px; }
  .pager.auto .page-add { position: relative; left: 0; top: 0; transform: none; display: flex; height: 26px; margin: 0 auto; } .pager.auto .page-add::after { content: ""; position: absolute; inset: 0 -12px -14px; }
  .pager.auto .pg-at { font-size: 14px; line-height: 20px; }
  .pager.auto .pg-name::after { inset: -2px -12px -7px; }
}
.pager.keys-under { min-width: 0; }
.pager.keys-under > .pager-in { grid-template: "of of of" auto "back . on" 44px / 44px 1fr 44px; column-gap: 0; row-gap: 6px; }
.pager.keys-under > .pager-at { margin-top: -34px; margin-bottom: 10px; }
.pager.keys-under .pager-line { max-width: calc(100% - 104px); }
.pager.lone > .pager-in { grid-template-columns: 0 auto 0; column-gap: 0; }
.icb.sm { width: 32px; height: 32px; }
.banner { background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 18px;
  padding: 6px 14px; font-size: 13px; display: flex; gap: 8px; align-items: center; box-shadow: var(--df-shadow); z-index: 3; text-align: left; max-width: 100%; }
.banner svg { width: 18px; height: 18px; color: var(--primary-color); }
.savebar { display: flex; align-items: center; gap: 12px; height: var(--savebar); box-sizing: border-box; padding: 0 16px; border-top: 1px solid var(--divider-color); background: var(--card-background-color); animation: rise .18s ease-out; }
.savebar .msg { flex: 1; color: var(--secondary-text-color); font-size: 13px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.savebar .btn { flex: none; }
.savebar .btn:not(.text) { flex: 0 1 auto; min-width: 0; } /* a long panel name is cut short, never the button */
.savebar .btn .lbl { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
/* The bar for unsaved changes is one height, and the room it will take is kept while it is away: the glass neither shrinks nor moves when the first edit brings it. */
.center.clean .stage { padding-bottom: calc(var(--pb) + var(--savebar)); }
.savebar .msg.err { color: var(--error-color); white-space: normal; max-height: 100%; overflow-y: auto; line-height: 1.25; }
.savebar .wcount { display: inline-flex; align-items: center; gap: 2px; margin-left: 8px; font-size: 12px; }
.savebar .wcount svg { width: 14px; height: 14px; }
.insp .wired { list-style: none; margin: 0 0 8px; padding: 0; display: grid; gap: 6px; font-size: 13px; }
.insp .wired li { display: grid; grid-template-columns: 18px 1fr; column-gap: 8px; align-items: center; }
.insp .wired li svg { width: 18px; height: 18px; color: var(--warning-color); }
.insp .wired li.ok svg { color: var(--success-color); }
.insp .wired small { grid-column: 2; color: var(--secondary-text-color); }
.freshslot { position: relative; height: 0; flex: none; z-index: 6; }
.alert.fresh { position: absolute; left: 12px; right: 12px; bottom: 0; align-items: center; background: color-mix(in srgb, var(--warning-color) 13%, var(--card-background-color)); box-shadow: var(--df-shadow); }
.alert.fresh .grow { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; } /* two lines: a taller note would reach over the glass on a phone, and "Show all" has the words */
.insp h3 { font-size: 12px; font-weight: 500; text-transform: uppercase; letter-spacing: .5px; color: var(--secondary-text-color); margin: 24px 0 10px; }
.insp h3:first-child { margin-top: 0; }
.dev { display: flex; align-items: center; gap: 12px; }
.dev .ei { width: 40px; height: 40px; }
.dev .t { min-width: 0; flex: 1; }
.dev .t div { font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dev .t small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--secondary-text-color); font-size: 12px; }
.dev .btn { flex: none; }
.sizes { display: flex; gap: 8px; }
.sizes.wrap { flex-wrap: wrap; }
.sizes.wrap button { flex: 1 0 72px; min-height: 44px; }
.sizes button { flex: 1; border: 1px solid var(--divider-color); background: var(--card-background-color); border-radius: 10px; padding: 8px 4px 6px; cursor: pointer; display: grid; justify-items: center; gap: 4px; font-size: 12px; color: var(--secondary-text-color); position: relative; }
.sizes button[aria-pressed="true"] { border-color: var(--primary-color); background: var(--df-sel); color: var(--primary-color); }
.sizes button:disabled { opacity: .4; cursor: not-allowed; }
.sizes button.off[aria-pressed="true"] { border-color: var(--warning-color); background: none; color: var(--secondary-text-color); cursor: default; }
.sizes .rec { font-size: 10px; color: var(--primary-color); }
.sizes .why { font-size: 10px; line-height: 1.25; text-align: center; color: var(--secondary-text-color); }
.sizes button.off[aria-pressed="true"] .why { color: var(--warning-color); }
.sizes i { display: grid; gap: 2px; }
.sizes i b { display: block; background: currentColor; opacity: .55; border-radius: 2px; }
.chk { display: flex; align-items: flex-start; gap: 10px; padding: 6px 0; cursor: pointer; }
input[type="checkbox"], input[type="radio"] { width: 18px; height: 18px; accent-color: var(--primary-color); }
.consent label { display: flex; align-items: center; gap: 8px; min-height: 32px; }
.chk input { margin: 1px 0 0; flex: none; }
.chk small { color: var(--secondary-text-color); display: block; font-size: 12px; }
.look { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 1px solid var(--divider-color); border-radius: 10px; margin-bottom: 8px; font-size: 13px; }
.look .sw { width: 18px; height: 18px; border-radius: 50%; flex: none; background: var(--df-t, var(--secondary-text-color)); }
.look .sw.anim { animation: pulse 1.2s ease-in-out infinite alternate; }
.look.off { opacity: .55; }
.look input { accent-color: var(--primary-color); }
.emptyins { color: var(--secondary-text-color); text-align: center; padding: 32px 12px; line-height: 1.5; }
.emptyins svg { width: 48px; height: 48px; color: var(--disabled-text-color); margin-bottom: 8px; }
.mtabs { display: none; }
.findings { display: grid; gap: 8px; }
.finding { display: flex; gap: 10px; align-items: flex-start; padding: 10px 12px; border-radius: 10px; border: 1px solid var(--divider-color); cursor: pointer; text-align: left; background: none; width: 100%; }
.finding:hover { background: var(--df-hover); }
.finding .pthumb { flex: none; margin-left: auto; align-self: center; }
.finding svg { width: 20px; height: 20px; flex: none; }
.finding.error svg { color: var(--error-color); }
.finding.warning svg { color: var(--warning-color); }
.finding.info svg { color: var(--primary-color); }

/* the panel on the canvas */
/* A 1 px outline in the text colour: the black bezel stays visible on a dark card. */
.frame { position: relative; flex: none; background: color-mix(in srgb, black 88%, var(--primary-text-color)); box-shadow: 0 0 0 1px color-mix(in srgb, var(--primary-text-color) 22%, transparent), var(--df-shadow); }
.frame.round { border-radius: 50%; }
.glass { position: absolute; overflow: hidden; background: var(--g-bg); color: var(--g-fg); container-type: size;
  --g-bg: color-mix(in srgb, black 93%, white); --g-card: color-mix(in srgb, black 86%, white); --g-line: color-mix(in srgb, black 78%, white);
  --g-fg: color-mix(in srgb, white 90%, black); --g-muted: color-mix(in srgb, white 58%, black); --g-s2: color-mix(in srgb, black 80%, white); --g-edit: color-mix(in srgb, white 30%, transparent); }
.glass.light { --g-bg: color-mix(in srgb, white 94%, black); --g-card: white; --g-line: color-mix(in srgb, white 86%, black);
  --g-fg: color-mix(in srgb, black 88%, white); --g-muted: color-mix(in srgb, black 58%, white); --g-s2: color-mix(in srgb, white 89%, black); --g-edit: color-mix(in srgb, black 28%, transparent); }
.glass.round { border-radius: 50%; }
.glass > .slide { position: absolute; inset: 0; border-radius: inherit; }
.stage.edge-l .frame { box-shadow: -6px 0 0 0 var(--primary-color), var(--df-shadow); }
.stage.edge-r .frame { box-shadow: 6px 0 0 0 var(--primary-color), var(--df-shadow); }
.glass > .slide.springing { transition: transform 180ms ease-out; }
.glass canvas.render { position: absolute; inset: 0; width: 100%; height: 100%; }
.would-run { flex: none; align-self: center; box-sizing: border-box; max-width: calc(100% - 32px); margin: 0 0 8px; padding: 6px 14px; border-radius: 16px;
  background: var(--df-sel); color: var(--primary-text-color); font-size: 13px; box-shadow: var(--df-shadow); }
/* What became of a tap in Try it, beside the finger: a tile's answer is read where the tile was pressed. */
.try-say { position: absolute; z-index: 6; box-sizing: border-box; width: max-content; max-width: min(300px, calc(100% - 16px)); padding: 10px 14px; border-radius: 12px; font-size: 14px; line-height: 1.35;
  background: var(--card-background-color); color: var(--primary-text-color); border: 1px solid var(--divider-color); box-shadow: 0 6px 24px rgba(0, 0, 0, .45); overflow-wrap: anywhere; }
.try-say b { display: block; font-weight: 500; }
.try-say.say-err { border: 2px solid var(--error-color); }
.try-say .btn { margin-top: 8px; }
.try-stage { position: relative; display: grid; gap: 12px; justify-items: center; }
.trybar { justify-self: center; display: flex; align-items: center; gap: 12px; min-width: 0; max-width: 100%; height: 40px; }
.trybar .said { display: flex; align-items: center; gap: 8px; min-width: 0; max-height: 40px; overflow: auto; font-size: 14px; line-height: 1.2; }
.trybar .said svg { flex: none; width: 20px; height: 20px; color: var(--secondary-text-color); }
.trybar.on .said svg { color: var(--primary-color); }
.trybar .seg { flex: none; }
.trybar .seg button { height: 38px; }
@media (max-width: 700px) { .trybar { gap: 8px; } .trybar .said { font-size: 13px; } .trybar .said.long { font-size: 12px; line-height: 1.1; } .trybar .said svg { display: none; } .trybar .seg button { padding: 0 10px; } }
.picture-fault.asks { width: min(420px, calc(100% - 32px)); box-sizing: border-box; background: var(--card-background-color); }
.picture-fault .held { overflow-wrap: anywhere; }
.glass canvas.render.beneath { pointer-events: none; }
/* The glass before its first picture, and when it can't have one: never blank (PanelPreview's Phase). */
.glass .pstate { position: absolute; inset: 0; z-index: 4; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px;
  padding: 12px; text-align: center; font-size: 13px; color: var(--g-fg); background: var(--g-bg); pointer-events: none; animation: fade .3s; }
.glass .pstate .what { font-weight: 500; }
.glass .pstate .fine { color: var(--g-muted); max-width: 90%; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow-wrap: anywhere; }
.glass .pstate progress { width: min(220px, 70%); height: 4px; accent-color: var(--primary-color); }
.glass .pstate .ring { width: 22px; height: 22px; border-radius: 50%; border: 2.5px solid var(--g-line); border-top-color: var(--primary-color); animation: spin 1s linear infinite; }
.glass .pstate.failed { pointer-events: auto; }
.glass .pstate.failed > svg { width: 24px; height: 24px; fill: var(--error-color); }
.pg-sect { margin-bottom: 14px; } .pg-sect > h3 { scroll-margin-top: 14px; outline-offset: 4px; }
details.more { margin-top: 16px; border-top: 1px solid var(--divider-color); padding-top: 8px; }
details.more > summary { cursor: pointer; font-weight: 500; padding: 8px 0; min-height: 32px; color: var(--primary-color); }
.glass .pnote { position: absolute; right: 6px; bottom: 6px; z-index: 4; padding: 2px 8px; border-radius: 10px; font-size: 11px; pointer-events: none;
  background: color-mix(in srgb, var(--g-bg) 80%, transparent); color: var(--g-muted); }
@media (prefers-reduced-motion: reduce) { .glass .pstate .ring { animation-duration: 3s; } }
/* Paper look (the paper's own colours, not HA's; e-paper only, on top of the exact-pixel canvas, never in it): warm paper multiplied in with a fixed fine grain, ink lifted off black. */
.papertoggle { position: absolute; left: 12px; bottom: 8px; display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--secondary-text-color); cursor: pointer; }
.papertoggle input { accent-color: var(--primary-color); }
.glass .paper, .glass .ink { position: absolute; inset: 0; pointer-events: none; }
.glass .paper { background: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='96' height='96'%3E%3Cfilter id='g'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.8' numOctaves='2' seed='5' stitchTiles='stitch'/%3E%3CfeColorMatrix values='0 0 0 0 .35 0 0 0 0 .3 0 0 0 0 .25 0 0 0 .35 -.1'/%3E%3C/filter%3E%3Crect width='96' height='96' filter='url(%23g)'/%3E%3C/svg%3E") 0 0 / 96px 96px, rgb(241 239 233); mix-blend-mode: multiply; }
.glass .ink { background: rgb(38 36 32); mix-blend-mode: lighten; }
@media (forced-colors: active) { .glass .paper, .glass .ink { display: none; } }
.g-head { position: absolute; left: 0; right: 0; display: flex; align-items: center; justify-content: space-between; font-weight: 600; pointer-events: none; }
.g-head span:last-child { color: var(--g-muted); font-weight: 500; font-variant-numeric: tabular-nums; }
.tile { position: absolute; background: var(--g-card); border: 1px solid var(--g-line); display: flex; flex-direction: column; justify-content: center; overflow: hidden;
  transition: transform .12s ease-out, background-color .12s, left .2s ease-out, top .2s ease-out, width .2s ease-out, height .2s ease-out; }
/* Over the panel's own glass the outlines jump with it, as its frame does: never between two layouts (HA-1). */
.tile.hit { transition: transform .12s ease-out, background-color .12s; overflow: visible; } /* its controls stand on its upper edge, half outside (HA-213) */
.tile .hd { display: flex; align-items: center; min-width: 0; }
.tile .ic { border-radius: 50%; display: grid; place-items: center; background: var(--g-s2); color: var(--g-muted); flex: none; transition: background-color .18s, color .18s; }
.tile .ic.on { background: var(--df-t); color: var(--g-bg); }
.tile .ic svg, .tile .ic ha-icon, .tile .ic ha-state-icon { width: 58%; height: 58%; --mdc-icon-size: 100%; display: grid; place-items: center; }
.tile .tx { min-width: 0; display: grid; }
.tile .nm { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.tile .nm.two { white-space: normal; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; line-height: 1.15; overflow-wrap: anywhere; }
.tile .st { color: var(--g-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.tile .ft { display: flex; align-items: center; justify-content: space-between; }
.tile .hd .tx { flex: 1; }
.tile .beside { flex: none; margin-left: auto; display: flex; }
.tile .beside:has(.rail) { flex: 0 0 45%; }
.tile .beside .ft { flex: 1; }
.tile .key { border-radius: 50%; background: var(--g-s2); display: grid; place-items: center; color: var(--g-fg); flex: none; }
.tile .key svg { width: 55%; height: 55%; fill: currentColor; }
.tile .rail { flex: 1; border-radius: 999px; background: var(--g-s2); position: relative; overflow: hidden; }
.tile .rail i { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 999px; background: var(--df-t, var(--df-tone-light)); transition: width .3s ease-out; }
.tile .big { font-weight: 600; font-variant-numeric: tabular-nums; }
.tile .art { border-radius: 6%; background: linear-gradient(135deg, var(--indigo-color, var(--blue-color)), var(--pink-color, var(--red-color)) 60%, var(--orange-color)); flex: none; }
.tile.missing { opacity: .5; }
.tile.missing .nm { text-decoration: line-through; }
.wait { width: 16px; height: 16px; flex: none; box-sizing: border-box; border: 2px solid var(--divider-color); border-top-color: var(--primary-color); border-radius: 50%; animation: spin 1s linear infinite; }
.dlg .seek { gap: 10px; margin: 16px 0 0; color: var(--secondary-text-color); }
.dlg .seek svg { width: 20px; height: 20px; color: var(--success-color); }
.dlg .todo { margin: 0; padding-left: 20px; display: grid; gap: 8px; }
.nofind { margin-top: 16px; }
.nofind h3 { margin: 16px 0 4px; font-size: 14px; font-weight: 500; }
.nofind .address .row { gap: 8px; flex-wrap: wrap; }
.nofind .address input:not([type="radio"]):not([type="checkbox"]) { flex: 1 1 200px; height: 52px; font-size: 22px; font-weight: 500; }
.spin svg, .spin ha-icon, .spin ha-state-icon { animation: spin 1s linear infinite; }
.pulse { animation: pulse 1.2s ease-in-out infinite alternate; }
@keyframes spin { to { transform: rotate(360deg) } }
@keyframes pulse { from { opacity: 1 } to { opacity: .35 } }
/* Edit layout's tiles and "+" cells: transparent targets over the renderer's own drawing (marks.ts), plain outlines only when it took no marks. */
/* The page dots' targets (PageDots.tsx): a finger's height, under the tiles, but a dot itself above whatever lies there. */
.over-glass { position: absolute; height: 0; }
.page-dots { position: absolute; left: 0; right: 0; cursor: pointer; }
.over-glass .page-dots { touch-action: manipulation; }
.page-dots button { position: absolute; z-index: 3; padding: 0; border: 0; border-radius: 50%; background: none; cursor: pointer; }
.page-dots button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 3px; }
.edit .tile.hit { background: none; border-color: transparent; cursor: grab; touch-action: none; }
.stage.plain .tile.hit { outline: 1px dashed var(--g-edit); outline-offset: -1px; }
.stage.plain .tile.hit[aria-pressed="true"] { outline: 2px solid var(--primary-color); outline-offset: 2px; }
.stage.plain .tile.hit.refused { outline-color: var(--error-color); }
.stage.plain .tile.hit.leaves { outline-color: var(--warning-color); }
/* What a resize does, on the held tile's upper edge, so that it is seen whole; the glass does not cut it. */
.glass:has(.size-note) { overflow: visible; }
.glass:has(.size-note) :is(canvas.render, .paper, .ink) { border-radius: inherit; }
.size-note { position: absolute; top: -26px; left: 4px; z-index: 6; width: max-content; padding: 4px 10px; border-radius: 14px; pointer-events: none; font-size: 13px; line-height: 20px; white-space: nowrap;
  background: var(--primary-color); color: var(--text-primary-color); box-shadow: var(--df-shadow); }
.size-note.right { left: auto; right: 4px; }
.tile.hit.refused .size-note { background: var(--error-color); }
.tile.hit:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
.handle { position: absolute; right: 0; bottom: 0; width: 44px; height: 44px; cursor: nwse-resize; touch-action: none; z-index: 5; } /* over the name of a small tile */
/* The selected tile's remove control: on its top right corner, 32 px to see, 44 px to hit (TOUCH.md). The rest of
   the 44 px lies inside the tile: over the tile above only what is seen answers. */
.tile-x { position: absolute; top: -16px; right: 0; width: 44px; height: 44px; padding: 0 6px 12px; border: none; background: none; cursor: pointer; z-index: 5; }
.name-choices { display: grid; gap: 4px; min-width: 0; }
.name-choices .btn { min-width: 0; max-width: 100%; height: auto; min-height: 36px; justify-content: flex-start; text-align: left; }
.name-choices .btn, .name-choices .btn span { white-space: normal; }
.name-choices .btn span { min-width: 0; overflow-wrap: anywhere; }
.tile-pen { position: absolute; top: -16px; right: 44px; min-width: 44px; height: 44px; padding: 0 6px 12px; border: none; background: none; cursor: pointer; z-index: 5; display: flex; align-items: center; gap: 6px; }
.tile-pen svg { box-sizing: border-box; width: 32px; height: 32px; padding: 6px; border-radius: 50%; background: var(--primary-color); color: var(--text-primary-color); box-shadow: var(--df-shadow); flex: none; }
.tile-pen.offer span { padding: 4px 10px; border-radius: 16px; background: var(--primary-color); color: var(--text-primary-color); font-size: 13px; white-space: nowrap; box-shadow: var(--df-shadow); }
@media (hover: hover) and (pointer: fine) { .tile-x, .tile-pen { height: 32px; padding-bottom: 0; } } /* a mouse hits what it sees; the name under the rest stays the name's */
.band-pen { position: absolute; z-index: 5; width: 28px; height: 28px; padding: 2px; border: none; background: none; cursor: pointer; z-index: 5; }
.band-pen svg { box-sizing: border-box; width: 24px; height: 24px; padding: 4px; border-radius: 50%; background: var(--primary-color); color: var(--text-primary-color); box-shadow: var(--df-shadow); }
.name-hit { position: absolute; z-index: 4; display: flex; align-items: center; padding: 0 4px; border: none; background: none; cursor: text; }
.name-hit span { display: block; box-sizing: border-box; margin-bottom: -4px; border-bottom: 2px dotted var(--primary-color); }
.name-hit.bare span, .stage.small .name-hit span { border-bottom: none; } /* on a small glass the line would run through the letters */
.name-hit:hover span, .name-hit:focus-visible span { background: color-mix(in srgb, var(--primary-color) 18%, transparent); }
.inline-name { position: absolute; box-sizing: border-box; z-index: 6; padding: 0 10px; font: inherit; font-size: 16px; color: var(--primary-text-color); background: var(--card-background-color); border: 2px solid var(--primary-color); border-radius: 8px; box-shadow: var(--df-shadow); }
.tile-x svg { box-sizing: border-box; width: 32px; height: 32px; padding: 6px; border-radius: 50%; background: var(--error-color); color: var(--text-primary-color); box-shadow: var(--df-shadow); }
.cell { position: absolute; border: 0; background: none; padding: 0; cursor: pointer; display: grid; place-items: center; color: var(--g-muted); }
.cell:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
.cell.blank { border: 1px dashed var(--g-edit); border-radius: 8px; }
.cell.blank:hover { border-color: var(--primary-color); color: var(--primary-color); }
.cell svg { width: 40%; max-width: 24px; height: auto; aspect-ratio: 1; fill: currentColor; }
.cell.more { position: static; border: 1px dashed var(--divider-color); min-height: 40px; padding: 0 16px 0 12px; border-radius: 20px; color: var(--primary-color); display: inline-flex; align-items: center; gap: 6px; font: inherit; font-size: 14px; }
.cell.more svg { width: 20px; }
.cell.more.ai.first { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color); }
.unseen { visibility: hidden; }
@media (max-width: 700px) { .stage { --pb: 12px; padding: 12px 2px var(--pb); } } /* the page keys take the sides */
.own-mini { display: none; }
/* A low window (the design is what a person came for): the rows under the glass join, so the glass keeps its width. Nothing goes: what loses its words keeps its name and its title. */
@media (max-height: 780px) {
  .stage { --pb: 12px; padding: 12px 6px var(--pb); }
  :host { --savebar: 48px; }
  .savebar { padding: 0 12px; gap: 8px; }
  .savebar .btn { min-height: 36px; }
  .ailine .own-ai:not(.named) { display: none !important; }
  /* What goes to the AI stands in the add keys' place while a wish is typed, so that the glass stays. The keys of a picked tile are not given up for it. */
  .ailine { position: relative; }
  section.center:not(:has(.selkeys)) .ailine:not(.waits) .own-ai.named { position: absolute; inset: auto 16px 100%; z-index: 2; min-height: 40px; background: var(--df-canvas); }
  section.center:has(.ailine:not(.waits) .own-ai.named) .addrow { visibility: hidden; }
  .own-mini { display: inline-flex; width: 44px; height: 44px; flex: none; }
  .under { gap: 8px; padding: 4px 8px 6px; }
  .under .seg button { padding: 0 10px; }
  .checks .lbl { display: none; }
  .under .chk .lbl { font-size: 13px; line-height: 1.15; width: min-content; }
  .under .seg { flex: none; } .under .seg button { white-space: nowrap; }
  /* "Go to page 2" beside them: the two keys give up their icons before the row takes a second line from the design. */
  .under:has(> .btn.out) .seg button > * { display: none; }
  .under:has(> .btn.out) .seg button { padding: 0 6px; } .under > .btn.out { padding: 0 10px; }
}
@media (max-height: 780px) and (max-width: 700px) { .stage { padding: 8px 2px var(--pb); } }
.addslot { display: grid; grid-template-rows: 100%; flex: none; height: 46px; box-sizing: border-box; padding: 6px 12px 0; }
.addslot > * { grid-area: 1 / 1; min-width: 0; }
.addrow { display: flex; gap: 8px; justify-content: center; }
.addrow .cell.more { min-width: 0; padding: 0 12px 0 10px; white-space: nowrap; }
.addrow .cell.more span { overflow: hidden; text-overflow: ellipsis; }
.addslot .selkeys { justify-self: center; display: flex; gap: 8px; max-width: 100%; }
.addslot .editkey { justify-self: center; height: 40px; min-height: 40px; max-width: 100%; }
.addslot .editkey span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.addslot .alert { margin: 0; height: 40px; box-sizing: border-box; padding: 0 8px; align-items: center; overflow: auto; font-size: 13px; line-height: 1.25; }
.addslot .alert .grow { min-width: 0; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.addslot .alert .btn { min-height: 32px; padding: 0 12px; flex: none; }
/* Photos beside a request to the AI (HA-320), and the conversation with it (HA-321). */
.photos { display: grid; gap: 8px; min-width: 0; }
.photos ul { display: flex; flex-wrap: wrap; gap: 12px; list-style: none; margin: 0; padding: 8px 8px 0 0; }
.photos li { position: relative; }
.photos img { display: block; width: 64px; height: 64px; object-fit: cover; border-radius: 10px; border: 1px solid var(--divider-color); background: var(--secondary-background-color); }
.photos li button { position: absolute; top: -20px; right: -20px; width: 44px; height: 44px; padding: 0; border: 0; background: none; color: inherit; display: grid; place-items: center; cursor: pointer; }
.photos li button .i { width: 16px; height: 16px; padding: 4px; border-radius: 50%; background: var(--card-background-color); color: var(--primary-text-color); box-shadow: 0 0 0 1px var(--divider-color), var(--df-shadow); }
.photos li button:hover .i { color: var(--error-color); } .photos li button[disabled] { visibility: hidden; }
.photos .alert.alert { margin: 0; padding: 8px 10px; flex-wrap: wrap; align-items: center; gap: 8px; } .photos .alert.alert > .grow { flex: 1 1 calc(100% - 40px); min-width: 0; } .photos .alert a.btn { display: inline-flex; align-items: center; text-decoration: none; }
.photos .fine { margin: 0; }
.photo-keys { display: flex; flex-wrap: wrap; gap: 8px; }
.dlg.wide:has(.talk, .talk-shot) { max-width: 680px; }
.talk { list-style: none; margin: 0; padding: 0 0 16px; display: grid; gap: 20px; }
.talk > li { display: grid; gap: 8px; min-width: 0; }
.talk .me, .talk .ai { max-width: 85%; padding: 10px 14px; border-radius: 16px; box-sizing: border-box; min-width: 0; display: grid; gap: 6px; overflow-wrap: anywhere; }
.talk .me { justify-self: end; background: var(--df-sel); border-bottom-right-radius: 4px; }
.talk .ai { justify-self: start; justify-items: start; background: var(--secondary-background-color); border-bottom-left-radius: 4px; }
.talk .ai.bad { box-shadow: inset 3px 0 0 var(--warning-color); }
.talk p { margin: 0; white-space: pre-wrap; } .talk small { color: var(--secondary-text-color); font-size: 12px; } .talk .me small { justify-self: end; }
.talk .pics { display: flex; flex-wrap: wrap; gap: 6px; } .talk .pics img { width: 88px; height: 88px; object-fit: cover; border-radius: 10px; }
.talk .talk-back { text-align: center; }
.talk-wish { margin: 0 0 12px; font-size: 15px; font-weight: 500; overflow-wrap: anywhere; outline: none; }
.talk-shot { display: grid; place-items: center; } .talk-pages { display: flex; align-items: center; justify-content: center; gap: 8px; margin-top: 8px; }
.ailine { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; width: min(100%, 640px); margin: 0 auto; padding: 4px 16px 6px; box-sizing: border-box; }
.ailine .row { display: flex; gap: 8px; align-items: center; }
.ailine .row > svg { flex: none; color: var(--primary-color); width: 22px; }
.ailine input[type="text"] { flex: 1; min-width: 0; height: 44px; border: 1px solid var(--divider-color); border-radius: 22px; padding: 0 16px; background: var(--card-background-color); color: var(--primary-text-color); font: inherit; }
.ailine input[type="text"]:focus { border-color: var(--primary-color); outline: none; box-shadow: 0 0 0 1px var(--primary-color); }
.ailine select { max-width: 30%; height: 44px; }
.ailine .btn { min-height: 44px; flex: none; }
.ailine .row .icb { width: 44px; height: 44px; margin: 0 -4px; }
@media (max-width: 600px) { .ailine .row > .btn[type="submit"] { width: 48px; padding: 0; justify-content: center; } .ailine .row > .btn[type="submit"] span { display: none; } .ailine .row > svg { display: none; } }
/* Several AIs and a conversation on a phone: the field keeps a line of its own, or it would hold two words. */
@media (max-width: 600px) { .ailine .row:has(select):has(.talk-key) { flex-wrap: wrap; } .ailine .row:has(select):has(.talk-key) input[type="text"] { flex: 1 1 100%; } .ailine .row:has(select):has(.talk-key) select { flex: 1; max-width: none; } }
.ailine .own-ai, .ailine .alert { margin: 0; min-height: 36px; height: 36px; box-sizing: border-box; padding: 0 4px 0 0; font-size: 13px; line-height: 1.25; display: flex; align-items: center; gap: 0 6px; overflow: hidden; }
.ailine .alert { padding: 4px 4px 4px 8px; height: auto; overflow: visible; } /* the notice that no AI is set up: its words are never cut; it stands for the whole visit, so nothing moves under it */
.ailine .own-ai > span { flex: 1; min-width: 0; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.ailine .own-ai.named { height: auto; } /* what goes to an AI is never cut */
.ailine .own-ai.named > span { -webkit-line-clamp: none; }
.ailine .alert { flex-wrap: wrap; }
.ailine .alert > .grow { flex: 1 1 100%; min-width: 0; }
.ailine .alert > a.btn { display: inline-flex; align-items: center; text-decoration: none; }
.alert.ai-limit { flex-wrap: wrap; align-items: center; border: 1px solid var(--warning-color); margin-bottom: 12px; font-size: 14px; line-height: 1.4; }
.alert.ai-limit > span { flex: 1 1 200px; min-width: 0; }
.ailine .alert.ai-limit { margin: 0; padding: 8px 10px; gap: 6px 10px; }
.ailine .alert.ai-limit > span { flex: 1 1 calc(100% - 40px); }
@media (min-width: 701px) { .ailine .alert.ai-limit > span { flex-basis: 0; } }
@media (max-height: 780px) { /* a low window: the key beside the sentence, so that the design stays large */
  .ailine .alert.ai-limit { flex-wrap: nowrap; padding: 3px 8px; font-size: 13px; line-height: 1.25; }
  .ailine .alert.ai-limit > span { flex: 1 1 0; }
}
ol.steps { margin: 0 0 12px; padding-left: 22px; display: grid; gap: 8px; line-height: 1.45; }
.ailine .own-ai .btn, .ailine .alert .btn { min-height: 32px; padding: 0 8px; flex: none; }
.addslot .alert.warn .grow, .addslot .alert.opens .grow { display: block; overflow-y: auto; max-height: 100%; }
.addslot { position: relative; } /* why a wish brought nothing is read whole: it grows up over the glass, which stays where it is, until it is closed */
.addslot .alert.warn { position: absolute; inset: auto 12px 0 0; z-index: 3; height: auto; min-height: 40px; max-height: 200px; padding: 6px 8px; background: color-mix(in srgb, var(--warning-color) 13%, var(--card-background-color)); }
.addslot .alert.warn:has(.own-ai) { flex-wrap: wrap; }
.addslot .alert.warn:has(.own-ai) .grow { max-height: 110px; } /* a long error scrolls by itself: what goes to the AI stays in sight */
.addslot .alert .own-ai { flex: 1 1 100%; margin: 0; display: flex; align-items: center; gap: 0 6px; }
.addslot .alert .own-ai > span { flex: 1; min-width: 0; }
.addslot .alert.warn.cut { flex-wrap: wrap; gap: 8px; padding: 8px 8px 10px; max-height: 260px; } /* its words over the whole width, the way out below them */
.addslot .alert.warn.cut .grow { flex: 1 1 calc(100% - 100px); }
.alert.warn.bad { flex-wrap: wrap; align-items: center; margin-bottom: 12px; } /* in a window: the sentence and its close key, the way out below them */
.alert.warn.bad > span { flex: 1 1 calc(100% - 110px); min-width: 0; }
.addslot .alert.warn.cut > .btn, .addslot .alert.warn.cut > strong { order: 1; margin-left: 30px; min-height: 36px; }
.addslot .alert.warn.cut .own-ai { order: 2; } /* what goes to the AI comes last */
.addslot .alert.draft { background: var(--df-sel); }
.addslot .alert.draft.opens { align-self: end; height: auto; flex-wrap: wrap; justify-content: flex-end; gap: 6px 8px; padding: 8px; background: color-mix(in srgb, var(--warning-color) 16%, var(--card-background-color)); color: var(--primary-text-color); z-index: 1; overflow: visible; }
.addslot .alert.draft.opens .grow { flex: 1 1 260px; max-height: none; overflow: visible; }
.cell.more:hover { border-color: var(--primary-color); }
.ghost { position: fixed; z-index: 50; pointer-events: none; background: var(--card-background-color); border: 2px solid var(--primary-color); border-radius: 12px; padding: 8px 12px; display: flex; align-items: center; gap: 10px; box-shadow: var(--df-shadow); font-weight: 500; opacity: .96; transform: translate(-50%, -120%); white-space: nowrap; }
.ghost .gsz { font-size: 12px; color: var(--secondary-text-color); font-weight: 400; }
.ghost-tile { position: fixed; z-index: 60; pointer-events: none; border-radius: 8px; overflow: hidden; box-shadow: 0 0 0 2px var(--primary-color), 0 10px 28px rgba(0, 0, 0, .45); opacity: .97; }
.drop-note { position: fixed; z-index: 61; pointer-events: none; transform: translateX(-50%); padding: 4px 10px; border-radius: 8px; font-size: 13px; font-weight: 500; white-space: nowrap; color: var(--text-primary-color); background: var(--primary-color); box-shadow: var(--df-shadow); }
.drop-note.full { background: var(--warning-color); }
.ghost-tile img { display: block; width: 100%; height: 100%; }
.ghost-tile.named { display: flex; align-items: center; justify-content: center; gap: 8px; padding: 6px; background: var(--card-background-color); font-weight: 500; text-align: center; }
.ghost-tile.named .gsz { font-size: 12px; color: var(--secondary-text-color); font-weight: 400; }
.pop { position: fixed; z-index: 40; width: 320px; max-height: 380px; overflow: auto; background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 12px; box-shadow: var(--df-shadow); padding: 10px; animation: rise .15s ease-out; }
.gl-empty { display: grid; place-items: center; align-content: center; gap: 4px; text-align: center; color: var(--g-muted); position: absolute; inset: 0; padding: 8%; }
.gl-empty svg { width: 22%; max-width: 48px; aspect-ratio: 1; height: auto; fill: currentColor; }

/* compare */
.cmp { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(230px, calc(50% - 6px)), 1fr)); align-items: start; gap: 12px; padding: 4px 2px 8px; }
.cmpcard { min-width: 0; box-sizing: border-box; border: 1px solid var(--divider-color); border-radius: 14px; padding: 16px; display: grid; gap: 10px; align-content: start; background: var(--card-background-color); }
.cmpcard.cur { border-color: var(--primary-color); box-shadow: 0 0 0 1px var(--primary-color); }
.cmpcard:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
.cmpcard .gl { display: grid; place-items: safe center; overflow: hidden; }
.cmpcard h4 { margin: 0; font-size: 15px; font-weight: 500; }
.cmpcard dl { display: grid; grid-template-columns: auto 1fr; gap: 2px 10px; margin: 0; font-size: 12px; color: var(--secondary-text-color); }
.cmpcard dd { margin: 0; color: var(--primary-text-color); font-variant-numeric: tabular-nums; }
.cmpcard .acts { display: flex; gap: 6px; flex-wrap: wrap; }

/* Themes (ThemeStudio): the list, the theme open, its glass and its colours. */
.th { display: grid; grid-template-columns: 220px 1fr; gap: 20px; min-height: 420px; }
.th-list { display: flex; flex-direction: column; gap: 4px; border-right: 1px solid var(--divider-color); padding-right: 12px; }
.th-list > .btn { margin-bottom: 8px; justify-content: center; }
.th-row { display: flex; align-items: center; border-radius: 8px; }
.th-row.on { background: var(--df-sel); }
.th-pick { flex: 1; min-width: 0; display: flex; align-items: center; gap: 8px; border: 0; background: none; color: inherit; font: inherit; text-align: left; padding: 8px; cursor: pointer; min-height: 44px; }
.th-pick svg { width: 18px; height: 18px; color: var(--primary-color); flex: none; }
.th-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.th-strip { display: inline-flex; border-radius: 4px; overflow: hidden; box-shadow: 0 0 0 1px var(--divider-color); flex: none; }
.th-strip i { width: 8px; height: 20px; }
.th-edit { min-width: 0; display: flex; flex-direction: column; gap: 12px; }
.th-top { display: flex; align-items: flex-end; gap: 12px; flex-wrap: wrap; }
.th-nm { flex: 1; min-width: 180px; margin: 0; }
.th-random { margin-bottom: 0; }
.th-row3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; align-items: end; }
.th-glass { max-width: 100%; overflow: auto; display: grid; justify-items: safe center; }
.th-glass .glass { touch-action: pan-x pan-y !important; }
.th-row3 .fld { margin: 0; }
.th-seed { display: flex; align-items: center; gap: 6px; }
.th-seed input[type="color"] { width: 44px; height: 40px; padding: 2px; border: 1px solid var(--divider-color); border-radius: 6px; background: none; cursor: pointer; }
.th-hex { width: 96px; }
.th-body { display: grid; grid-template-columns: auto 1fr; gap: 20px; align-items: start; }
.th-preview { margin: 0; max-width: min(100%, 540px); display: grid; justify-items: center; gap: 8px; position: sticky; top: 0; }
.th-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.th-head h3 { margin: 0; }
.th-grid { list-style: none; margin: 8px 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 6px; }
.th-tok { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 8px; padding: 4px; border-radius: 8px; }
.th-tok.given { background: var(--df-sel); }
.th-sw { position: relative; width: 36px; height: 36px; border-radius: 8px; box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--primary-text-color) 25%, transparent); cursor: pointer; display: block; }
.th-sw.none { background: repeating-linear-gradient(45deg, transparent 0 4px, var(--divider-color) 4px 6px); }
.th-grid.off .th-tx { color: var(--secondary-text-color); }
.th-sw input { position: absolute; inset: 0; opacity: 0; width: 100%; height: 100%; cursor: pointer; }
.th-sw:focus-within { outline: 2px solid var(--primary-color); outline-offset: 2px; }
.th-tx { display: grid; font-size: 13px; min-width: 0; }
.th-tx code { font-size: 12px; color: var(--secondary-text-color); }
.th-badge { margin-left: 6px; font-size: 11px; color: var(--primary-color); }
.th-reset svg { width: 16px; height: 16px; }
.th-warn { grid-column: 1 / -1; margin: 0; display: flex; gap: 6px; font-size: 12px; line-height: 1.4; color: var(--primary-text-color); background: color-mix(in srgb, var(--warning-color) 13%, transparent); border-radius: 6px; padding: 6px 8px; }
.th-warn svg { width: 16px; height: 16px; flex: none; color: var(--warning-color); }
.th-fields { border: 0; margin: 0; padding: 0; min-width: 0; display: flex; flex-direction: column; gap: 12px; }
.th-fields .fld { margin: 0; }
.th-variants { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.th-name .th-note { display: block; font-size: 11px; color: var(--secondary-text-color); }
.th-own { grid-column: 1 / -1; margin: 0; }
.th-unsaved { margin-right: auto; align-self: center; font-size: 13px; color: var(--secondary-text-color); padding-left: 8px; }
/* What an assistant drew: a thumbnail of its picture (the history dialog, Connect your own AI's versions). */
.assist-pic { display: block; flex: none; width: 96px; aspect-ratio: 3 / 2; object-fit: contain; border-radius: 6px; background: var(--df-hover); }
/* An entry the cloud sent no picture of: said, not an empty box (the glass draws it live). */
.assist-pic.none { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px; box-sizing: border-box; padding: 2px 4px;
  border: 1px dashed var(--secondary-text-color); background: transparent; color: var(--secondary-text-color); font-size: 11px; line-height: 1.2; text-align: center; }
.assist-pic.none .i { width: 18px; height: 18px; fill: currentColor; opacity: .8; }
.assist-list li { display: flex; align-items: center; gap: 12px; padding: 8px 0; }
/* Connect your own AI (HA-80, HA-81): steps beside the waiting glass, then the versions beside the glass. */
ul.plain { list-style: none; margin: 0; padding: 0; }
.cai { max-width: 1280px; }
.cai h3 { margin: 0 0 8px; font-size: 16px; font-weight: 500; }
.cai-h { margin: 0 0 6px; font-size: 16px; font-weight: 500; }
.cai-how { margin: 0 0 20px; padding-left: 20px; line-height: 1.5; max-width: 58ch; }
.cai-wait, .cai-split { display: grid; gap: 32px; align-items: start; }
.cai-wait { grid-template-columns: minmax(320px, 1fr) minmax(0, 1.15fr); }
.cai-split { grid-template-columns: minmax(240px, 300px) minmax(0, 1fr); gap: 24px; }
/* The store page before a store is chosen: one button, another address behind a fold. */
.store-off { display: grid; gap: 12px; justify-items: start; max-width: 640px; }
.store-off p { margin: 0; line-height: 1.5; }
.store-off summary { cursor: pointer; color: var(--primary-color); font-size: 13px; font-weight: 500; padding: 2px 0; }
.store-off details { width: 100%; }
.store-address { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 4px 8px; align-items: center; margin-top: 8px; }
.store-address label { grid-column: 1 / -1; font-size: 12px; color: var(--secondary-text-color); }
.store-address input { height: 40px; padding: 0 12px; border: 1px solid var(--divider-color); border-radius: var(--df-radius); background: var(--card-background-color); color: inherit; font: inherit; }
/* One path (sign in → connect → waiting → connected): the step to take now, done steps as one ticked line. */
.link-path { display: grid; gap: 16px; }
.link-now { display: grid; gap: 10px; justify-items: start; }
.link-now p { margin: 0; line-height: 1.5; }
.link-done { display: flex; align-items: center; gap: 8px; margin: 0; }
.link-done .i { fill: var(--success-color); }
.link-consent summary { cursor: pointer; font-size: 13px; line-height: 1.45; color: var(--secondary-text-color); }
.link-change { color: var(--primary-color); font-weight: 500; white-space: nowrap; }
.link-path .link-more > * + * { margin-top: 12px; }
.link-path h4 { margin: 0 0 4px; font-size: 14px; font-weight: 500; }
.cai-help summary { cursor: pointer; color: var(--primary-color); font-size: 13px; font-weight: 500; padding: 2px 0; }
.cai-help[open] { width: 100%; }
.cai .link-panel .acts { display: flex; gap: 8px; margin: 4px 0 8px; }
.cai .link-panel .btn:not(.text) { height: 40px; padding: 0 20px; }
/* The MCP server address leads the page; a trial link's address stays the smaller one. */
.cai-address { padding: 16px 20px; margin-bottom: 24px; }
.link-address { grid-template-columns: minmax(0, 1fr) auto; gap: 6px 8px; align-items: center; }
.link-address > label, .link-address > p { grid-column: 1 / -1; margin: 0; }
.cai-address .link-address { margin: 0; }
.cai-address .link-address label { font-size: 16px; font-weight: 500; color: inherit; }
.cai-address .link-address input[readonly] { height: 48px; font: 500 20px ui-monospace, monospace; }
.cai-address .link-address .btn { height: 48px; border-radius: 24px; padding: 0 24px; }
.link-address.trial { padding-left: 12px; border-left: 3px solid var(--divider-color); font-size: 13px; }
.link-address.trial input[readonly] { height: 34px; font-size: 13px; }
.link-address.trial [role="timer"] { font-weight: 500; }
.link-who { display: flex; align-items: center; gap: 8px; }
.link-main .btn { margin-bottom: 8px; }
.link-trial { margin: 8px 0; font-size: 13px; }
.link-trial summary, .link-identity summary { cursor: pointer; font-size: 13px; color: var(--secondary-text-color); padding: 4px 0; }
.link-list { margin: 16px 0; }
.link-row { display: flex; align-items: flex-start; gap: 12px; padding: 10px 0; line-height: 1.5; }
.link-row .grow > .chip { display: flex; width: fit-content; margin-bottom: 4px; }
.link-row .grow { min-width: 0; }
.link-row + .link-row { border-top: 1px solid var(--divider-color); }
.link-sum { display: flex; gap: 8px; align-items: flex-start; color: var(--secondary-text-color); font-size: 13px; line-height: 1.45; }
.link-sum .i { flex: none; width: 18px; height: 18px; margin-top: 1px; }
.link-more summary { cursor: pointer; color: var(--primary-color); font-size: 13px; font-weight: 500; padding: 4px 0; }
.link-more[open] { padding: 4px 0 8px; }
.link-more ul.plain li { padding: 2px 0; }
.cai-clients .seg { display: flex; max-width: 100%; overflow-x: auto; margin-bottom: 10px; }
.cai-clients .seg button { flex: none; }
.cai-clients ol.cai-how { margin-bottom: 10px; }
.cai-doc { display: inline-flex; align-items: center; gap: 4px; color: var(--primary-color); font-weight: 500; }
.cai-doc svg { width: 16px; height: 16px; }
.cai-lead { display: flex; gap: 10px; align-items: flex-start; margin: 0 0 20px; padding: 12px 16px; border-radius: var(--df-radius); background: var(--df-hover); border-left: 3px solid var(--primary-color); }
.cai-lead svg { flex: none; width: 22px; height: 22px; margin-top: 1px; color: var(--primary-color); }
.cai-lead p { margin: 0; line-height: 1.5; max-width: 100ch; }
.cai-examples { margin-top: 20px; }
.cai-examples p { margin: 0 0 8px; }
.cai-asks { display: grid; gap: 8px; }
.cai-prompt.code { border-left-color: var(--divider-color); margin: 4px 0 10px; }
.cai-prompt code { flex: 1 1 260px; min-width: 0; overflow-wrap: anywhere; font: 13px/1.45 ui-monospace, monospace; }
.cai-more summary, .cai-conn summary { cursor: pointer; }
.cai-steps, .cai-conn, .cai-clients, .cai-examples, .cai-prompt { min-width: 0; }
.cai-more[open] summary { margin-bottom: 12px; }
.cai-conn.cai-more summary .grow { min-width: 0; }
.cai-more .cai-clients { margin-bottom: 4px; }
.cai-acts { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; width: 100%; }
.cai-acts .btn { justify-content: center; }
.cai-acts select { box-sizing: border-box; max-width: 100%; height: 36px; }
.cai-bar .more { margin-left: auto; }
.cai-below .cai-more { grid-column: 1 / -1; order: 3; }
@media (max-width: 600px) { .cai-clients .seg { flex-wrap: wrap; overflow: visible; border-radius: 12px; } .cai-clients .seg button { flex: 1 1 auto; border-top: 1px solid var(--divider-color); margin-top: -1px; } .cai-acts > * { flex: 1 1 100%; } .cai-acts select { width: 100%; } }
.seg button[aria-selected="true"] { background: var(--df-sel); color: var(--primary-color); }
.cai-clients p { margin: 0; line-height: 1.5; }
.cai-prompt { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 12px 14px; border-radius: var(--df-radius); background: var(--df-hover); border-left: 3px solid var(--primary-color); }
.cai-prompt q { flex: 1 1 260px; white-space: pre-line; font-style: italic; line-height: 1.45; }
.handoff { margin: 10px 0; }
.card.cai-conn.handoff { margin: 0 0 16px; }
.cai-conn.handoff > summary { flex-wrap: nowrap; }
.cai-conn.handoff > summary .grow { min-width: 0; }
.cai-conn.handoff > summary { position: sticky; top: 0; z-index: 2; min-height: 44px; margin: -12px -16px; padding: 8px 12px 8px 16px; background: var(--card-background-color); border-radius: var(--df-radius); }
.cai-conn.handoff[open] > summary { margin-bottom: 0; border-bottom: 1px solid var(--divider-color); border-radius: var(--df-radius) var(--df-radius) 0 0; }
.handoff-name { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; min-width: 0; }
.handoff-name .chip { height: auto; min-height: 24px; line-height: 16px; padding-block: 4px; box-sizing: border-box; white-space: normal; }
.handoff-toggle { flex: none; gap: 4px; padding: 0 12px 0 16px; }
.handoff-toggle .i { transition: transform .15s ease-out; }
.handoff[open] > summary .handoff-toggle .i { transform: rotate(180deg); }
@media (prefers-reduced-motion: reduce) { .handoff-toggle .i { transition: none; } }
.handoff-body { display: grid; gap: 12px; max-width: 720px; }
.cai-conn .handoff-body { padding: 14px 0 4px; }
.handoff p { margin: 0; line-height: 1.45; }
.lifetime { display: flex; align-items: center; gap: 8px; color: var(--secondary-text-color); }
.lifetime select { height: 40px; padding: 0 8px; font: inherit; color: var(--primary-text-color); background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: var(--df-radius); }
.link-asks { display: grid; gap: 8px; justify-items: start; }
.link-asks p { margin: 0; }
.link-asks .acts { display: flex; flex-wrap: wrap; gap: 8px; }
.handoff-access { display: grid; gap: 10px; padding-top: 12px; border-top: 1px solid var(--divider-color); }
.handoff-access:first-child { padding-top: 0; border-top: 0; }
.handoff-access .acts { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.handoff-prompt { display: grid; gap: 10px; justify-items: start; padding: 12px; border-radius: var(--df-radius); background: var(--df-hover); }
.handoff-prompt .text { line-height: 1.5; white-space: pre-line; overflow-wrap: anywhere; }
.handoff-which { display: flex; flex-wrap: wrap; gap: 8px 16px; }
.handoff-which label { display: flex; align-items: center; gap: 8px; min-width: 0; color: var(--secondary-text-color); }
.handoff-which select { min-width: 0; height: 40px; padding: 0 8px; font: inherit; color: var(--primary-text-color); background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: var(--df-radius); }
.handoff .handoff-steps details > summary { display: block; line-height: 24px; margin: 0; font-weight: 400; color: var(--secondary-text-color); cursor: pointer; list-style: none; }
.handoff .handoff-steps details > summary::-webkit-details-marker { display: none; }
.handoff .handoff-steps details[open] > summary { font-weight: 500; color: var(--primary-text-color); }
.handoff-steps details > :not(summary) { margin-top: 10px; }
.handoff-steps .link-now { gap: 10px; }
.cai-conn.handoff .handoff-details > summary, .handoff .handoff-details > summary { display: list-item; list-style: disclosure-closed inside; margin: 0; font-weight: 500; }
.cai-conn.handoff .handoff-details[open] > summary, .handoff .handoff-details[open] > summary { list-style-type: disclosure-open; margin-bottom: 12px; }
.handoff-done { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-height: 24px; color: var(--secondary-text-color); }
.handoff-done > .btn { margin: -8px 0; }
.handoff-done > .link-asks { flex-basis: 100%; margin-bottom: 8px; color: var(--primary-text-color); }
.handoff-state { display: flex; align-items: center; gap: 8px; font-weight: 500; }
.handoff-state .dot { width: 10px; height: 10px; border-radius: 50%; background: var(--disabled-text-color); flex: none; }
.handoff-state.editing .dot, .handoff-state.version .dot, .handoff-state.home .dot, .handoff-state.waiting .dot { background: var(--success-color); }
.handoff-state.quiet .dot { background: var(--warning-color); }
.handoff-version { display: flex; gap: 12px; align-items: flex-start; flex-wrap: wrap; }
.handoff-pic { flex: 0 0 140px; }
.handoff-pic .assist-pic { width: 100%; max-width: 140px; border-radius: 6px; }
.handoff-version > .grow { flex: 1 1 200px; }
@media (max-width: 600px) { .handoff-pic { flex: 1 1 100%; } .handoff-pic .assist-pic { width: min(100%, 240px); max-width: none; } }
.handoff .acts { display: flex; gap: 8px; flex-wrap: wrap; margin: 8px 0; }
.handoff-steps { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.handoff-steps > li { display: grid; grid-template-columns: 26px minmax(0, 1fr); gap: 10px; align-items: start; }
.handoff-steps .n { width: 24px; height: 24px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 13px; background: var(--df-hover); color: var(--secondary-text-color); }
.handoff-steps .n .i { width: 16px; height: 16px; fill: currentColor; }
.handoff-steps .next .n { background: var(--primary-color); color: var(--text-primary-color); }
.handoff-steps .done .n { background: var(--success-color); color: var(--text-primary-color); }
/* The step's own line says what the address is: the field keeps only the address and its key, one row (a phone has no room for more). */
.handoff-addr { display: flex; align-items: center; gap: 6px; padding: 4px 4px 4px 10px; border-radius: var(--df-radius); background: var(--df-hover); }
.handoff-addr code { flex: 1; min-width: 0; font: 500 13px ui-monospace, monospace; overflow-wrap: anywhere; user-select: all; }
.handoff-guide { color: var(--primary-color); white-space: nowrap; }
.handoff-guide .i { margin-left: 4px; vertical-align: -2px; width: 14px; height: 14px; fill: currentColor; }
.handoff-consent { font-size: 12px; }
.handoff ul.plain { margin: 4px 0; padding: 0; }
.handoff ul.plain li { margin: 6px 0; }
.handoff-details > summary { cursor: pointer; color: var(--primary-color); font-size: 13px; }
.cai-emu { display: grid; justify-items: center; gap: 10px; position: sticky; top: 16px; min-width: 0; }
.cai-split .cai-emu { justify-items: stretch; position: relative; top: auto; }
.cai-glass { justify-self: center; }
.cai-glass.fresh { animation: cai-land .7s cubic-bezier(.2, .8, .2, 1); }
.cai-status { margin: 6px 0 0; display: inline-flex; align-items: center; gap: 10px; font-weight: 500; padding: 6px 14px; border-radius: 18px; background: var(--df-hover); }
.cai-status.connected { background: color-mix(in srgb, var(--success-color) 14%, transparent); }
.cai-dot { width: 10px; height: 10px; border-radius: 50%; background: var(--secondary-text-color); }
.cai-status.connect .cai-dot { background: var(--primary-color); animation: cai-pulse 1.6s ease-in-out infinite; }
.cai-status.connected .cai-dot { background: var(--success-color); animation: cai-pulse 1.6s ease-in-out infinite; }
@keyframes cai-pulse { 0%, 100% { opacity: .3; transform: scale(.75); } 50% { opacity: 1; transform: scale(1); } }
.cai-hint { margin: 0; font-size: 13px; text-align: center; }
.cai-notes { display: grid; gap: 4px; }
.cai-hint.warn { color: color-mix(in srgb, var(--warning-color) 70%, var(--primary-text-color)); }
.cai-hint.warn p { margin: 0; }
.cai-versions { padding: 16px 10px 12px; max-height: calc(100vh - 120px); overflow: auto; position: sticky; top: 16px; }
.cai-vhead { display: flex; align-items: center; gap: 8px; padding: 0 6px 8px; }
.cai-vhead .sect { margin: 0; }
.cai-versions ul { display: grid; gap: 2px; }
.cai-sep { display: flex; align-items: center; gap: 8px; margin: 10px 6px 4px; font-size: 12px; color: var(--secondary-text-color); }
.cai-sep::after { content: ""; flex: 1; height: 1px; background: var(--divider-color); }
.cai-ver { width: 100%; display: flex; gap: 12px; align-items: center; text-align: left; padding: 8px; border: 1px solid transparent; border-radius: var(--df-radius);
  background: none; color: inherit; font: inherit; cursor: pointer; transition: background .15s; }
.cai-ver:hover { background: var(--df-hover); }
.cai-ver.on { background: var(--df-sel); border-color: color-mix(in srgb, var(--primary-color) 60%, transparent); }
.cai-ver:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
.cai-ver.fresh .assist-pic { animation: cai-land .9s cubic-bezier(.2, .8, .2, 1); }
@keyframes cai-land { from { transform: translateY(-6px) scale(.94); opacity: 0; } to { transform: none; opacity: 1; } }
.cai-ver .grow { display: grid; gap: 3px; justify-items: start; min-width: 0; }
.cai-vname { display: flex; align-items: center; gap: 6px; font-weight: 500; }
.cai-time { font-size: 12px; }
.cai-ver .assist-pic { width: 84px; box-shadow: 0 0 0 1px var(--divider-color); }
.cai-keys { margin: 10px 6px 0; font-size: 12px; }
.cai-dropped { margin: 10px 6px 0; font-size: 12px; }
.cai-bar { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; width: 100%; }
.cai-bar .btn.text { flex: none; }
.cai-bar h2 { font-size: 18px; font-weight: 400; margin: 0; white-space: nowrap; flex: 1 0 auto; }
.cai-bar select, .cai-acts select, .cai-belongs select { height: 34px; border-radius: 8px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: inherit; padding: 0 8px; }
.cai-belongs { width: 100%; }
.cai-belongs select { height: 40px; max-width: 100%; }
.cai-findings { width: 100%; display: grid; gap: 6px; font-size: 13px; }
.cai-findings li { display: flex; gap: 8px; align-items: baseline; }
.cai-conn { width: 100%; padding: 12px 16px; margin-top: 8px; box-sizing: border-box; }
/* Under the glass: the version's findings beside the connection, one above the other where there is no room. */
.cai-below { width: 100%; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr)); gap: 16px; align-items: start; margin-top: 6px; }
.cai-below .cai-conn { margin-top: 0; }
.cai-found { padding: 12px 16px; box-sizing: border-box; min-width: 0; }
.cai-found h3 { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 15px; }
.cai-found p { margin: 0; font-size: 13px; line-height: 1.5; }
.cai-found p + p { margin-top: 6px; }
.cai-conn summary { display: flex; align-items: center; gap: 8px; cursor: pointer; font-weight: 500; list-style: none; }
.cai-conn summary::-webkit-details-marker { display: none; }
.publish-shot { display: flex; justify-content: center; }
.publish-texts li { margin: 10px 0; }
.publish-texts input { width: 100%; margin-top: 4px; }
.cai-conn summary { flex-wrap: wrap; }
.cai-conn summary .grow { min-width: max-content; }
.cai-conn[open] summary { margin-bottom: 12px; }
.dnew .cai-sub { font-weight: 400; font-size: 13px; max-width: 24ch; text-align: center; }
@media (max-width: 1000px) {
  .cai-wait, .cai-split { grid-template-columns: minmax(0, 1fr); }
  .cai-versions { position: static; max-height: none; }
  .cai-emu { position: relative; top: auto; max-height: none; }
  .cai-split .cai-versions { order: 1; }
  .cai-keys { display: none; }
}
@media (max-width: 870px) {
  .top h1.wrap { white-space: normal; font-size: 17px; line-height: 1.2; }
  .link-address { grid-template-columns: minmax(0, 1fr); }
  .link-address.trial .btn { justify-self: start; padding: 0; }
  .cai-address .link-address input[readonly] { font-size: 18px; }
  .th { grid-template-columns: 1fr; }
  .th-list { border-right: 0; padding-right: 0; border-bottom: 1px solid var(--divider-color); padding-bottom: 8px; }
  .th-body { grid-template-columns: 1fr; }
  .th-preview { position: static; }
}
/* The same layout where the editor itself is narrow (data-tabs, set from its own width): HA's sidebar narrows it without narrowing the window. */
[data-tabs] .ed { grid-template-columns: minmax(0, 1fr); grid-template-rows: minmax(0, 1fr); }
[data-tabs] .ed > .pane, [data-tabs] .ed > .center { display: none; }
[data-tabs] .ed[data-m="devices"] > .pal, [data-tabs] .ed[data-m="tile"] > .insp { display: block; border: 0; }
[data-tabs] .ed[data-m="screen"] > .center { display: flex; }
[data-tabs] .mtabs { display: flex; border-top: 1px solid var(--divider-color); background: var(--card-background-color); flex: none; }
[data-tabs] .mtabs button { flex: 1; border: 0; background: none; height: 56px; display: grid; justify-items: center; align-content: center; gap: 2px; font-size: 12px; color: var(--secondary-text-color); cursor: pointer; min-width: 44px; }
[data-tabs] .mtabs button svg { width: 22px; height: 22px; }
[data-tabs] .mtabs button[aria-selected="true"] { color: var(--primary-color); }
[data-tabs] .stage { padding: 12px 2px; }
[data-tabs] .hide-narrow { display: none !important; }
[data-tabs] .top .nm-in { max-width: 30vw; width: 100%; min-width: 0; }
[data-tabs] .top .nm-wrap { min-width: 0; }
[data-tabs] .top .sel-board, [data-tabs] .top .sel-layout { max-width: 24vw; padding: 0 6px; }
[data-tabs] .top .btn.tb { padding: 0 8px; }
@media (max-width: 870px) {
  .ed { grid-template-columns: minmax(0, 1fr); grid-template-rows: minmax(0, 1fr); }
  .ed > .pane, .ed > .center { display: none; }
  .ed[data-m="devices"] > .pal, .ed[data-m="tile"] > .insp { display: block; border: 0; }
  .ed[data-m="screen"] > .center { display: flex; }
  .mtabs { display: flex; border-top: 1px solid var(--divider-color); background: var(--card-background-color); flex: none; }
  .mtabs button { flex: 1; border: 0; background: none; height: 56px; display: grid; justify-items: center; align-content: center; gap: 2px; font-size: 12px; color: var(--secondary-text-color); cursor: pointer; min-width: 44px; }
  .mtabs button svg { width: 22px; height: 22px; }
  .mtabs button[aria-selected="true"] { color: var(--primary-color); }
  .hero { grid-template-columns: 1fr; padding: 24px; }
  .stage { padding: 12px 2px; }
  .hide-narrow { display: none !important; }
  .top .nm-in { max-width: 30vw; width: 100%; min-width: 0; }
  .top .nm-wrap { min-width: 0; }
  .top .sel-board, .top .sel-layout { max-width: 24vw; padding: 0 6px; }
  .top .btn.tb { padding: 0 8px; }
  .top .toend .btn { padding: 0 6px; }
  .top .toend { gap: 0; }
  .top:has(.toend) h1 { margin: 0 4px 0 0; }
}
/* On a phone the editor's bar is icons only (each keeps its name and tooltip), so its ⋮ is never pushed off the screen. */
@media (max-width: 600px) {
  .top { gap: 0; }
  .top .btn.tb { width: 40px; padding: 0; flex: none; }
  .top .btn.tb svg { width: 24px; height: 24px; }
  .top .btn.tb span { display: none; }
  /* The note sits under the editor's bar, over the upper edge of what is there: at the bottom it lay over Save, Discard and the
     tabs. Nothing moves for it, or a press at that moment would hit another row. */
  .app:has(.ed) ~ .toast { top: 64px; bottom: auto; left: 8px; right: 8px; transform: none; justify-content: space-between; max-width: none; box-sizing: border-box; min-height: 48px; animation: none; }
}
@media (prefers-reduced-motion: reduce) { *, *::before, *::after { transition: none !important; animation: none !important; } }
.row.wrap { flex-wrap: wrap; }
.plainbtn { border: 0; background: none; padding: 0; cursor: pointer; display: block; width: 100%; color: inherit; }
.chipbtn { border: 0; cursor: pointer; font: inherit; font-size: 12px; font-weight: 500; }
.store-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; margin-bottom: 8px; }
.store-controls .search { margin: 0; min-width: 220px; }
.fld.inline { margin: 0; grid-auto-flow: column; align-items: center; gap: 8px; }
.fld.inline select { height: 36px; width: auto; }
.store-tags { margin: 4px 0 8px; gap: 6px; }
.store-stats { font-size: 12.5px; }
.store-stars { color: var(--primary-text-color); font-weight: 500; }
ul.plain.store-versions { margin-bottom: 16px; }
.store-versions li, .store-ratings li { padding: 6px 0; border-bottom: 1px solid var(--divider-color); }
.store-hist { display: grid; gap: 2px; max-width: 320px; margin-bottom: 8px; font-size: 12px; }
.store-hist .bar { flex: 1; height: 8px; border-radius: 4px; background: var(--df-hover); overflow: hidden; }
.store-hist .bar i { display: block; height: 100%; background: var(--primary-color); }
.rate-stars { display: inline-flex; gap: 2px; margin-bottom: 8px; }
.rate-stars button { border: 0; background: none; font-size: 28px; line-height: 1; cursor: pointer; color: var(--divider-color); padding: 2px; border-radius: 4px; }
.rate-stars button.on { color: var(--warning-color); }
.rate-stars button:focus-visible { outline: 2px solid var(--primary-color); }
textarea.inp { height: auto; padding: 8px 10px; resize: vertical; width: 100%; box-sizing: border-box; }
textarea.inp.code { font-size: 12.5px; }
.adopt { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 320px); gap: 20px; }
.adopt-preview .gl { display: grid; place-items: center; }
.adopt-form { min-width: 0; } /* a long line of code scrolls in its box, the dialog keeps the phone's width */
.adopt.places .adopt-preview { position: sticky; top: -8px; margin-top: -8px; padding-top: 8px; align-self: start; z-index: 2; background: var(--card-background-color); }
.adopt.places { grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr); }
.dlg.wide:has(.adopt.places) { max-width: 1280px; }
.connect-paste > summary { cursor: pointer; color: var(--primary-color); padding: 10px 0; }
.connect-glass .parts { overflow: visible; z-index: 3; position: absolute; inset: 0; width: 100%; height: 100%; }
.crow, .fold, .connect-glass { --lit: color-mix(in srgb, var(--primary-color) 74%, black); }
.parts .keep { fill: white; }
.parts .cut { fill: black; }
.parts .dim { fill: black; opacity: .25; pointer-events: none; }
.parts .part { fill: transparent; stroke: none; cursor: pointer; }
@media (hover: hover) { .parts .part:hover { fill: color-mix(in srgb, var(--primary-color) 14%, transparent); } }
.parts .part.lit { fill: color-mix(in srgb, var(--primary-color) 26%, transparent); }
.parts .part.small { fill: transparent; }
.parts .corner { fill: none; stroke: white; stroke-width: 1.5px; vector-effect: non-scaling-stroke; pointer-events: none; }
.parts .corner.under { stroke: black; stroke-width: 3.5px; stroke-opacity: .75; }
.parts.picked .corner { opacity: .2; }
.parts .ring { pointer-events: none; }
.parts .ring rect { fill: none; vector-effect: non-scaling-stroke; }
.parts .ring .edge { stroke: white; stroke-width: 6px; }
.parts .ring .line { stroke: var(--lit); stroke-width: 3px; }
.part-name { z-index: 3; position: absolute; max-width: 70%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; box-sizing: border-box; padding: 2px 8px; border-radius: 6px; background: var(--lit); color: white; font-size: 13px; font-weight: 500; line-height: 18px; box-shadow: 0 0 0 1.5px white; pointer-events: none; }
@media (prefers-reduced-motion: no-preference) {
  .parts .ring { animation: part-pulse .45s ease-out; }
  @keyframes part-pulse { 0% { opacity: .2; } 45% { opacity: 1; } 70% { opacity: .55; } 100% { opacity: 1; } }
}
.crow { border-bottom: 1px solid var(--divider-color); }
.crow > button.crow-head { all: unset; box-sizing: border-box; display: grid; grid-template-columns: minmax(0, 1fr) auto 24px; gap: 2px 10px; align-items: center; width: 100%; min-height: 56px; padding: 8px 10px; cursor: pointer; border-radius: 8px; }
.crow > button.crow-head:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
.crow-head b, .crow-head .from { overflow: hidden; text-overflow: ellipsis; }
.crow-head .from { grid-column: 1; font-size: 13px; color: var(--secondary-text-color); }
.crow-head .from.none { color: var(--warning-color); }
.crow-head .val { grid-column: 2; grid-row: 1 / span 3; font-weight: 500; white-space: nowrap; }
.crow-head > :last-child { grid-column: 3; grid-row: 1 / span 3; }
.crow-head .where { grid-column: 1; display: flex; align-items: center; gap: 6px; font-size: 13px; color: var(--secondary-text-color); --mdc-icon-size: 16px; }
.crow-head .where > * { flex: none; }
.crow.lit > button.crow-head, .crow.lit > button.crow-head :is(.from, .val, .where) { background: var(--lit, var(--primary-color)); color: white; }
.crow.lit > button.crow-head :is(.from, .val, .where) { background: none; }
.offarrow { position: absolute; z-index: 5; max-width: 60%; padding: 5px 10px; border-radius: 14px; background: var(--primary-color); color: var(--text-primary-color, white); font-size: 13px; pointer-events: none; }
.offarrow.up { top: 6%; left: 50%; transform: translateX(-50%); }
.offarrow.down { bottom: 6%; left: 50%; transform: translateX(-50%); }
.offarrow.left { left: 4%; top: 50%; transform: translateY(-50%); }
.offarrow.right { right: 4%; top: 50%; transform: translateY(-50%); }
.offarrow.none { left: 50%; top: 50%; transform: translate(-50%, -50%); }
.connect-glass.scrolls .glass { touch-action: none; }
.connect-glass.turns .glass { touch-action: pan-y; }
.fold { border-bottom: 1px solid var(--divider-color); }
.fold-head { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 48px; padding: 8px 10px; border: 0; background: none; color: var(--primary-text-color); font: inherit; text-align: start; cursor: pointer; }
.fold-head b { flex: 1; }
.crow-offer { margin: 0 0 6px 4px; max-width: 100%; height: auto; min-height: 40px; white-space: normal; text-align: start; }
.fold-head.lit, .fold-head.lit .muted { background: var(--lit); color: white; border-radius: 8px; }
.crow-body { display: grid; gap: 8px; padding: 8px 10px 14px; }
.crow-body p { margin: 0; }
.cpick { display: grid; gap: 6px; }
.cpick .inp { width: 100%; box-sizing: border-box; }
.cpick-list { display: grid; max-height: 264px; overflow: auto; border: 1px solid var(--divider-color); border-radius: 8px; }
.cpick-row { all: unset; box-sizing: border-box; display: flex; justify-content: space-between; align-items: center; gap: 12px; min-height: 44px; padding: 6px 12px; cursor: pointer; overflow-wrap: anywhere; }
.cpick-row + .cpick-row { border-top: 1px solid var(--divider-color); }
.cpick-row:hover { background: color-mix(in srgb, var(--primary-color) 8%, transparent); }
.cpick-row:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
.cpick-row b { white-space: nowrap; font-weight: 500; }
.cpick-more { font-size: 13px; }
.cpick-list .muted { padding: 8px 12px; }
.cpick-off { justify-self: start; }
.cshare .inp { width: 90px; display: inline-block; }
.crow-key { font-size: 12px; color: var(--secondary-text-color); margin: 0; }
.port-row { display: grid; gap: 6px; padding: 10px 0; border-bottom: 1px solid var(--divider-color); }
.port-row select.inp { min-width: 0; flex: 1 1 220px; }
.port-row .port-filter { max-width: 220px; }
@media (max-width: 760px) { .adopt, .adopt.places { grid-template-columns: 1fr; } .adopt.places .adopt-preview { order: -1; padding-bottom: 8px; border-bottom: 1px solid var(--divider-color); } }
.connect-open { color: var(--warning-color); }
.connect-samples { font-size: 13px; margin: 0 0 8px; overflow-wrap: anywhere; }
.adopt-actions li { overflow-wrap: anywhere; }
.adopt-findings li, .doc-check li { padding: 3px 0; font-size: 13px; }
.share { display: grid; gap: 14px; outline: none; max-width: 760px; margin: 0 auto; }
.share > * { margin: 0; min-width: 0; }
.share-top { display: grid; grid-template-columns: 300px minmax(0, 1fr); gap: 20px; align-items: start; }
.share-top .gl { min-height: 180px; display: grid; place-items: center; background: var(--df-canvas); border-radius: 12px; overflow: hidden; }
.share-licence { border: 0; padding: 0; min-width: 0; }
.share-licence legend { padding: 0; }
.dlg.wide:has(.share) { max-width: 840px; }
.store-shot { margin-bottom: 16px; }
.share-licence .chk { align-items: center; font-size: 14px; color: inherit; min-height: 32px; }
.share textarea { box-sizing: border-box; width: 100%; padding: 10px 12px; border: 1px solid var(--divider-color); border-radius: 6px; background: var(--card-background-color); color: inherit; font: inherit; line-height: 1.45; resize: vertical; }
.share textarea:focus { border-color: var(--primary-color); outline: none; box-shadow: 0 0 0 1px var(--primary-color); }
.share-md { min-height: 160px; padding: 10px 12px; border: 1px solid var(--divider-color); border-radius: 6px; box-sizing: border-box; }
.share-photos li { padding: 6px 0; }
.share-photos img { object-fit: cover; border-radius: 6px; flex: none; }
.share-photos .filebtn { position: relative; }
.share-photos .filebtn input { position: absolute; inset: 0; opacity: 0; cursor: pointer; width: 100%; height: 100%; }
.share-photos .filebtn:focus-within { outline: 2px solid var(--primary-color); outline-offset: 2px; }
.share-done .inp { min-width: 200px; }
a.share-go { text-decoration: none; display: inline-flex; align-items: center; justify-content: center; }
@media (max-width: 700px) { .share-top { grid-template-columns: 1fr; gap: 12px; } }
.md { overflow-wrap: anywhere; line-height: 1.5; }
.md > :first-child { margin-top: 0; }
.md > :last-child { margin-bottom: 0; }
.md h3, .md h4, .md h5, .md h6 { margin: 16px 0 6px; font-weight: 500; font-size: 16px; }
.md h3 { font-size: 18px; }
.md p, .md ul, .md ol { margin: 0 0 10px; }
.md ul, .md ol { padding-left: 22px; }
.md table { border-collapse: collapse; display: block; overflow-x: auto; margin: 0 0 10px; }
.md th, .md td { border: 1px solid var(--divider-color); padding: 4px 8px; text-align: left; }
.md blockquote { margin: 0 0 10px; padding-left: 12px; border-left: 3px solid var(--divider-color); color: var(--secondary-text-color); }
.md pre { overflow-x: auto; padding: 8px 10px; background: var(--df-hover); border-radius: 6px; }
.works-with { margin: 12px 0; }
.works-with li { min-height: 40px; }
.works-edit .lbl { font-size: 12px; color: var(--secondary-text-color); }
.works-edit select { height: 32px; max-width: 160px; }
.gate-lines li { padding: 4px 0; font-size: 13px; }
.adopt-earlier { margin: 8px 0; }
.adopt-earlier > summary { cursor: pointer; color: var(--secondary-text-color); }
.my-shares { margin-top: 24px; }
.share-row > .btn { justify-self: start; }
.share-row { display: grid; gap: 6px; padding: 10px 0; border-bottom: 1px solid var(--divider-color); }
.home-updates { display: grid; gap: 8px; margin-bottom: 16px; padding: 10px 16px; }
.publish-ports { width: 100%; border-collapse: collapse; font-size: 13px; margin-bottom: 8px; }
.publish-ports th { text-align: left; font-weight: 500; color: var(--secondary-text-color); padding: 4px; }
.publish-ports td { padding: 4px; }
.publish-ports .inp { height: 32px; }
/* Narrow (a phone, 390 px): one stacked block per port, each field under its own label, instead of a squeezed table. */
@media (max-width: 600px) {
  .publish-ports thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .publish-ports, .publish-ports tbody, .publish-ports tr, .publish-ports td { display: block; }
  .publish-ports tr { padding: 10px 0; border-bottom: 1px solid var(--divider-color); }
  .publish-ports td { padding: 2px 0; }
  .publish-ports td::before { content: attr(data-label); display: block; font-size: 12px; color: var(--secondary-text-color); margin-top: 4px; }
  .publish-ports td .inp { width: 100%; box-sizing: border-box; height: 40px; }
  .publish-ports td:last-child { display: flex; align-items: center; gap: 8px; }
  .publish-ports td:last-child::before { margin: 0; order: 2; }
  .publish-ports td code { word-break: break-all; font-size: 13px; }
}
.publish-out { padding: 8px 12px; margin-top: 8px; }
.publish-out pre { max-height: 280px; overflow: auto; font-size: 12px; margin: 8px 0 0; }
.doc-editor { display: grid; gap: 10px; }
`;
