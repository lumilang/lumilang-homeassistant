/* The Share sheet (HA-281, HA-282): filled in by itself, Continue as a link the browser follows, the leak check, the
 * sign-in on the way, the photos, what it works with, and how many presses it takes. The presses are counted here in
 * the page's own code; a real browser with the store counts them in tests/store_e2e. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../src/api/types";
import de from "../src/i18n/de.json";
import en from "../src/i18n/en.json";
import { Markdown } from "../src/store/Markdown";
import { handoff, MAX_SUMMARY, ShareSheet } from "../src/store/ShareSheet";
import { StorePage } from "../src/store/StorePage";
import { useSharing } from "../src/store/sharing";
import { addLink, WorksWith } from "../src/store/WorksWith";
import { Menu } from "../src/ui/Menu";
import { mountWith } from "./storeHelpers";

const entry = { id: "e1", link: "l1", time: "2026-10-13T08:00:00Z", document: { lumilang: 1, id: "x", root: { type: "label", text: "{sensor.outdoor_temperature}" } }, state: {} };
const sheet = (opts: Parameters<typeof mountWith>[1] = {}, props = {}) => mountWith(<ShareSheet source={{ kind: "assist", id: "e1" }} onClose={() => {}} {...props} />, { entries: [entry], ...opts });
const go = async () => { const a = (await screen.findByRole("link", { name: "Continue" })) as HTMLAnchorElement; await waitFor(() => expect((screen.getByLabelText("Title") as HTMLInputElement).value).not.toBe("")); return a; };
const stay = (e: Event) => { if ((e.target as Element).closest("a")) e.preventDefault(); };

let presses = 0, typed = 0;
const press = (e: Event) => { if (e.isTrusted || (e.target as Element).closest("a,button,input,select,label,summary")) presses++; };
const type = () => { typed++; };
beforeEach(() => {
  presses = typed = 0;
  document.addEventListener("click", press, true);
  document.addEventListener("input", type, true);
  document.addEventListener("click", stay); // happy-dom would follow the link
});
afterEach(() => { cleanup(); document.removeEventListener("click", press, true); document.removeEventListener("input", type, true); document.removeEventListener("click", stay); vi.restoreAllMocks(); vi.useRealTimers(); });

describe("the share sheet", () => {
  it("opens filled in and needs one press: a link to the page that waits, and the design sent with its number", async () => {
    const sharePublish = vi.fn(async (_: any) => ({ item_id: "i", version_id: "v", seq: 1, created: true, submission: { id: "s1", approve_url: "https://store.example/approve/v", status: "pending" } }));
    sheet({ api: { sharePublish } });
    const a = await go();
    expect(a.target).toBe("_blank");
    expect(a.rel).toBe("noopener");
    const n = /^https:\/\/store\.example\/store\/share\/wait\?n=([A-Za-z0-9_-]{32})$/.exec(a.href)![1];
    fireEvent.click(a);
    await waitFor(() => expect(sharePublish).toHaveBeenCalledOnce());
    const sent = sharePublish.mock.calls[0][0];
    expect(sent).toMatchObject({ source: { kind: "assist", id: "e1" }, target: "unlisted", handoff: n, license: "CC-BY-4.0", works_with: [{ domain: "hue", name: "Philips Hue", custom: false }] });
    expect(sent.description).toContain("This design shows:");
    expect(sent.title).toBe("X");
    expect([presses, typed]).toEqual([1, 0]);
    expect(await screen.findByText(/Confirm on the page that opened/)).toBeTruthy();
  });

  it("says in one sentence why not, and offers nothing to send, while sharing is closed or does not answer", async () => {
    for (const [sharing, said] of [["closed", en["sharing.closed"]], ["unknown", en["sharing.unknown"]]] as const) {
      const sharePublish = vi.fn(), asked = vi.fn(async () => sharing);
      sheet({ api: { sharePublish, sharing: asked } });
      expect((await screen.findByText(said)).getAttribute("role")).toBe("status");
      expect(document.querySelector(".share-go")).toBeNull();
      expect(screen.queryByLabelText("Title")).toBeNull();
      expect(asked).toHaveBeenCalledOnce();
      expect(asked).toHaveBeenCalledWith(true);
      expect(sharePublish).not.toHaveBeenCalled();
      cleanup();
    }
  });

  it("asks as a page opens without a press, leaves Share alone when nothing was asked, and asks again on the press", async () => {
    const sharing = vi.fn(async (pressed: boolean) => (pressed ? ("closed" as const) : null));
    function Page() {
      const [pressed, press] = useState(false), { known, off } = useSharing(pressed);
      return <button aria-disabled={!!off} onClick={() => press(true)}>{known ? off : "not asked"}</button>;
    }
    mountWith(<Page />, { api: { sharePublish: vi.fn(), sharing } });
    await waitFor(() => expect(sharing).toHaveBeenCalledWith(false));
    const button = screen.getByRole("button", { name: "not asked" });
    expect(button.getAttribute("aria-disabled")).toBe("false");
    fireEvent.click(button);
    expect(await screen.findByText(en["sharing.closed"])).toBeTruthy();
    expect(sharing.mock.calls).toEqual([[false], [true]]);
  });

  it("asks once for all the cards of a page, and once more for a press that met no answer", async () => {
    const Card = ({ pressed }: { pressed?: boolean }) => <p>{useSharing(pressed).off ?? "-"}</p>;
    const linked = vi.fn(async () => "closed" as const);
    mountWith(<>{Array.from({ length: 20 }, (_, i) => <Card key={i} />)}</>, { api: { sharePublish: vi.fn(), sharing: linked } });
    expect(await screen.findAllByText(en["sharing.closed"])).toHaveLength(20);
    expect(linked).toHaveBeenCalledOnce();
    cleanup();
    const unlinked = vi.fn(async (pressed: boolean) => (pressed ? ("closed" as const) : null));
    mountWith(<><Card /><Card /><Card pressed /></>, { api: { sharePublish: vi.fn(), sharing: unlinked } });
    await screen.findByText(en["sharing.closed"]);
    expect(unlinked.mock.calls).toEqual([[false], [true]]);
  });

  it("greys Share in a menu with the reason, and its press still says it", async () => {
    const run = vi.fn();
    render(<Menu label="More" items={[{ label: "Share", off: en["sharing.closed"], run }]} />);
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    const item = screen.getByRole("menuitem", { name: "Share" });
    expect([item.getAttribute("aria-disabled"), item.title]).toEqual(["true", en["sharing.closed"]]);
    fireEvent.click(item);
    expect(run).toHaveBeenCalledOnce();
  });

  it("shows the link here once it was confirmed there", async () => {
    sheet({ api: { shareResult: async () => ({ status: "approved", share_url: "https://store.example/s/tok" }) } });
    fireEvent.click(await go());
    expect(((await screen.findByLabelText("Share link", undefined, { timeout: 4000 })) as HTMLInputElement).value).toBe("https://store.example/s/tok");
  });

  it("offers two licences and no choice of who sees it, and keeps the extras closed", async () => {
    sheet();
    await go();
    expect(screen.getAllByRole("radio").map((r) => (r as HTMLInputElement).value)).toEqual(["CC-BY-4.0", "CC0-1.0"]);
    expect(screen.queryByText(/Public|Private/)).toBeNull();
    expect([...document.querySelectorAll("details")].every((d) => !d.open)).toBe(true);
    expect((document.querySelector(".share-more input") as HTMLInputElement).maxLength).toBe(MAX_SUMMARY);
    expect(MAX_SUMMARY).toBe(280);
  });

  it("stays shut while something must not leave, and says where it is", async () => {
    const sharePublish = vi.fn();
    const leaky = { ...entry, document: { lumilang: 1, id: "x", root: { type: "label", text: "sensor.attic_temperature" } } };
    sheet({ entries: [leaky], api: { sharePublish } });
    expect((await screen.findAllByRole("alert")).map((a) => a.textContent).join()).toMatch(/One text below must not leave your home/);
    expect(screen.queryByRole("link", { name: "Continue" })).toBeNull();
    expect((screen.getByRole("button", { name: "Continue" }) as HTMLButtonElement).disabled).toBe(true);
    expect((document.querySelector(".share-texts") as HTMLDetailsElement).open).toBe(true);
  });

  it("says a link in the description before Continue, at the field", async () => {
    const shareWords = vi.fn(async (w: any) => (/https:/.test(w.description) ? [{ field: "description" as const, why: "host" }] : []));
    sheet({ api: { shareWords } });
    await go();
    fireEvent.input(document.querySelector(".share textarea")!, { target: { value: "see https://example.org" } });
    expect((await screen.findByText(/Description: Holds a web link or a network address/)).textContent).toMatch(/Change it to continue/);
    expect((screen.getByRole("button", { name: "Continue" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.input(document.querySelector(".share textarea")!, { target: { value: "a hall" } });
    await go();
    expect(document.querySelector("[data-wrong]")).toBeNull();
  });

  it("shared before: opens with the person's own words and photos, and sends which photos stay", async () => {
    const sharePublish = vi.fn(async (_: any) => ({ item_id: "i", version_id: "v", seq: 2, created: true, submission: null }));
    const mine = { title: "My hall", summary: "", description: "**Mine**", tags: ["hall"], license: "CC0-1.0", works_with: [], photos: [{ id: "p1", alt: "Wall" }, { id: "p2", alt: "" }], share_url: "https://store.example/d/k/abc" };
    sheet({ api: { sharePublish, sharedBefore: async () => mine } });
    const a = await go();
    expect((screen.getByLabelText("Title") as HTMLInputElement).value).toBe("My hall");
    expect((document.querySelector(".share textarea") as HTMLTextAreaElement).value).toBe("**Mine**");
    expect(screen.getByText(/The link stays the same/)).toBeTruthy();
    expect((document.querySelector(".share-photos img") as HTMLImageElement).src).toBe("https://store.example/d/k/abc/photos/p1.webp");
    fireEvent.click(screen.getByRole("button", { name: "Remove Photo 2" }));
    fireEvent.click(a);
    await waitFor(() => expect(sharePublish).toHaveBeenCalledOnce());
    expect(sharePublish.mock.calls[0][0]).toMatchObject({ description: "**Mine**", license: "CC0-1.0", tags: ["hall"], photos: [], kept: [{ id: "p1", alt: "Wall" }] });
  });

  it("shared before and open to others: says that the words change at once, not after the confirmation", async () => {
    const mine = { title: "T", summary: "", description: "", tags: [], license: null, works_with: [], photos: [] };
    sheet({ api: { sharedBefore: async () => ({ ...mine, share_url: "https://store.example/d/k/abc" }) } });
    await go();
    expect(screen.getByText(en["sharing.next_again"])).toBeTruthy();
    expect(screen.queryByText(en["sharing.next"])).toBeNull();
    cleanup();
    sheet({ api: { sharedBefore: async () => ({ ...mine, share_url: null }) } });
    await go();
    expect(screen.getByText(en["sharing.next"])).toBeTruthy();
  });

  it("a press before the works-with list is found does not say that there is none", async () => {
    const sharePublish = vi.fn(async (_: any) => ({ item_id: "i", version_id: "v", seq: 1, created: true, submission: null }));
    sheet({ api: { sharePublish, shareWorksWith: (x: any) => ("source" in x ? new Promise<never>(() => {}) : Promise.resolve([])) } });
    fireEvent.click(await go());
    await waitFor(() => expect(sharePublish).toHaveBeenCalledOnce());
    expect(sharePublish.mock.calls[0][0]).not.toHaveProperty("works_with");
  });

  it("beside a name its author chose stands what the link really adds", () => {
    mountWith(<WorksWith list={[{ domain: "other", name: "Philips Hue", custom: true, repository: "someone-else/other" }, { domain: "mqtt", name: "Philips Hue", custom: false }, { domain: "moon", name: "Moon", custom: false }]} />);
    const rows = [...document.querySelectorAll(".works-with li")].map((x) => x.textContent!);
    expect(rows[0]).toContain("someone-else/other");
    expect(rows[0]).toContain("Add someone-else/other");
    expect(rows[1]).toContain("mqtt");
    expect(rows[2]).toBe("MoonAdd Moon");
  });

  it("without an account, the same press signs in and goes on by itself", async () => {
    const tab: any = { closed: false, close: vi.fn(), location: { href: "" }, opener: {} };
    vi.spyOn(window, "open").mockReturnValue(tab);
    let linked = false;
    const sharePublish = vi.fn(async (_: any) => ({ item_id: "i", version_id: "v", seq: 1, created: true, submission: { id: "s1", approve_url: "https://store.example/approve/v", status: "pending" } }));
    sheet({ api: {
      sharePublish, account: async () => (linked ? { entry_id: "a", name: "T", state: "signed_in", base: "https://store.example" } : null),
      accountSignIn: async (flow?: string) => { if (!flow) return { state: "waiting", flow_id: "f", url: "https://store.example/link?code=AB", code: "AB" }; linked = true; return { state: "done" }; },
    } });
    const b = (await screen.findByRole("button", { name: "Continue" })) as HTMLButtonElement;
    await waitFor(() => expect(b.disabled).toBe(false));
    fireEvent.click(b);
    await waitFor(() => expect(sharePublish).toHaveBeenCalledOnce(), { timeout: 8000 });
    const url = new URL(tab.location.href);
    expect(url.searchParams.get("code")).toBe("AB");
    expect(sharePublish.mock.calls[0][0].handoff).toBe(url.searchParams.get("then"));
    expect(tab.opener).toBeNull();
    expect([presses, typed]).toEqual([1, 0]);
  }, 12000);

  it("says why it was not shared and lets the person try again with a new number", async () => {
    sheet({ api: { sharePublish: async () => { throw new ApiError("store_older", "store_older"); } } });
    const before = (await go()).href;
    fireEvent.click(await go());
    expect(await screen.findByText(/older than this version/)).toBeTruthy();
    expect((await go()).href).not.toBe(before);
  });

  it("says in plain words that sharing is not open for the account", async () => {
    sheet({ api: { sharePublish: async () => ({ item_id: "i", version_id: "v", seq: 3, created: false, submission: null, gate: { target: "unlisted" as const, failed: [{ id: "store-open", status: "fail", what: "the store is not open", fix: "x" }] } }) } });
    fireEvent.click(await go());
    expect(await screen.findByText("Sharing is not open for your account yet.")).toBeTruthy();
  });

  it("keeps what the person took off the list of integrations off it", async () => {
    const sharePublish = vi.fn(async (_: any) => ({ item_id: "i", version_id: "v", seq: 1, created: true, submission: null }));
    sheet({ api: { sharePublish } });
    fireEvent.click(await screen.findByRole("button", { name: "Remove Philips Hue" }));
    fireEvent.click(await go());
    await waitFor(() => expect(sharePublish.mock.calls[0][0].works_with).toEqual([]));
  });

  it("adds a photo and sends it with its words", async () => {
    (URL as any).createObjectURL = () => "blob:x"; (URL as any).revokeObjectURL = () => {};
    const sharePublish = vi.fn(async (_: any) => ({ item_id: "i", version_id: "v", seq: 1, created: true, submission: null }));
    sheet({ api: { sharePublish, sharePhoto: async () => "ph1" } });
    const a = await go();
    const file = document.querySelector<HTMLInputElement>('.share-photos input[type="file"]')!;
    fireEvent.change(file, { target: { files: [new File(["x"], "wall.jpg", { type: "image/jpeg" })] } });
    fireEvent.input(await screen.findByLabelText("What the photo shows wall.jpg"), { target: { value: "On the wall" } });
    fireEvent.click((await go()) ?? a);
    await waitFor(() => expect(sharePublish.mock.calls[0][0].photos).toEqual([{ id: "ph1", alt: "On the wall" }]));
  });

  it("uses no word of the trade, in either language", () => {
    for (const words of [en, de] as Record<string, string>[]) {
      const said = Object.entries(words).filter(([k]) => /^(sharing|share|works|adopt|shares|store\.item)\./.test(k)).map(([, v]) => v.replace(/\{[^{}]*\}/g, "")).join("\n");
      expect(said).not.toMatch(/\bports?\b|re-map|mapping|\bhash|Anschl(uss|üsse)|Zuordnung/i);
    }
  });
});

describe("paste link", () => {
  it("opens the design on the clipboard and puts it on a panel in three presses, nothing typed", async () => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { readText: async () => "https://store.example/s/tok" } });
    const { api } = mountWith(<StorePage />);
    const item = (await api.storeList!({})).items.find((i) => i.title === "Weather (e-paper)")!;
    api.storeOpenShare = async () => item;
    const install = vi.spyOn(api as any, "storeInstall");
    fireEvent.click(await screen.findByRole("button", { name: "Paste link" }));
    const open = await screen.findByRole("dialog", { name: item.title });
    fireEvent.click(await within(open).findByRole("button", { name: "Put on a panel" }));
    const put = (await screen.findByRole("button", { name: "Put on this panel" })) as HTMLButtonElement;
    await waitFor(() => expect(put.disabled).toBe(false));
    fireEvent.click(put);
    await waitFor(() => expect(install).toHaveBeenCalledOnce());
    expect(presses).toBeLessThanOrEqual(4);
    expect(typed).toBe(0);
    delete (navigator as any).clipboard;
  });
});

describe("the description's preview", () => {
  const shown = (text: string) => { const { container } = render(<Markdown text={text} />); return container.querySelector(".md")!; };
  it("draws the marks and never what a stranger wrote as HTML", () => {
    const md = shown("# Head\n\nA **bold** _word_ <img src=x onerror=alert(1)>\n\n- one\n- two\n  - deep\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n> said\n\n```\ncode *x*\n```\n\n---");
    expect(md.querySelector("h3")!.textContent).toBe("Head");
    expect(md.querySelector("strong")!.textContent).toBe("bold");
    expect(md.querySelector("em")!.textContent).toBe("word");
    expect(md.querySelector("img")).toBeNull();
    expect(md.textContent).toContain("<img src=x onerror=alert(1)>");
    expect(md.querySelectorAll("li").length).toBe(3);
    expect(md.querySelectorAll("td").length).toBe(2);
    expect(md.querySelector("pre")!.textContent).toBe("code *x*");
    expect(md.querySelector("hr")).toBeTruthy();
  });
  it("keeps a link's words and drops its address, and leaves names with underscores alone", () => {
    const md = shown("[read](javascript:alert(1)) https://x.example a_b_c");
    expect(md.querySelector("a")).toBeNull();
    expect(md.textContent).toContain("read");
    expect(md.textContent).not.toContain("javascript");
    expect(md.querySelector("em")).toBeNull();
  });
  it("takes hostile input in linear steps", () => {
    const t0 = performance.now();
    for (const x of ["*", "_", "[", "`", "**a", "> ", "- ", "|-"]) shown(x.repeat(Math.floor(8000 / x.length)));
    expect(performance.now() - t0).toBeLessThan(3000);
  });
});

it("builds the quick links from checked parts only", () => {
  expect(addLink({ domain: "hue", name: "Hue", custom: false })).toBe("https://my.home-assistant.io/redirect/config_flow_start/?domain=hue");
  expect(addLink({ domain: "thing", name: "Thing", custom: true, repository: "maker/ha-thing" })).toBe("https://my.home-assistant.io/redirect/marketplace_repository/?owner=maker&repository=ha-thing&category=integration");
  expect(addLink({ domain: "thing", name: "Thing", custom: true, repository: "https://evil.example/x" })).toBeNull();
  expect(addLink({ domain: "x&y=1", name: "X", custom: false })).toBeNull();
  expect(handoff()).toMatch(/^[A-Za-z0-9_-]{32}$/);
});
