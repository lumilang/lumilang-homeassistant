/* The editor's websocket contract with the integration: docs/api.md §1. */
import type { Wired, Wiring } from "../model/wiring";
import type { Json, Obj } from "../compile/py";

export type Size = "1x1" | "2x1" | "2x2";
export const SIZES: Size[] = ["1x1", "2x1", "2x2"];

/** A UI-66 `while` entry: exactly one condition, then a look and optional timing. `state` is a panel state or a value
 * string (`{state == 'on'}`); `$` and `expr` are an entry saved before the value language. */
export interface WhileEntry {
  state?: string;
  $?: string;
  expr?: string;
  [look: string]: unknown;
}

export type ActionSeq = Record<string, unknown>[];
/** spec.py's `tap`: toggle, none, or an action sequence. */
export type Tap = "toggle" | "none" | ActionSeq;
/** A tile's `hold`: an action sequence, a page, the panel's sheet, or nothing. */
export type Hold = ActionSeq | { page: number } | "more_info" | "none";

export interface Tile {
  entity?: string;
  tile?: string;
  size?: Size;
  /** Its cell on a grid page, [column, row] from the top left (HA-50); unset, or taken, the first free one. */
  at?: [number, number];
  name?: string;
  icon?: string;
  tap?: Tap;
  hold?: Hold;
  /** What the tile shows of what the entity offers (inspector "Shows"); absent means all it has. */
  features?: string[];
  while?: WhileEntry[];
  page?: number;
  min?: number;
  max?: number;
  /** A sensor's history card: how it draws its hours, one of history.py `CHARTS`; absent, thin bars (HA-49). */
  chart?: string;
  /** A camera's or a player's picture: how it sits (camera_feed.py `FITS`); absent, it fills the tile, edges cut (HA-170). */
  fit?: "cover" | "contain" | "fill" | "none";
  /** What `fit: cover` keeps, in CSS `object-position` words; absent, the middle (HA-170). */
  "object-position"?: string;
  /** A script tile: the field its control drives (HA-25); absent, the tile is a button. */
  field?: string;
  /** A script tile: its other fields' constants. */
  data?: Record<string, Json>;
  /** An alarm panel's 2x2 tile: its keys arm and disarm it (never with a code); absent, it only shows (HA-74). */
  write?: boolean;
  /** Wired by hand: any entity is accepted, and what can still be checked is (display-fleet HA-5). */
  override?: boolean;
  /** A drawn tile (`tile: lumilang`): its node, what it reads and what its taps run, and the rows it asks for. */
  node?: Record<string, Json>;
  rows?: number;
  bindings?: Record<string, Json>;
  actions?: Record<string, Json>;
  /** A tile of a screen an AI drew: the drawn screen it came from, which "Change with AI" goes on from (HA-174). */
  made?: { draft: string; at?: string };
}

/** How a page lays its tiles out (spec.py `LAYOUTS`, docs/ux/layouts.md): pages of a grid, one scrolling grid, one snapping
 * strip, one tile a screen, a grid under its first tile drawn across the glass (hero), one scrolling column (list), the
 * first tile as tall as the page beside a grid (split), one scrolling grid in groups under headings (sections), or one
 * document for every screen size, whose panel finds the columns itself (flow, for all pages of a design). */
export type Layout = "grid" | "scroll" | "carousel" | "focus" | "hero" | "list" | "split" | "sections" | "bedside" | "flow";
export const LAYOUTS: Layout[] = ["grid", "scroll", "carousel", "focus", "hero", "list", "split", "sections", "bedside", "flow"];
/** The layouts a design that is not one document yet is offered ("one tile per page" read as one huge tile): `focus` is
 * no choice any more. A design that chose it keeps it and compiles as before, and a round or narrow
 * glass still shows one tile a screen by itself (HA-58). */
export const OFFERED: Layout[] = ["flow", ...LAYOUTS.filter((l) => l !== "focus" && l !== "flow")];
/** The layouts that keep every tile on one screen and scroll it. */
export const SCROLLING: Layout[] = ["scroll", "carousel", "list", "sections"];

export type Header = "status" | "title" | "none";

export interface Page {
  title?: string;
  /** Overrides the design's layout for this page. */
  layout?: Layout;
  /** A grid page's tiles grow over the cells it leaves free. */
  fill?: boolean;
  tiles: Tile[];
}

export interface Design {
  id: string;
  name: string;
  title?: string;
  board: string;
  theme?: string;
  /** How every tile, sheet and alert is drawn: Standard, Material or Glass (styles.py); absent is Standard. */
  look?: string;
  /** Unset: a grid (a round or narrow glass shows one tile a screen). */
  layout?: Layout;
  /** The line over the grid: the panel's time (unset), the page's title, or nothing (HA-50). */
  header?: Header;
  area_id?: string | null;
  rev: number;
  created?: string;
  updated?: string;
  pages: Page[];
  panels: string[];
  /** The `ha` library it was saved with, and compiles with until it is dropped (null) to take the one in use (HA-10). */
  library?: { version: string; sha256: string } | null;
  /** Tiles somebody else made: the only web addresses their pictures may use. It goes where the tiles go (HA-287). */
  pictures?: string[] | null;
  /** Its broken bindings, as HA last checked them (display-fleet HA-11); not part of what is saved. */
  broken?: number;
}

export interface Board {
  id: string;
  name: string;
  w: number;
  h: number;
  dpi: number;
  shape: "rect" | "round";
  touch: boolean;
  color: string;
  nodes: number;
  price_usd?: number | null;
  info_url?: string;
  vendor?: string;
  diagonal_in?: number;
  kind?: "lcd" | "amoled" | "epaper";
  note?: string | null;
  mm?: [number, number];
  caps?: string[];
  recommended?: boolean;
  /** A product board: the fallback list marks them; boards/list only lists products. */
  product?: boolean;
}

export type Severity = "error" | "warning" | "info";

export interface Finding {
  severity: Severity;
  code: string;
  message: string;
  /** The tile's position in the design's flat order (all pages, in order). */
  index?: number;
  page?: number;
  /** `layout_fallback` / `layout_budget`: the layout asked, what the board shows instead, and why. */
  layout?: Layout | null;
  to?: Layout;
  why?: "touch" | "round" | "narrow";
  /** `layout_budget`: the screens the page was cut into, and the tiles the first holds. */
  pages?: number;
  tiles?: number;
  /** `shortened`: the size asked, and the size it's shown at. */
  size?: Size;
  fitted?: Size;
  /** `more_controls`: the controls a tile gets that it did not have here (document.py CONTROLS). */
  what?: string[];
  /** `by_hand`: the tile changed by hand; empty: what is around the tiles. */
  name?: string;
  /** `binding_*`: the tile's input the check is about (wiring.py KIND_INPUTS' name: setpoint, brightness…). */
  binding?: string;
  /** `binding_missing`: the entity, its attribute or the action Home Assistant lacks. */
  entity?: string;
  attribute?: string;
  service?: string;
}

export interface LaidTile {
  index: number;
  /** The design page it comes from. */
  page?: number;
  page_index: number;
  tid?: string;
  entity?: string;
  col: number;
  row: number;
  span: number;
  rows: number;
  size: Size;
  shown_size: Size;
  /** Shown smaller than asked, at `fitted`: as asked it's taller than the glass. */
  short?: boolean;
  fitted?: Size;
  /** A split page's first tile: it holds the left of every row, as tall as the page. */
  lead?: boolean;
  /** On a filled screen: the columns and rows the tile holds of its own, before it grew over free cells. */
  seat?: [number, number];
}

export interface LaidPage {
  page: number;
  title?: string;
  /** The layout this screen is laid out in; absent when it is the glass's own (a grid, or focus on a round one). */
  layout?: Layout;
  /** A filled screen's rows, sharing the glass's height; absent: the glass's own. */
  rows?: number;
  /** The columns this page of a design that is one document has on this board. */
  columns?: number;
  tiles: LaidTile[];
}

