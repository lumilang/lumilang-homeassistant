/* A theme's own fields, as Themes edits them (docs/ux/editor.md "Themes"): its brightness (or a light and a dark variant),
 * one colour, a style, Random, and every colour the panel defines, graded as the panel grades it. Themes shows them beside
 * its list and glass; the setup's devices step (docs/ux/journey.md §2) beside the tiles they recolour. */
import type { ComponentChildren } from "preact";
import { useMemo } from "preact/hooks";
import { useApp } from "../context";
import {
  DIRECTIONS, derived, errorText, fresh, grade, isToken, modesOf, movedText, randomSeedFor, randomVariants, tokenName,
  type Kind, type Mode, type VariantDraft,
} from "../theme/custom";
import { Icon } from "../ui/Icon";

const HEX = /^#[0-9a-fA-F]{6}$/;
const KINDS: Kind[] = ["dark", "light", "night", "pair"];

/** A theme's colours as they are edited: one variant, or a light and a dark one. */
export interface ThemeDraft { kind: Kind; variants: Partial<Record<Mode, VariantDraft>> }

/** The variant shown of `d` (`at` where it has it, else its first). */
export const modeIn = (d: ThemeDraft, at: Mode): Mode => (modesOf(d.kind).includes(at) ? at : modesOf(d.kind)[0]);

/** `d` as one mode, or a light and a dark variant: a variant it gains starts as the one shown (`at`). */
export function withKind(d: ThemeDraft, kind: Kind, at: Mode): ThemeDraft {
  const shown = d.variants[modeIn(d, at)] ?? fresh();
  return { kind, variants: Object.fromEntries(modesOf(kind).map((m) => [m, d.variants[m] ?? shown])) };
}

export interface ThemeFieldsProps {
  value: ThemeDraft;
  /** The variant being edited (a pair's dark or light). */
  at: Mode;
  onAt: (m: Mode) => void;
  onChange: (d: ThemeDraft) => void;
  /** The colour tokens shown: the chosen panel's, else lumilang-theme's. */
  tokens: string[];
  readOnly?: boolean;
  /** Beside Random: the theme's name. */
  top?: ComponentChildren;
  /** After the colour and the style: which panel's colours. */
  extra?: ComponentChildren;
  /** Beside the colours: the theme on a glass. */
  preview?: ComponentChildren;
}

