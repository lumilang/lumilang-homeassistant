import { render } from "preact";
import { DisplaysApp } from "./App";
import { mockApi } from "./api/mock";
import type { Api } from "./api/types";
import { hasDesignApi, wsApi } from "./api/ws";
import { leave } from "./context";
import type { Hass } from "./hass";
import { translator } from "./i18n";
import { screenFor } from "./route";
import { css } from "./styles";

interface Route { prefix: string; path: string }

/**
 * The "Displays" sidebar panel (panel_custom): the designs home and editor for admins, and (route.ts) the virtual
 * panel and mirror views, drawn by lumilang.js's elements.
 */
export class DisplaysPanel extends HTMLElement {
  private _hass?: Hass;
  private _narrow = false;
  private _route: Route = { prefix: "/lumilang", path: "" };
  private _api?: Promise<Api>;
  private _root: ShadowRoot;
  private _screen: HTMLElement | null = null;
  private _raf = 0;
  /** The URL (path and query) the app last drew, where a refused Back returns to. */
  private _shown: string | null = null;

  constructor() {
    super();
    this._root = this.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = css;
    this._root.append(style, document.createElement("div"));
  }

  set hass(h: Hass) {
    this._hass = h;
    // HA's light/dark setting: the theme's variables follow it by themselves; this sets native controls' and scrollbars'.
    const dark = h.themes?.darkMode;
    if (dark === undefined) this.removeAttribute("mode");
    else if (this.getAttribute("mode") !== (dark ? "dark" : "light")) this.setAttribute("mode", dark ? "dark" : "light");
    this._schedule();
  }
  get hass(): Hass | undefined { return this._hass; }
  set narrow(n: boolean) { this._narrow = n; this._schedule(); }
  set route(r: Route) { this._route = r; this._schedule(); }
  /** Home Assistant loads the card (`config.card`) with a page it opens. A tab that was open before the integration came has
   *  not got it, so the card would be missing until a reload: the same address, so it runs once. */
  set panel(p: { config?: { card?: string } | null } | undefined) {
    if (p?.config?.card) import(/* @vite-ignore */ p.config.card).catch(() => {});
  }

  connectedCallback() {
    window.addEventListener("location-changed", this._onLocation);
    window.addEventListener("popstate", this._onLocation);
    this._schedule();
  }
  disconnectedCallback() {
    window.removeEventListener("location-changed", this._onLocation);
    window.removeEventListener("popstate", this._onLocation);
    render(null, this._root.lastElementChild as HTMLElement);
    this._shown = null;
  }

  /** Browser Back or a link inside the page while the editor has unsaved changes: return, ask, then go if told to. */
  private _onLocation = () => {
    const here = location.pathname + location.search;
    if (leave.guard && this._shown && here !== this._shown && location.pathname.startsWith(this._route.prefix)) {
      const guard = leave.guard;
      history.pushState(null, "", this._shown);
      guard().then((ok) => {
        if (!ok) return;
        leave.guard = null;
        history.pushState(null, "", here);
        this._schedule();
      });
      return;
    }
    this._schedule();
  };

  /** Renders at most once a frame: HA sets `hass` on every state change in the house. */
  private _schedule() {
    if (this._raf) return;
    this._raf = requestAnimationFrame(() => {
      this._raf = 0;
      this._render();
    });
  }

  private _navigate = (path: string, opts?: { replace?: boolean }) => {
    const url = `${this._route.prefix}${path}`;
    this._shown = url;
    if (opts?.replace) history.replaceState(null, "", url);
    else history.pushState(null, "", url);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: !!opts?.replace } }));
  };

  private _render() {
    const hass = this._hass;
    if (!hass || !this.isConnected) return;
    const screen = screenFor(location.search, hass.user?.is_admin !== false);
    if (screen.kind === "panel") return this._showScreen("lumilang-panel", null);
    if (screen.kind === "mirror") return this._showScreen("lumilang-card", screen.id);
    this._screen?.remove();
    this._screen = null;
    this._api ??= hasDesignApi(hass).then((ok) => (ok ? wsApi(() => this._hass!) : mockApi({ hass: () => this._hass, store: localStorage, firstOpen: true })));
    this._api.then((api) => {
      const path = location.pathname.startsWith(this._route.prefix) ? location.pathname.slice(this._route.prefix.length) : this._route.path;
      this._shown = location.pathname + location.search;
      render(
        <DisplaysApp
          hass={this._hass!}
          api={api}
          narrow={this._narrow}
          path={path}
          navigate={this._navigate}
          onMenu={() => this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true }))}
        />,
        this._root.lastElementChild as HTMLElement,
      );
    });
  }

  /** lumilang.js's elements, once defined (it loads beside this module, in either order). */
  private _showScreen(tag: string, mirror: string | null) {
    render(null, this._root.lastElementChild as HTMLElement);
    this._shown = null;
    if (!this._screen || this._screen.localName !== tag || (this._screen as any)._mirror !== mirror) {
      this._screen?.remove();
      const el = document.createElement(tag) as any;
      el._mirror = mirror;
      el.style.height = "100dvh";
      this._screen = el;
      this._root.append(el);
      customElements.whenDefined(tag).then(() => {
        if (this._screen !== el) return;
        if (mirror) el.setConfig({ mirror, page: true });
        el.hass = this._hass;
      });
      return;
    }
    if (customElements.get(tag)) (this._screen as any).hass = this._hass;
  }
}

(function define() {
  // HA may swap in a scoped-registry polyfill after this module runs; define where it defines its own root.
  // A page that is gone (a test's environment torn down while this still polls) has no registry to ask.
  if (typeof customElements === "undefined") return;
  if (!customElements.get("home-assistant")) return void setTimeout(define, 50);
  if (!customElements.get("lumilang-displays")) return customElements.define("lumilang-displays", DisplaysPanel);
  // Home Assistant loads this file again under a new address once the integration is updated. A tab that was open all along
  // keeps the page it had: only a reload changes that, so the person is told, in Home Assistant's own message.  @req HA-305
  const home = document.querySelector("home-assistant") as (HTMLElement & { hass?: Hass }) | null, t = translator(home?.hass?.language);
  home?.dispatchEvent(new CustomEvent("hass-notification", { detail: { message: t("common.updated"), duration: -1, action: { text: t("common.reload"), action: () => location.reload() } } }));
})();