export type Verdict = "fits" | "split" | "focus" | "scrolls";

export interface Compiled {
  ok?: boolean;
  board?: string;
  columns?: number;
  pages: number;
  layout: LaidPage[];
  findings: Finding[];
  verdict?: Verdict;
  /** A touch glass that pages draws its dots under the grid: their strip, mm (`dots`), and whether it does. */
  dots?: number | null;
  dotted?: boolean;
  /** A page of the screen has a title: the grid keeps air around it (HA-212). */
  titled?: boolean;
  /** The sheets its tiles bring, over every page (the editor's own layout only). */
  sheets?: number;
  /** The rows the board shows below a title, and by tile index the sizes taller than that (rows each needs). */
  rows_fit?: number;
  tall?: Record<string, Partial<Record<Size, number>>>;
  /** By tile index, the least rows and columns a drawn tile (`tile: lumilang`) is drawn whole in (HA-171). */
  drawn?: Record<string, { rows: number; span: number }>;
  screen?: Screen | null;
  /** Each binding's type check, by tile (designs/compile; the integration's only). */
  wiring?: Wired[];
}

/** Devices for a picture that Home Assistant need not have (samples.py), and the Energy setup of it. */
export interface EnergySetup { solar: string[]; grid: string[]; battery: string[]; devices: [string, string][] }
/** What the editor reads of `designs/compiler`: the tile library in use (HA-10), and each script's own service and fields (HA-25). */
export interface CompilerInfo { library: { version: string; sha256: string } | null; scripts?: Record<string, Obj> }
export interface Sample { states: Record<string, { state: string; attributes: object }>; energy?: EnergySetup }

/** A compiled page as a panel is sent it: `values` are its bindings as they are now, `theme` its dn/lumilang/theme. */
export interface Screen {
  document: unknown;
  state: Record<string, unknown>;
  values?: Record<string, unknown>;
  theme?: unknown;
  /** The compiled page this is. */
  page: number;
}

/** A `dn/lumilang/theme` message. */
export interface ThemeMessage { seed?: string; mode?: string; colors?: Record<string, string> }
/** A theme in one mode: a seed, a direction (none: a YAML theme that leaves it to the panel) and colour overrides, with
 * the message a panel is sent and every token as it shows them, as the editor derived them (null: not derived yet). */
export interface ThemeVariant {
  seed: string;
  direction: string | null;
  overrides: Record<string, string>;
  message: ThemeMessage | null;
  shown?: Record<string, string>;
}
export type ThemeMode = "dark" | "light" | "night";
/** A custom theme (themes.py): one variant, or a dark and a light one following Home Assistant's mode, derived with
 * lumilang-theme at `pin`. Made in the editor, or registered in YAML (`read_only`, `key` its content). A design wears it
 * as its look `custom:<id>`. */
export interface CustomTheme {
  id: string;
  name: string;
  variants: Partial<Record<ThemeMode, ThemeVariant>>;
  pin: string | null;
  source?: "editor" | "yaml";
  read_only?: boolean;
  /** Derived again for a newer lumilang-theme since it was last saved. */
  rederived?: boolean;
  key?: string;
  rev?: number;
}
export interface ThemeInput {
  name: string;
  variants: Partial<Record<ThemeMode, ThemeVariant & { message: ThemeMessage; shown: Record<string, string> }>>;
  pin: string;
}

export interface SaveResult {
  design: Design;
  updates: { panel_id: string; updated: boolean; why?: string }[];
  /** The name asked for was taken: the design was saved under a numbered one (HA-56). */
  renamed?: boolean;
}

/** A design's saved versions (designs/history, lumilang-ha issue 247): newest first, the last `max` kept, `dropped` older saves gone. */
export interface DesignVersion { rev: number; saved: string; name: string; pages: number; tiles: number; room?: boolean;
  /** What it changed against the version before (design_changes.py); absent for the oldest kept. */
  changes?: { what: "added" | "removed" | "renamed" | "moved" | "changed" | "pages" | "design_name" | "size" | "layout" | "colours" | "other"; n?: number; name?: string }[] }
export interface DesignHistory { versions: DesignVersion[]; kept: number; saves: number; dropped: number; max: number }

/** unknown: not heard for 3 minutes after saying online (the broker kept its "online"), or not heard at all yet. */
export type PanelStatus = "online" | "offline" | "attention" | "unknown";

export interface HomeSettings {
  ask: string[];
  ai_url: string;
  /** The AI reads the names and rooms of the whole home, not only of what a wish can mean (HA-294). */
  ai_everything?: boolean;
  /** Conversation agents that have LumiLang turned on. */
  agents: string[];
  /** Assistants (Settings → Voice assistants) whose agent has LumiLang turned on; null where Home Assistant does not let it be read. */
  assistants?: string[] | null;
  store_url: string;
  cloud_url: string;
  studio: { allowed: boolean; domains: string[]; choices: string[] };
  assistant_links: number;
  records: { sent: number; undeleted: number };
}
export type SettingsChanges = Partial<Pick<HomeSettings, "ask" | "ai_url" | "ai_everything" | "store_url" | "cloud_url">> & { studio?: { allowed: boolean; domains: string[] } };

export interface PanelGlass { w: number; h: number; dpi: number; nodes: number; shape: string }
export interface PanelLookInput { model: string; theme: string; look: string; seed: string | null; optimise: boolean; glass?: PanelGlass }
export interface PanelLook extends Omit<PanelLookInput, "glass"> {
  models: string[];
  shapes: string[];
  looks: string[];
  /** `label` null: a built-in look, named by the integration's translations. */
  themes: { value: string; label: string | null }[];
  glass: PanelGlass;
  /** What is on the panel, its room written out as tiles, and the colours it wears; absent from an earlier release. */
  shows?: Shown;
}
/** A design's content, as a new one starts from it. */
export type Shown = Pick<Design, "pages" | "theme" | "look" | "layout" | "header" | "pictures">;

export interface PanelWake { supported: boolean; sensors: string[]; delay: number }

export interface Panel {
  panel_id: string;
  device_id?: string;
  name: string;
  area_id?: string | null;
  status: PanelStatus;
  since?: string | null;
  /** Its last live message (not a retained one). */
  last_seen?: string | null;
  design_id?: string | null;
  screen?: string | null;
  /** The screen file it shows, where a file put its screen there. */
  file?: string | null;
  /** What it shows can be connected to this home's devices; `waiting`: buttons the studio proposed, not yet allowed (R77). */
  connect?: { waiting: number; idle?: number; /** It follows a design of the studio, which connecting it ends. */ follows?: boolean } | null;
  /** An assistant or the website put this screen up and nobody kept it yet; what `keepScreen` is given (HA-147). */
  unconfirmed?: string | null;
  board: string | null;
  fw?: string | null;
  virtual?: boolean;
  /** HA knows its glass (stored or announced): false for a browser panel never opened (HA-154). */
  sized?: boolean;
  /** Removing it revokes its broker login, which restarts the Mosquitto add-on. */
  broker_restart_on_delete?: boolean;
  /** The colour tokens it defines: its own theme contract's, else lumilang-theme's. */
  theme_tokens?: string[];
  /** Why it needs attention: each open repair of it, by its translation key (websocket.py `_attention`). */
  attention?: { issue_id: string; key: string | null; placeholders?: Record<string, string> }[];
  /** The glass it announced: its size, and the features (`caps`) a document for it may use. */
  display?: { w: number; h: number; dpi?: number; shape?: string; nodes?: number; caps?: string[] } | null;
}