export function ThemeFields(p: ThemeFieldsProps) {
  const { t } = useApp();
  const open = p.value;
  const mode = modeIn(open, p.at);
  const d = open.variants[mode] ?? fresh();
  const g = useMemo(() => grade({ ...d, mode }), [JSON.stringify(d), mode]);
  const all = useMemo(() => derived(open.variants), [JSON.stringify(open.variants)]);
  const set = (patch: Partial<VariantDraft>) => p.onChange({ ...open, variants: { ...open.variants, [mode]: { ...d, ...patch } } });
  const override = (token: string, colour: string | null) => {
    const overrides = { ...d.overrides };
    if (colour) overrides[token] = colour.toLowerCase();
    else delete overrides[token];
    set({ overrides });
  };
  const setKind = (kind: Kind) => {
    p.onChange(withKind(open, kind, mode));
    p.onAt(kind === "pair" ? (mode === "light" ? "light" : "dark") : kind);
  };
  return (
    <>
      <fieldset class="th-fields" disabled={p.readOnly}>
        <div class="th-top">
          {p.top}
          <button class="btn big th-random" title={t("theme.random_hint")} onClick={() => p.onChange({ ...open, variants: randomVariants(open.kind) })}>
            <Icon name="dice-5" />{t("theme.random")}
          </button>
        </div>
        <div class="fld">
          <span class="lbl" id="df-th-mode">{t("theme.mode")}</span>
          <div class="seg" role="group" aria-labelledby="df-th-mode">
            {KINDS.map((k) => <button aria-pressed={open.kind === k} onClick={() => setKind(k)}>{t(`theme.mode.${k}`)}</button>)}
          </div>
        </div>
        {open.kind === "pair" && (
          <div class="th-variants" role="tablist" aria-label={t("theme.variant")}>
            {(["dark", "light"] as const).map((m) => (
              <button role="tab" class="tab" aria-selected={mode === m} onClick={() => p.onAt(m)}>{t(`theme.variant.${m}`)}</button>
            ))}
            <span class="fine">{t("theme.pair_hint")}</span>
          </div>
        )}
        <div class="th-row3">
          <div class="fld">
            <label for="df-th-seed">{t("theme.seed")}</label>
            <span class="th-seed">
              <input type="color" aria-label={t("theme.seed")} value={d.seed} onInput={(e) => set({ seed: (e.target as HTMLInputElement).value })} />
              <input id="df-th-seed" class="th-hex" value={d.seed} spellcheck={false} title={t("theme.seed_hint")}
                onChange={(e) => { const v = (e.target as HTMLInputElement).value.trim(); if (HEX.test(v)) set({ seed: v.toLowerCase() }); else (e.target as HTMLInputElement).value = d.seed; }} />
              <button class="icb" aria-label={t("theme.random_seed")} title={t("theme.random_seed_hint")} onClick={() => set({ seed: randomSeedFor({ ...d, mode }) })}><Icon name="dice-5" /></button>
            </span>
          </div>
          <div class="fld">
            <label for="df-th-dir">{t("theme.direction")}</label>
            <select id="df-th-dir" value={d.direction} onChange={(e) => set({ direction: (e.target as HTMLSelectElement).value })}>
              {DIRECTIONS.map((x) => <option value={x.id}>{x.name}</option>)}
            </select>
          </div>
          {p.extra}
        </div>
      </fieldset>
      {g.error && <div class="alert err" role="alert"><Icon name="alert-circle-outline" /><span>{errorText(t, g.error)}</span></div>}
      {!g.error && !all && <div class="alert err" role="alert"><Icon name="alert-circle-outline" /><span>{t("theme.other_variant", { variant: t(`theme.variant.${mode === "dark" ? "light" : "dark"}`) })}</span></div>}
      {mode === "night" && <div class="alert" role="status"><Icon name="weather-night" /><span>{t("theme.night_hint")}</span></div>}
      <div class="th-body">
        {p.preview}
        <div class="th-colours">
          <div class="th-head">
            <h3>{t("theme.colours")}</h3>
            {!p.readOnly && Object.keys(d.overrides).length > 0 && <button class="btn text" onClick={() => set({ overrides: {} })}>{t("theme.reset_all")}</button>}
          </div>
          <p class="fine">{t("theme.colours_hint")}</p>
          <ul class={`th-grid${g.tokens ? "" : " off"}`}>
            {p.tokens.map((k) => {
              const given = d.overrides[k];
              const own = !isToken(k); // the panel's own token: a plain colour lumilang-theme does not grade
              const showing = own ? given : mode === "night" ? g.tokens?.[k] : g.tokens?.[k] ?? given;
              const moved = g.moved[k];
              return (
                <li class={`th-tok${given ? " given" : ""}${moved ? " moved" : ""}`} data-token={k}>
                  <label class={`th-sw${showing ? "" : " none"}`} style={{ background: showing }} title={t("theme.override", { token: tokenName(t, k) })}>
                    <input type="color" disabled={p.readOnly} aria-label={t("theme.override", { token: tokenName(t, k) })} value={given ?? showing ?? d.seed}
                      onChange={(e) => override(k, (e.target as HTMLInputElement).value)} />
                  </label>
                  <span class="th-tx">
                    <span>{tokenName(t, k)}{given && <small class="th-badge">{t("theme.changed")}</small>}</span>
                    <code>{showing ?? "–"}</code>
                  </span>
                  {given && !p.readOnly && <button class="icb th-reset" aria-label={t("theme.reset", { token: tokenName(t, k) })} title={t("theme.reset", { token: tokenName(t, k) })} onClick={() => override(k, null)}><Icon name="close" /></button>}
                  {moved && <p class="th-warn" role="status"><Icon name="alert-circle-outline" />{movedText(t, k, given, moved)}</p>}
                  {own && <p class="th-own fine">{t(given ? "theme.own_token" : "theme.own_token_unset")}</p>}
                </li>
              );
            })}
          </ul>
          <p class="fine">{t("theme.colour_only")}</p>
        </div>
      </div>
    </>
  );
}
