/* Keeping the conversation with the person's AI (HA-321), for the editor and the dashboard card's editor: what was asked is
 * kept before it is sent, and what became of it after. Keeping never holds up or stops the asking. */

/* One request begins. `ask`: a websocket command; `request`: { of?, talk?, wish, ai, photos?, back? }; `lost`: nothing could be
 * kept. Returns `talk`, the promise of the conversation's id (null where it could not be kept), and `done(state, more)`, which
 * the first call alone answers: "made" with `said`, `seen` and the version (`pages` and `header`, or `draft`), "failed" or "stopped". */
/** @param {(m: object) => Promise<any>} ask @param {object} request @param {(e: any) => void} lost */
export function began(ask, request, lost = () => {}) {
    const begun = ask({ type: "lumilang/talk/ask", ...request }).catch((e) => { lost(e); return null; });
    let over = false;
    return {
        talk: begun.then((b) => b?.talk ?? null),
        async done(state, more = {}) {
            if (over) return;
            over = true;
            const turn = await begun;
            if (!turn) return;
            const { pages: _p, header: _h, ...rest } = more, tell = (said) => ask({ type: "lumilang/talk/done", ...turn, state, ...said });
            // A version too large to keep: the words stay, and the conversation says that the version is not there.
            await tell(more).catch(() => tell(rest)).catch(lost);
        },
    };
}