/** What was added to a screen being edited, and what fills it. */
export interface ScreenAdded { values: Record<string, string>; controls: Record<string, string> }
export type ScreenOp = { op: "remove"; path: string } | { op: "text"; path: string; text: string } | { op: "add"; entity_id: string };
/** One part of a screen file, as the editor lists it. */
export interface ScreenPart { path: string; depth: number; type: string; text: string | null; clock: boolean; devices: string[]; removable: boolean }
export interface ScreenDraft {
  text: string;
  added: ScreenAdded;
  parts: ScreenPart[];
  /** Null, with `problem`, for a text a panel would not take. */
  document: unknown | null;
  state: Record<string, unknown>;
  problem: string | null;
  can_add?: boolean;
  /** With an opened or saved file: what a save is checked against, and the versions to put back. */
  base?: string;
  versions?: { id: string; at: string }[];
  /** With an opened or saved file: how many of its buttons nobody allowed yet. */
  idle?: number;
}

/** A screen file a panel can show: kept from an assistant, installed from the store, or written by hand. */
export interface ScreenFile { file: string; origin: "assistant" | "store" | "file"; /** The glass a kept one was drawn for; null or absent: nothing says it. */ board?: string | null; /** Its size in px. */ glass?: { w: number; h: number }; /** It carries a `script`. */ code?: boolean; /** How many of its buttons nobody allowed yet. */ idle?: number }

/** Why a panel the broker shows can't be added by hand (seen.py). */
export type FoundReason = "no_remote" | "version" | "unreadable" | "no_announce" | "install_link";

/** A panel a broker shows that is not added (docs/api.md `panels/list`'s `found`). */
export interface FoundPanel {
  panel_id: string;
  name?: string | null;
  board?: string | null;
  fw?: string | null;
  via: string;
  broker?: string | null;
  /** connecting: heard, its announce not here yet (seen.py ANNOUNCE_GRACE); it can't be added until it is. */
  state: "waiting" | "connecting" | "blocked";
  reason?: FoundReason | null;
  ignored: boolean;
  /** Added already, but it lost its login: its code gives it a new one, and name, room and screen stay. */
  again?: boolean;
  /** That entry is disabled in Home Assistant: paired again, the panel still shows nothing until it is enabled. */
  disabled?: boolean;
  /** It shows a code, which alone adds it (docs/api.md `panels/add`). */
  code?: boolean;
  /** Home Assistant is reached over HTTPS and HTTP, so the person picks one. */
  both?: boolean;
  /** A live message since `listening_since`; else only what the broker kept. */
  heard: boolean;
  last_seen?: string | null;
}

/** `forwarded`: the page is open at an address Home Assistant does not have itself, as with a container network. */
export interface Reach { address: string | null; problem: "off" | "no_address" | "forwarded" | "silent" | null; others: string[] }

export interface Fleet {
  panels: Panel[];
  found: FoundPanel[];
  listening_since?: string | null;
}

export interface About {
  version: string;
  /** The commit and ref scripts/install_into_config.sh installed; null for a copy put there by hand. */
  sha?: string | null;
  ref?: string | null;
}

/** lumilang/account (account.py, HA-42): the linked account, if any. */
/** A sign-in started by the page: where to sign in while it waits, then done or failed with the flow's reason. */
export type SignIn =
  | { state: "waiting"; flow_id: string; url: string | null; code: string }
  | { state: "done" }
  | { state: "failed"; reason: string | null };

export interface Account {
  entry_id: string;
  name: string | null;
  /** Its sign-in address, where the service gives it: two accounts can carry one name. */
  email?: string | null;
  state: "signed_in" | "unreachable" | "signed_out";
  /** Its service's address, where a shared design is confirmed. */
  base?: string;
}

/** lumilang/link/* (link.py, HA-80): what an assistant link would share, and the links open now. */
/** `all`: everything is read and nothing picked (HA-146); it gives no control. */
export interface LinkConsent { all?: boolean; domains: string[]; names: boolean; areas: boolean; safety: string[]; exclude: string[] }
export interface LinkPreview {
  consent: LinkConsent;
  domains: { domain: string; count: number; ticked: boolean }[];
  safety: { group: string; count: number; ticked: boolean }[];
  catalog: unknown;
  pad: { origin: { id: string; rev: number } | null; documents: number; sidecar: boolean; entity_ids: string[]; bytes: number } | null;
  /** What `linkCreate` must quote: the exact answer that was looked at. */
  sha: string;
}
/** A design the LumiLang studio sent, waiting for the person's yes (studio.py, HA-100): its panel and what it asks for. */
export interface WaitingDesign {
  id: string;
  panel_id: string;
  panel: string;
  online: boolean;
  display: { w: number; h: number; dpi?: number; shape?: "rect" | "round"; touch?: boolean; color?: string };
  version: number;
  /** A newer version of the design the panel shows. */
  newer: boolean;
  /** Later versions are asked about too. */
  follow: boolean;
  at: string;
  until: string;
  /** The names of the entities it reads. */
  reads: string[];
  /** The controls it proposes; none runs before the person allows it under Connect. */
  buttons: { verb: string; name: string; control: string }[];
  /** Web addresses it names for pictures; none is loaded. */
  links: string[];
}
/** lumilang/assist/list (assist.py, HA-81): one render an assistant made, without its bulk. */
export interface AssistEntry {
  /** The assistant asks the person to save this version (HA-149); `name`: under which screen name. */
  save_request?: { name: string | null; at: string };
  /** The screen of this home it is an edit of; `id` and `rev` (a design's) tell which design and from which revision. */
  screen?: { name: string; kind?: "design" | "file"; id?: string; rev?: number };
  /** Where `screen` is not known: the screens its assistant had read by then, the last one last. */
  read?: { name: string; kind: "design" | "file"; id: string }[];
  id: string;
  time: string;
  link: string;
  board: string | null;
  errors: number;
  warnings: number;
  /** Touch and layout findings of the cloud's own check; they never gate the picture. */
  touch_errors: number | null;
  findings: { id: string; path: string; severity: string; message: string }[];
  pictures: number;
  /** Pulled after a missed push, not pushed: not yet drawn by the cloud. */
  caught_up: boolean;
  /** The theme the cloud drew it in (the home's look); Try it and Preview wear it. */
  theme?: ThemeMessage | null;
  /** HA's hash of the document (assist_history.digest). */
  version?: string;
  /** Made in HA's own editor (assist/save) from the entry whose document hashes to `base_version`. */
  edited?: boolean;
  base_version?: string | null;
  /** Copied from the store (store/reuse). */
  source?: { item: string; version: string; copy?: string } | null;
}
/** lumilang/claim/* (claim.py, HA-82): what claiming an assistant's work as a screen file pair would do. */
export type ClaimSource = { entry_id: string } | { link_id: string } | { url: string };
export interface ClaimPad {
  pad_id: string;
  pages: number;
  sidecar: boolean;
  /** New against the current design; null when there is no design to compare with. */
  diff: {
    pages: [number, number];
    nodes: [number, number];
    entities_added: string[];
    entities_removed: string[];
    texts_added: string[];
    texts_removed: string[];
  } | null;
  introduced: { entity_id: string; problem: "unknown_entity" | "safety" | null }[];
  /** What the kept screen operates: each entity with the controls its document names (controls.py). */
  controls?: { entity_id: string; name: string; controls: string[] }[];
  /** Controls it names that mean nothing now: refused on the panel, also once they would, until it is kept again. */
  not_allowed?: { entity_id: string; control: string; problem: "unknown_entity" | "not_offered" | "composed" }[];
  /** The rest of what its design's own actions do, as written: a room, a value, a message. */
  calls?: { action: string; aim: string }[];
  /** State keys bound to nothing: saved with sample or empty state. */
  needs_entity: string[];
  findings: { id: string; path: string; severity: string; message: string; page?: string }[];
  errors: number;
  warnings: number;
  skipped: string[];
  problems: string[];
}
export interface ClaimReview {
  claim_id: string;
  source: "entry" | "link" | "token";
  name: string;
  /** The name as the person wrote it, where a design gives `name`. */
  title?: string | null;
  pads: ClaimPad[];
  /** Screen files an earlier claim wrote at the proposed name: what a replace would overwrite. */
  existing: string[];
  /** The first of them is the screen this began from, not only one of the same name. */
  same?: boolean;
  /** False where nothing of this home gives the name: the person chooses one. */
  named?: boolean;
  blocked: boolean;
  keep_seconds: number;
}
export interface ClaimResult {
  files: { file: string; sidecar: string; stem: string }[];
  folder: string;
  /** The stems a replace overwrote, which `claimUndo` puts back. */
  undo: string[];
  /** null: nothing to hand over; false: written here, the cloud could not be told. */
  handed_over: boolean | null;
}
/** One connected assistant (HA-80, HA-105): what it may read, when it ends, and what it has done. */
export interface Assistant {
  id: string;
  /** How it was allowed in: the account sign-in, or a trial link that needs none. */
  kind: "account" | "trial";
  /** What it calls itself: its own claim, never checked. */
  name: string | null;
  /** An assistant that wants this waiting connection and still belongs to another Home Assistant of the account. */
  elsewhere?: { name: string | null; host?: string | null; /** The person ended it a moment ago. */ revoked?: boolean } | null;
  /** The host its sign-in came from, checked by the service; `name` is only its own claim. */
  host?: string | null;
  /** The seconds the person chose; they run from the moment an assistant takes the connection. */
  lifetime_s?: number | null;
  /** When it stops working: a trial link's end, or for an account connection the end of its wait and then the end the
   * person chose; null for one made before there was a choice, which lasts until the person revokes it. */
  expires_at: number | null;
  /** Its time is up: it reads nothing, and the person can extend it. */
  ended?: boolean;
  first_seen: number | null;
  last_used: number | null;
  /** Entities it was given when it was connected; null for one made before this was recorded. */
  shares: number | null;
  /** Made before the fixed address: it keeps working at the address that was pasted, until it ends. */
  carried: boolean;
  others: number;
  ops: number;
  missed: number;
  pad_gone: boolean;
  /** It reads everything and nothing is picked: the only connection `screens.read` answers (HA-146). false: connect again. */
  all?: boolean;
  /** The screen its last `screens.read` named, and the number of its calls (`ops`) at that moment: which design it is
   * editing, and that the call was this one's (HA-176). */
  editing?: { name: string; kind: "design" | "file"; id: string; rev?: number } | null;
  editing_op?: number | null;
  /** Its last try, where the checker refused it and nothing was drawn (seconds; `message` in English, as its checker says it; `part`: the words on the part). */
  refused?: { screen: { kind: "design" | "file"; id: string }; at: number; errors: number; problems: { message: string; code?: string; part?: string }[] } | null;
}

