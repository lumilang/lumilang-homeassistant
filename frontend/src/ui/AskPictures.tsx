/* A design from elsewhere that names web addresses for pictures: the person says whether it may use them (HA-287). */
import { useState } from "preact/hooks";
import { ApiError } from "../api/types";
import { useApp } from "../context";

/** `ask(run)`: `run()`, and where the integration answers with addresses, or with security devices an imported file
 * controls, `run` again once the person chose; null when they cancelled. `question` is shown until then. */
export function useAskPictures() {
  const { t } = useApp();
  const [asked, setAsked] = useState<{ controls: boolean; lines: string[]; answer: (yes: boolean | null) => void } | null>(null);
  const ask = async <T,>(run: (pictures?: boolean, controls?: boolean) => Promise<T>): Promise<T | null> => {
    let pictures: boolean | undefined, controls: boolean | undefined;
    for (;;) {
      try {
        return await run(pictures, controls);
      } catch (e) {
        if (!(e instanceof ApiError && (e.code === "pictures" || e.code === "controls"))) throw e;
        const about = e.code === "controls";
        const yes = await new Promise<boolean | null>((answer) => setAsked({ controls: about, lines: e.message.split("\n"), answer }));
        setAsked(null);
        if (yes === null) return null;
        if (about) controls = yes;
        else pictures = yes;
      }
    }
  };
  const text = asked && t(asked.controls ? "controls.ask" : "pictures.ask");
  const question = asked && (
    <div class="alert warn" role="group" aria-label={text!}>
      <div class="grow">
        <p style={{ marginTop: 0 }}>{text}</p>
        <ul>{asked.lines.map((a) => <li key={a} style={{ overflowWrap: "anywhere" }}>{a}</li>)}</ul>
        {asked.controls ? <button type="button" class="btn text" onClick={() => asked.answer(true)}>{t("controls.import")}</button> : <>
          <button type="button" class="btn" onClick={() => asked.answer(false)}>{t("pictures.leave")}</button>{" "}
          <button type="button" class="btn text" onClick={() => asked.answer(true)}>{t("pictures.load")}</button>
        </>}{" "}
        <button type="button" class="btn text" onClick={() => asked.answer(null)}>{t("common.cancel")}</button>
      </div>
    </div>
  );
  return { ask, question };
}
