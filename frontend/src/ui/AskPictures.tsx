/* A design from elsewhere that names web addresses for pictures: the person says whether it may use them (HA-287). */
import { useState } from "preact/hooks";
import { ApiError } from "../api/types";
import { useApp } from "../context";

/** `ask(run)`: `run()`, and where the integration answers with addresses, `run(yes)` once the person chose; null when
 * they cancelled. `question` is shown until then. */
export function useAskPictures() {
  const { t } = useApp();
  const [asked, setAsked] = useState<{ addresses: string[]; answer: (yes: boolean | null) => void } | null>(null);
  const ask = async <T,>(run: (pictures?: boolean) => Promise<T>): Promise<T | null> => {
    try {
      return await run();
    } catch (e) {
      if (!(e instanceof ApiError && e.code === "pictures")) throw e;
      const yes = await new Promise<boolean | null>((answer) => setAsked({ addresses: e.message.split("\n"), answer }));
      setAsked(null);
      return yes === null ? null : run(yes);
    }
  };
  const question = asked && (
    <div class="alert warn" role="group" aria-label={t("pictures.ask")}>
      <div class="grow">
        <p style={{ marginTop: 0 }}>{t("pictures.ask")}</p>
        <ul>{asked.addresses.map((a) => <li key={a} style={{ overflowWrap: "anywhere" }}>{a}</li>)}</ul>
        <button type="button" class="btn" onClick={() => asked.answer(false)}>{t("pictures.leave")}</button>{" "}
        <button type="button" class="btn text" onClick={() => asked.answer(true)}>{t("pictures.load")}</button>{" "}
        <button type="button" class="btn text" onClick={() => asked.answer(null)}>{t("common.cancel")}</button>
      </div>
    </div>
  );
  return { ask, question };
}