/** A connection that reads nothing: one being ended until the cloud confirms it, or one the cloud lists and Home
 * Assistant did not make. */
export interface DeadLink { id: string; kind: "account" | "trial"; name: string | null; host?: string | null;
  /** It waits for its assistant in another Home Assistant of the account. */
  waits?: boolean }

export interface LinkStatus {
  /** The MCP server address a person pastes into their assistant; the same for everyone unless one is configured. */
  address: string;
  /** The account whose sign-in the service has confirmed; null otherwise. Connecting goes by the same state. */
  signed_in: Account | null;
  /** The linked account's state, null with none linked: why `signed_in` is null. */
  account_state?: Account["state"] | null;
  /** A typed cloud address is plain http outside the home network: nothing is dialled (lumilang-ha issue 247). */
  insecure?: boolean;
  /** A typed cloud address is no web address at all. */
  unusable?: boolean;
  /** The account is signed in to another service than a typed cloud address names: its sign-in is not sent there. */
  account_elsewhere?: boolean;
  state: "closed" | "connecting" | "online" | "backoff";
  assistants: Assistant[];
  ending?: DeadLink[];
  unknown?: DeadLink[];
  /** How many unknown ones there are: `unknown` holds the first of them. */
  unknown_count?: number;
  /** How many may be connected at once. */
  max?: number;
  /** INTERIM (SRV-24): who Home Assistant signs in to the cloud as; dates only, never the id or the secret. */
  identity?: { kind: "account" | "installation"; made_at: number | null; used: boolean; renewed: { at: number; why: "reset" | "restored" } | null };
}

/** What a reset of the assistant identity did (lumilang/link/reset_identity). */
export interface IdentityReset { revoked: number; unreached: number; hub: "retired" | "unsupported" | "unreachable" | "account" | "unused" }

/** lumilang/diagnostics (checks.py). */
export interface Diagnostics {
  integration: About | null;
  brokers: { kind: "ha" | "fleet"; state: "connected" | "down" | "missing"; broker?: string }[];
  panels: (Pick<Panel, "panel_id" | "name" | "status" | "since" | "last_seen" | "board" | "fw" | "virtual"> & {
    screen: boolean; render?: string | null; refused?: string | null; dn: "ok" | "unreadable" | null;
  })[];
  /** The setup records this Home Assistant sent; absent: the integration predates them. */
  setup_data?: SetupData | null;
  found: FoundPanel[];
  listening_since?: string | null;
  issues: string[];
  entries_not_loaded: { title: string; state: string; reason?: string | null }[];
}

/** lumilang/setup_data (fingerprint.py): the setup records an earlier release sent when a board was identified. */
export interface SetupData {
  /** Records it sent and keeps the key for. */
  sent: number;
  /** Records deleted here that the service has not confirmed yet (retried hourly). */
  undeleted: number;
  /** After a delete: what was deleted now, and what is left to retry. */
  deleted?: number;
  failed?: number;
}

export interface PreviewBundle {
  url: string;
  fw: string;
  /** `color`: the board's colour format (display.py), the one its renderer draws in. */
  display: { w: number; h: number; dpi: number; shape: string; color?: string };
  /** The bundle carries render-2x.wasm; false or absent, it is never asked for. */
  x2?: boolean;
}

export type PreviewEvent = { would_run?: string[]; tapped?: boolean; ended?: string; error?: string };

/** The glass the editor shows an HA look on; the preview on a panel wears it too. */
export type Glass = "light" | "dark";

export interface LivePreview {
  update(design: Design, page: number, glass?: Glass): Promise<void>;
  stop(): void;
}

export interface TrySession {
  emit: (leaf: string, payload: string) => Promise<void>;
  /** An entry's Try it (assist/try): yes to what a tap asked (`ask`), which then runs once. */
  confirm?: (token: string) => Promise<void>;
  /** The editor's Try it (designs/try_act): no to what a tap asked, and whether taps act on the person's devices. */
  decline?: (token: string) => Promise<void>;
  act?: (on: boolean) => Promise<void>;
  stop: () => void;
}

/** What an entry's Try it tells the page beside the glass (assist.py DocumentTry, R73/R74). */
export const TRY_NOTES = ["status", "ran", "dead", "ask", "say"] as const;
export type TryNote = (typeof TRY_NOTES)[number];
/** What a tap that reaches a way into the home asks in Try it. */
export interface TryQuestion { token: string; verb: string; device: string; action: string; also?: string[]; opens?: "open" | "unlock" | "disarm" | null;
  /** The action reaches more than one device, or Home Assistant itself (asking.py `wide`); `device` is empty then. */
  wide?: { all: boolean; where: string[] } }
/** The keys shown live, those linked to no device, and each control: acts, asks first, or why it does nothing. */
export interface TryStatus {
  live: string[];
  unbound: { key: string; sample: boolean }[];
  controls: { verb: string; device?: string; asks?: boolean; why?: string }[];
}

/** The screen file a store install wrote and pinned (HA-76): which item and version, and the hash of the bytes. */
export interface StorePin { item: string; version: string; sha256: string; label?: string; seq?: number; file: string;
  /** Installed from a share link (an unlisted design): its token. */
  share?: string;
  /** The person's mapping it was installed with (port key -> entity id), and the panels showing it now. */
  mapping?: PortMapping; panel_ids?: string[] }
export interface StoreEntry { id: string; version: string; title: string; summary: string; boards: string[]; tags: string[]; licensed: boolean; label?: string; seq?: number; installed?: StorePin | null }
/** What an install wrote and where; `shown` false says why in `problem` (the files stay, with a Repair). */
export interface StoreInstall { file: string | null; sidecar?: string; folder?: string; panel_id: string | null; pin: Omit<StorePin, "file"> | null;
  /** A shared tile design became this design of the home, under this name (HA-76). */
  design_id?: string; name?: string; replaced: boolean; shown: boolean;
  /** A copy's version under Design with AI (store/make, a design that is no tile design). */
  entry_id?: string;
  /** The panel is online: false means it was sent, and the panel shows it once it is back. */
  online?: boolean; problem: string | null; findings?: AdoptFinding[]; unmapped?: string[] }
export interface StoreList { state: "off" | "ok" | "offline"; reason?: string; items: StoreEntry[] }

/* The store page (store/*): browse, rate, adopt by mapping ports to this home's entities, publish (PLAN §4.1). */
export type StoreSort = "rating" | "installs" | "new";
export interface StoreQuery { q?: string; tag?: string; board?: string; sort?: StoreSort; cursor?: string; bindable_only?: boolean }
export interface StoreRating { avg: number | null; count: number; score: number }
export interface StorePortBrief { name: string; domain: string; required: boolean; device_class?: string | null; direction?: "in" | "out" }
export interface StoreItem extends StoreEntry {
  author: string | null;
  official: boolean;
  installs: number;
  updated_at: string | null;
  rating: StoreRating | null;
  ports: StorePortBrief[];
  forked_from: { item_id: string; version_id: string; seq: number; title: string } | null;
  /** Every required port's domain has an entity in this home. */
  bindable: boolean;
  missing_domains: string[];
  /** A newer version than the installed one. */
  update: { version: string; label?: string; seq?: number } | null;
  /** Opened from a share link (an unlisted design): the link's token. */
  share?: string;
  /** Whose design it was made from. */
  based_on?: BasedOn | null;
  /** Panels that show it now, as the store counts them. */
  on_panels?: number;
  /** Put on a panel or copied in this home. */
  used_here?: boolean;
  /** Where a photo of it on a wall is added, and how many there are (one item's own answer). */
  made_url?: string | null;
  made_count?: number;
}
/** `gone`: that design is no longer shared; `author` null: they chose no public name. */
export interface BasedOn { title: string | null; author: string | null; url: string | null; gone: boolean }
/** Our pick (`current`: this week's) and the starters; `absent`: a store from before them. */
export interface StorePicks { pick: StoreItem | null; current: boolean; starters: StoreItem[]; absent: boolean }
/** "Count my panels": `available` with a linked account and a store that counts; `said`: the person was told once. */
export interface Counting { on: boolean; said: boolean; available: boolean }
export interface StorePage extends Omit<StoreList, "items"> { items: StoreItem[]; next: string | null }
export interface StoreVersion { id: string; seq: number; label?: string; changelog?: string | null; created_at?: string; yanked?: boolean; license?: string | null }
export interface RatingRow { id?: string; author: string | null; stars: number; comment: string | null; created_at: string; updated_at: string; version_seq?: number | null }
export interface MyRating { stars: number; comment: string | null; updated_at?: string; created_at?: string }
export interface StoreItemDetail {
  item: StoreItem & { description: string; versions: StoreVersion[]; works_with?: (WorksWithEntry & { here?: boolean })[] };
  ratings: { summary: { avg: number | null; count: number; hist: number[] }; ratings: RatingRow[]; next: string | null } | null;
  mine: MyRating | null;
  /** An account is linked (rating and publishing need one). */
  account: boolean;
}
export type WhyMatch = "domain" | "device_class" | "unit" | "area" | "name";
export interface PortCandidate { entity_id: string; name: string; area: string | null; state: string; unit: string | null; score: number; why: WhyMatch[]; /** Another kind of thing than the value (a measured one for a target): never offered. */ unlike?: boolean; /** A door, or what may be one: offered by itself, never taken with others. */ by_hand?: boolean }
export interface StorePort {
  key: string;
  direction: "in" | "out";
  domain: string;
  device_class?: string | null;
  unit?: string | null;
  attribute?: string | null;
  as?: string | null;
  name_hint?: string | null;
  required: boolean;
  /** A lock, alarm, cover or garage/gate/door port: never picked by itself. */
  safety: boolean;
  /** Only the design's own controls write it (a view switch): without an entity it keeps the design's value. */
  panel_only?: boolean;
  sample?: unknown;
  candidates: PortCandidate[];
  /** The one strong candidate, picked for the person (never for a safety port). */
  auto?: string | null;
}
export interface StorePorts { source: "bindings" | "state_keys" | "design"; ports: StorePort[];
  /** A tile design's: what its buttons do beyond their own entity, and how much was taken out of it as unsafe. */
  actions?: DesignAction[]; left_out?: number;
  /** The values its author shared it with: made up. */
  sample?: Record<string, unknown> }
export interface DesignAction { tile: string; on: "tap" | "hold" | "actions" | "data"; call: string; slots: string[]; /** what it reaches that nobody chose: `all`, an id of the author's home */ reaches: string[]; data: string }
/** Port key -> entity id. */
export type PortMapping = Record<string, string>;
export interface AdoptFinding { port?: string; code: string; level: "error" | "warning"; detail?: { have?: string; want?: string } }
export interface StoreCheck { ok: boolean; findings: AdoptFinding[] }
export interface StoreUpdate { file: string; panel_ids: string[]; pin: StorePin; title?: string; mapping?: PortMapping; latest: { id: string; seq: number; label?: string; changelog?: string | null }; new_ports: string[] }
/** A screen made anywhere, connected to this home's devices (R77, HA-145): a need's value is an entity id, entity.attribute,
 * or one with the scale, step or unit that fits the device's number to the screen's. */
export type ConnectValue = string | { entity_id: string; attribute?: string; scale?: number[]; step?: number; unit?: string };
/** A button's control: `<entity>.<control>` (controls.py names), or one with the scale that runs the screen's range onto it. */
export type ConnectControl = string | { control: string; scale?: number[]; step?: number; unit?: string };
export interface ConnectMapping { values: Record<string, ConnectValue>; controls: Record<string, ConnectControl> }
export interface ConnectNeed extends Omit<StorePort, "auto" | "direction"> { direction: "in"; range?: number[] | null; picked: boolean; /** The design has a source of its own for it (a template, a forecast): kept until a device is picked. */ own_source?: boolean; near?: string; control?: string; degrees?: boolean;
  /** The author's words for a person; why Home Assistant left it open. */ description?: string; group?: string; open?: "several" | "no_match" | "your_choice"; /** Nothing of the right kind is in this home. */ lacks?: "target" | "match" }
export interface ButtonCandidate { entity_id: string; name: string; state: string; safety: boolean; controls: string[]; score?: number }
export interface ConnectButton { key: string; direction: "out"; domain: string; control?: string | null; name_hint?: string | null; range?: number[] | null; candidates: ButtonCandidate[]; type?: string; text?: string; near?: string; /** The control its own name or its words name: offered, never filled in. */ suggested?: string; /** It can do harm: taken only by itself. */ careful?: boolean }
export interface ConnectCheck { /** The devices that could fill several of the values; `ask_device`: they fit alike, so the person says which. */ devices?: { id: string; name: string; n: number }[]; ask_device?: boolean; /** The values this answer filled. */ guessed?: string[]; /** Buttons of the design past the most that are listed. */ more_buttons?: number; needs: ConnectNeed[]; buttons: ConnectButton[]; mapping: ConnectMapping; values: Record<string, unknown>;
  /** Made-up values for what nothing fills: the preview alone shows them (HA-166). */
  samples?: Record<string, unknown>;
  findings: { code: string; level: "error" | "warning"; detail?: string; /** The devices an earlier link had and has now. */ was?: string; now?: string }[]; document: unknown; source: "needs" | "document"; state: Record<string, unknown>; text: string; kept?: boolean }
/** Where the screen comes from: pasted text, a screen file, or what a panel shows now. */
export interface ConnectSource { document?: string; file?: string; panel_id?: string }
export interface ConnectResult { file: string; shown: boolean; online: boolean; problem: string | null; buttons: string[]; unmapped: string[] }
export interface StoreRemap { file: string; findings: AdoptFinding[]; unmapped: string[] }
export interface StoreRemoved { removed: string[]; panels: string[]; kept: string[] }
/** One of the account's own store items (My shares). */
export interface StoreShare { id: string; title: string; visibility: PublishTarget; versions: number; updated_at: string | null; share_url: string | null;
  submission: { id: string; target: "unlisted" | "public"; approve_url: string; expires_at: string | null } | null;
  on_panels?: number; made_count?: number; made_url?: string | null; based_on?: BasedOn | null }
/** A port as publishing proposes it: `from` is the key the document reads now (an entity id), `key` its shared name. */
export interface PublishPort { from: string; key: string; domain: string; device_class?: string | null; unit?: string | null; attribute?: string | null; as?: string | null; name_hint: string; required: boolean }
export interface PublishPreview { ports: PublishPort[]; document: unknown; bindings: { format: 1; ports: unknown[] } | null; state: Record<string, unknown>; leaks: PublishLeak[]; texts: PublishText[];
  title: string; design: unknown | null;
  /** What does not go along: "buttons", "pages", "theme", "service", "place", "all". */
  left_out: string[]; shows: { domain: string; device_class?: string | null }[]; pages: number; boards: string[];
  /** Whose design this one was made from; null: nobody's. */
  based_on?: { title: string | null; author: string | null; license?: string | null } | null }
/** What is shared: an assistant's version, a tile design, a screen file, or whatever a panel shows (HA-281). */
export interface ShareSource { kind: "assist" | "design" | "file" | "panel"; id: string }
/** An integration a design works with (HA-282): all that leaves the home of it. */
export interface WorksWithEntry { domain: string; name: string; custom: boolean; repository?: string }
/** A text or sample value that would leave, which the person may replace; `why` when it may not leave as it is. */
export interface PublishText { path: string; value: string; why?: string; field?: string; node?: string; id?: string }
/** Something that must not leave: where (`path`), and in words which node and property holds which text. */
export interface PublishLeak { path: string; why: string; value?: string; field?: string; node?: string; id?: string }
/** A text the person writes about the design that must not leave: which field, and why. */
export interface WordsLeak { field: "title" | "summary" | "description" | "tags" | "changelog" | "photos"; why: string }
export interface ShareWords { title?: string; summary?: string; description?: string; tags?: string[]; changelog?: string; photos?: string[] }
/** What was said of a design when it was shared before, and the photos it has; `share_url` while its link is open. */
export interface SharedBefore { title: string; summary: string; description: string; tags: string[]; license: string | null; works_with: WorksWithEntry[]; photos: { id: string; alt: string }[]; share_url: string | null }
export type PublishTarget = "private" | "unlisted" | "public";
export type Sharing = "open" | "closed" | "unknown";

export interface PublishInput { source: ShareSource; title: string; summary: string; description: string; works_with?: WorksWithEntry[]; photos: { id: string; alt?: string }[]; tags: string[]; license: string; changelog?: string; ports: PublishPort[]; replacements?: Record<string, string>; target: PublishTarget;
  /** The number of the page on lumilang.ai that waits for this design. */
  handoff?: string;
  /** The photos the design has already and keeps; the others are taken away. Absent: all stay. */
  kept?: { id: string; alt: string }[] }
/** A gate line that keeps a link or listing back, in the store's own words. */
export interface GateLine { id: string; status: string; what: string; fix: string }
export interface PublishResult { item_id: string; version_id: string; seq: number; created: boolean; submission?: { id: string; approve_url: string; status: string } | null;
  /** The draft is saved but the store's checks refused the link or listing: which ones. */
  gate?: { target: PublishTarget; failed: GateLine[] };
  /** Why each photo that could not be added was not. */
  photos_failed?: string[] }
export interface DocCheck { errors: { path: string; message: string }[]; findings: { id: string; path: string; severity: string; message: string }[] }

/** Everything the editor asks of the integration. `ws.ts` is the real one; `mock.ts` serves tests and dev mode. */
export interface Api {
  readonly kind: "ws" | "mock";
  listDesigns(): Promise<Design[]>;
  subscribeDesigns(cb: (designs: Design[]) => void): Promise<() => void>;
  getDesign(id: string): Promise<Design>;
  /** The designs of the store the person set (HA-30): `off` without an address (the pinned cards stay), `offline` when it did not answer. */
  store?(): Promise<StoreList>;
  /** One store design, checked by the integration, for a card's preview. */
  storeDocument?(version: string): Promise<{ document: unknown; state?: Record<string, unknown> }>;
  /** Show a store design on a panel as a screen file; its values stay empty until entities are mapped (HA-76); rejects with the reason as `code`. */
  storeInstall?(input: { item: string; version: string; panelId: string; name: string; mapping?: PortMapping; pictures?: boolean }): Promise<StoreInstall>;
  /** Make it yours: the design put on a panel (or only made, without `panelId`) and ready to change (HA-284). */
  storeMake?(input: { item: string; version: string; panelId?: string; name: string; mapping?: PortMapping; pictures?: boolean }): Promise<StoreInstall>;
  /** Our pick and the starters (HA-286). */
  storePicks?(lang: "en" | "de"): Promise<StorePicks>;
  /** Read or change the "count my panels" switch (HA-285). */
  storeCounting?(change?: { on?: boolean; said?: boolean }): Promise<Counting>;
  /** Read this store, LumiLang's (https://lumilang.ai) without an address; rejects `store_address_invalid`. */
  storeUse?(url?: string): Promise<void>;
  /** The store page's list (store/list): searched, sorted, a page at a time; absent: an integration before it. */
  storeList?(query: StoreQuery): Promise<StorePage>;
  /** `share` is the token of the share link an unlisted design was opened or installed with. */
  storeItem?(item: string, share?: string): Promise<StoreItemDetail>;
  /** Rejects `no_account`, `store-rating-needs-use`, `store-rating-own-item`, `store-rating-comment-refused`, `store-limit`. */
  storeRate?(input: { item: string; stars: number; comment?: string }): Promise<MyRating>;
  storeUnrate?(item: string): Promise<void>;
  /** A version's ports with this home's candidates for each, ranked in HA. */
  storePorts?(version: string, panelId?: string): Promise<StorePorts>;
  storeCheck?(input: { version: string; mapping: PortMapping; panel_id?: string }): Promise<StoreCheck>;
  /** Pinned store screens with a newer version (never applied by itself). */
  storeUpdates?(): Promise<StoreUpdate[]>;
  /** Every store design installed here, listed or not (store/installed). */
  storeInstalled?(): Promise<StorePin[]>;
  /** Map an installed design's ports again (same version); rejects `mapping_invalid`, `not_store`. */
  storeRemap?(input: { file: string; mapping: PortMapping }): Promise<StoreRemap>;
  /** The Connect sheet's rows for a screen; `propose` false once the person changed it (nothing left out comes back). */
  /** The links of the pictures of the cameras picked for a design, for its preview: at once and at each rotation. */
  connectPictures?(input: { document: string; cameras: Record<string, string>; size: [number, number] }, cb: (values: Record<string, unknown>) => void): Promise<() => void>;
  connectCheck?(input: ConnectSource & { mapping?: ConnectMapping; propose?: boolean; device?: string; /** Values disconnected by hand. */ leave?: string[] }): Promise<ConnectCheck>;
  /** Only what the connected devices say now. */
  connectLive?(input: ConnectSource & { mapping: ConnectMapping }): Promise<{ values: Record<string, unknown> }>;
  /** Save the screen with these devices, allow exactly `allow` (the mapping's buttons) and show it on `panel_id`. */
  connectScreen?(input: ConnectSource & { panel_id: string; name?: string; mapping: ConnectMapping; allow: string[]; pictures?: boolean }): Promise<ConnectResult>;
  /** Open a screen file to edit it (no `text`), or make one change to the draft of it; nothing is written (HA-150). */
  editScreen?(input: { file: string; text?: string; added?: ScreenAdded; op?: ScreenOp }): Promise<ScreenDraft>;
  /** Write the draft; rejects with `changed` when the file is no longer the one opened (`base`). */
  saveScreen?(input: { file: string; text: string; base: string; added: ScreenAdded }): Promise<ScreenDraft>;
  /** Put an earlier version of the screen file back. */
  restoreScreen?(file: string, version: string): Promise<ScreenDraft>;
  /** Delete an installed design's files; its panels go back to their room screen. */
  storeRemove?(file: string): Promise<StoreRemoved>;
  /** My shares: rejects `no_account`. */
  storeShares?(): Promise<{ items: StoreShare[]; more: boolean }>;
  storeUnlist?(itemId: string): Promise<void>;
  /** A share link as an item for the adopt sheet; rejects `bad_link`, `other_store`, `not_found`. */
  storeOpenShare?(url: string): Promise<StoreItem>;
  /** An entry's document saved as a new entry (versions are immutable); the new id. */
  assistSave?(input: { entry_id: string; document: unknown; state?: Record<string, unknown> }): Promise<string>;
  assistCheck?(input: { document: unknown; state?: Record<string, unknown> }): Promise<DocCheck>;
  /** What sharing this would send: its values named (or as edited in `ports`), the rewritten files, and leaks. */
  sharePreview?(source: ShareSource, ports?: PublishPort[], replacements?: Record<string, string>): Promise<PublishPreview>;
  /** Rejects `no_account`, `leak` (message: the path), `store_older`, `store-limit`; a refused link answers `gate`. */
  sharedBefore?(source: ShareSource): Promise<SharedBefore | null>;
  shareWords?(words: ShareWords): Promise<WordsLeak[]>;
  /** Whether the service takes shared designs now; "unknown" when it did not answer, null when it was not asked: no
   * account is linked and nobody `pressed` Share. */
  sharing?(pressed: boolean): Promise<Sharing | null>;
  /** Rejects `sharing_closed` and `sharing_unknown` too: nothing is sent then. */
  sharePublish?(input: PublishInput): Promise<PublishResult>;
  /** Whether it was confirmed on the store's page: "pending", "approved" with its link, or how it ended. */
  shareResult?(submission: string): Promise<{ status: string; share_url: string | null }>;
  /** The integrations a design works with, or these domains' own entries. */
  shareWorksWith?(ask: { source: ShareSource } | { domains: string[] } | Record<string, never>): Promise<WorksWithEntry[]>;
  /** Keep a photo in Home Assistant until the design is shared; its id. */
  sharePhoto?(file: Blob): Promise<string>;
  dropSharePhoto?(id: string): Promise<void>;
  /** An entry with its document and state (assist/get), for the editor. */
  assistEntry?(entryId: string): Promise<AssistEntry & { document: unknown; state: Record<string, unknown> | null }>;
  /** The Displays page opened: its first display, made once on a store that never had one (HA-55); null otherwise. */
  /** `theme`: HA's look in the mode the page is in (styleFor), which the first display starts in. */
  seed?(theme?: string): Promise<Design | null>;
  createDesign(input: { name: string; board: string; area_id?: string | null; title?: string }): Promise<Design>;
  updateDesign(id: string, baseRev: number, design: Design): Promise<SaveResult>;
  deleteDesign(id: string): Promise<void>;
  duplicateDesign(id: string): Promise<Design>;
  /** Every save is a version (lumilang-ha issue 247); optional: an older integration keeps none. */
  history?(id: string): Promise<DesignHistory>;
  /** A saved version back, as a new save (so it is undone the same way). */
  restoreVersion?(id: string, rev: number, baseRev: number): Promise<SaveResult>;
  /** Another design's tiles and arrangement saved over this one's; its name, board, room and look stay. */
  copyLayout?(id: string, fromId: string, baseRev: number): Promise<SaveResult>;
  /** The design as a screen file's YAML (designs/export). */
  exportDesign?(id: string): Promise<string>;
  /** A new design from a screen file's YAML (designs/import); rejects with the reason. */
  importDesign?(name: string, yaml: string, pictures?: boolean, controls?: boolean): Promise<Design>;
  listBoards(): Promise<Board[]>;
  /** Custom themes: the list at once and after every change. */
  subscribeThemes(cb: (themes: CustomTheme[]) => void): Promise<() => void>;
  createTheme(input: ThemeInput): Promise<CustomTheme>;
  /** `rederived`: derived again for a newer lumilang-theme, which the list then says. */
  updateTheme(id: string, changes: Partial<ThemeInput>, rederived?: boolean): Promise<CustomTheme>;
  /** A YAML theme as this editor derived it (`key` its content as listed). */
  deriveTheme(id: string, key: string, pin: string, variants: Partial<Record<ThemeMode, { message: ThemeMessage; shown: Record<string, string> }>>): Promise<CustomTheme>;
  /** A look's colours as this editor derived them (styles.py `styled_key`'s `key`); optional: an older integration. */
  setStyled?(key: string, pin: string, message: ThemeMessage, shown: Record<string, string>): Promise<void>;
  /** The looks' colours a panel asked for that none has derived yet, by key. */
  styledWanted?(): Promise<string[]>;
  duplicateTheme(id: string): Promise<CustomTheme>;
  /** Refused with code `in_use` while a design wears it. */
  deleteTheme(id: string): Promise<void>;
  /**
   * `page` is the compiled page whose screen comes back. `preview`: the screen for the editor's renderer (the look's
   * colours in the document, the bound values in `values`), with an HA look worn on `glass` when given. `sample`: devices
   * drawn as if Home Assistant had them.
   */
  /** The links of the camera pictures a page of the design draws, now and at each rotation, for the editor's canvas (HA-170); ends with the unsubscribe. */
  subscribePictures?(input: { design: Design; board: string; page: number }, cb: (values: Record<string, unknown>, reasons: Record<string, string | null>) => void): Promise<() => void>;
  compile(design: Design, board?: string, opts?: { page?: number; preview?: boolean; glass?: "light" | "dark"; caps?: string[]; sample?: Sample }): Promise<Compiled>;
  /** Each panel shows the design (compiled for its own glass) and follows its saves. */
  /** `wait`: until each panel reports; rejects with the panel's reason where it refused, NoReport where it said nothing. */
  assign(designId: string, panelIds: string[], wait?: boolean): Promise<Panel[]>;
  /** The screen files a panel can show; absent: the integration predates it. */
  listScreens?(): Promise<ScreenFile[]>;
  /** Each panel shows the screen file and follows its saves; rejects with the reason where a panel can't. */
  assignScreen?(file: string, panelIds: string[], wait?: boolean): Promise<Panel[]>;
  /** Each panel goes back to its room screen; rejects with the reason where one can't (`wait` as for assign). */
  unassign(panelIds: string[], wait?: boolean): Promise<Panel[]>;
  /** The person keeps the unconfirmed screen they were shown as their own (HA-147). */
  keepScreen?(panelId: string, screen: string): Promise<void>;
  listPanels(): Promise<Panel[]>;
  subscribePanels(cb: (panels: Panel[]) => void): Promise<() => void>;
  /** The added panels and the ones a broker shows that are not. */
  subscribeFleet(cb: (fleet: Fleet) => void): Promise<() => void>;
  /** What a person types on a panel that finds nothing, and what keeps it from finding this Home Assistant. */
  panelReach?(): Promise<Reach>;
  /** Adds a waiting panel; its config entry id. */
  addPanel(input: { panel_id: string; name?: string | null; area_id?: string | null; code?: string; connection?: "https" | "http" }): Promise<string>;
  about(): Promise<About>;
  /** The linked account, null when none (linking is optional); absent: the integration predates it. */
  account?(): Promise<Account | null>;
  /** Unlinks it, which revokes its grant. */
  unlinkAccount?(): Promise<void>;
  /** One press signs in (HA-42): without `flowId` it starts the device grant and answers where to sign in; with it, it
   * moves that sign-in on. Absent: the integration predates it. */
  accountSignIn?(flowId?: string, cancel?: boolean): Promise<SignIn>;
  /** Connect an assistant (HA-80); absent: the integration predates it. */
  linkStatus?(): Promise<LinkStatus>;
  /** `linkStatus`'s answer now and after every change of it (an assistant's call, a connection made, taken or ended),
   * by push (HA-176); absent: the integration predates it and the card reads `linkStatus` once. */
  subscribeLink?(cb: (status: LinkStatus) => void): Promise<() => void>;
  linkPreview?(designId: string | null, consent?: Partial<LinkConsent>): Promise<LinkPreview>;
  /** Connect one assistant. A trial link's `url` carries its secret and this answer is the only time it is shown; an
   * account assistant's `url` is the shared MCP server address, and `expires_at` the end of its wait for the assistant.
   * `mode`: HA's light or dark as the person sees it, the look the assistant draws in. */
  linkCreate?(designId: string | null, consent: LinkConsent, accepted: string, how?: { mode?: "light" | "dark"; kind?: "account" | "trial"; lifetime_s?: number; /** In place of one that still waits, here or in another home of the account. */ replace?: boolean }): Promise<{ link_id: string; kind: "account" | "trial"; url: string; expires_at: number | null }>;
  linkRevoke?(linkId: string): Promise<void>;
  /** Gives an account connection a new end, counted from now, also after it ended: the same assistant goes on. */
  linkExtend?(linkId: string, lifetimeS: number): Promise<void>;
  /** Lets a connection made with a picked list read everything (`accepted`: that preview's hash); it stays the same connection. */
  linkWiden?(linkId: string, accepted: string): Promise<void>;
  /** Takes the assistant that wants a waiting connection from its other Home Assistant. */
  linkMove?(linkId: string): Promise<void>;
  /** Revoke every open link, tell the hub, and make a new installation identity (lumilang-ha issue 247). */
  linkResetIdentity?(): Promise<IdentityReset>;
  /** Pulls the pad versions a missed push left out; how many were new. */
  linkCatchUp?(linkId: string): Promise<number>;
  /** Claim an assistant's work as a screen file pair (HA-82): review first, nothing is written by it. */
  claimReview?(source: ClaimSource): Promise<ClaimReview>;
  claimApply?(input: { claim_id: string; mode: "replace" | "new"; name?: string }): Promise<ClaimResult>;
  /** The person answers an assistant's save request with no. */
  assistSaveDismiss?(entryId: string): Promise<void>;
  claimUndo?(stem: string): Promise<void>;
  assistList?(): Promise<AssistEntry[]>;
  /** The entries as `assistList` gives them, now and after every change (a render landed, one was deleted); the unsubscribe. */
  subscribeAssist?(cb: (entries: AssistEntry[], dropped: number) => void): Promise<() => void>;
  /** The studio's designs that wait for a yes, now and after every change; the unsubscribe. */
  subscribeWaiting?(cb: (waiting: WaitingDesign[]) => void): Promise<() => void>;
  /** The person's answer to one of them; after a yes the panel's render report, null when none came. */
  studioAnswer?(entryId: string, show: boolean): Promise<{ t: string; why?: string } | null>;
  /** An entry with its picture(s), document and state. */
  assistGet?(entryId: string): Promise<{ renderings: { board: string; png: string }[] }>;
  /** The person says which screen of this home a version is of that did not say so itself. */
  assistAssign?(entryId: string, kind: "design" | "file", screenId: string): Promise<void>;
  assistDelete?(entryId: string): Promise<void>;
  /** Preview on a panel, not retained; an entry with errors needs `confirm_errors`. Refused `in_use` unless `force`. */
  assistPreview?(input: { entry_id: string; panel_id: string; force?: boolean; mine?: boolean; confirm_errors?: boolean }, onEvent: (e: PreviewEvent) => void): Promise<{ stop: () => void }>;
  /** Try it on an entry: the same messages as `tryIt`. */
  tryEntry?(input: { entry_id: string; board: string; acts?: boolean }, onMessage: (leaf: string, payload: string) => void): Promise<TrySession>;
  diagnostics(): Promise<Diagnostics>;
  /** "Delete what this Home Assistant sent": every setup record, at once. Absent: the integration predates it. */
  deleteSetupData?(): Promise<SetupData>;
  /** Forgets panels not heard lately; the ones forgotten. */
  forgetPanels(panelIds: string[]): Promise<string[]>;
  /** Removes an added panel with its device and entities (what the device page's Delete does); refused while a
   * physical panel is online. */
  removePanel(panelId: string): Promise<void>;
  /** What every panel shares (Displays → Settings, HA-157). */
  settings?(): Promise<HomeSettings>;
  setSettings?(changes: SettingsChanges): Promise<HomeSettings>;
  resetIdentity?(): Promise<{ ended: number }>;
  deleteRecords?(): Promise<{ deleted: number; failed: number }>;
  /** The model and look a panel's screens are compiled for (its page, HA-158). */
  panelLook?(panelId: string): Promise<PanelLook>;
  setPanelLook?(panelId: string, look: PanelLookInput): Promise<void>;
  /** The presence sensors that keep a panel's screen lit (its page, HA-131); `supported` false: the panel cannot. */
  panelWake?(panelId: string): Promise<PanelWake>;
  setPanelWake?(panelId: string, sensors: string[], delay: number): Promise<void>;
  previewBundle(board: string): Promise<PreviewBundle>;
  /** Absent: no library to compare, no scripts to offer. */
  compiler?(): Promise<CompilerInfo>;
  /** What tiles take and entities offer, to offer a tile only what fits it (HA-5); absent: nothing is narrowed. */
  wiring?(): Promise<Wiring>;
  /**
   * The editor's live preview on a real panel (preview.py): `onEvent` gets `{would_run}`, `{tapped}` and `{ended}`.
   * Refused with code `in_use` (message `tap:<s>` or `alert`) unless `force`; `mine`: the user's own device, so a recent
   * tap is no reason. `handoff_from`: the panel whose preview moves to this one (it gets `{ended: "moved"}`).
   */
  livePreview(input: { design: Design; panel_id: string; page: number; force?: boolean; mine?: boolean; handoff_from?: string; glass?: Glass }, onEvent: (e: PreviewEvent) => void): Promise<LivePreview>;
  /** onMessage gets the panel's dn/ leaves, `error`, `would_run` (a JSON list): what a tap would have run on HA, and, where
   * taps act (`acts`), what became of one (`ran`, `ask`, `say`) and what the devices say after it (`true`). */
  tryIt(input: { design: Design; board: string; page: number; caps?: string[]; acts?: boolean }, onMessage: (leaf: string, payload: string) => void): Promise<TrySession>;
}

/** A panel's answer to a screen it was sent (panel.py `async_show`): built, refused, or none in time. */
export interface Report { t?: string; why?: string; delivery?: string }

/** The screen went out, but the panel did not say within the wait that it took it. */
export class NoReport extends Error {}

/** The panels, unless one reported an error or refused the screen (thrown with its reason) or did not answer. */
export function settled(panels: Panel[], reports: Record<string, Report | null>): Panel[] {
  const all = Object.values(reports);
  const bad = all.find((r) => r?.t === "error" || r?.t === "refused");
  if (bad) throw new Error(bad.why ?? bad.t);
  const late = all.find((r) => r?.t === "timeout");
  if (late) throw new NoReport(late.why ?? "timeout");
  return panels;
}

export class ApiError extends Error {
  /** `message` is in the user's language when the integration sent a translation key (`key`, `placeholders`). */
  constructor(public code: string, message: string, public key?: string, public placeholders: Record<string, string> = {}) {
    super(message);
  }
}
