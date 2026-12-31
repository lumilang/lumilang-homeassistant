import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

const INSTALL_PAGE = "https://lumilang.ai/install/";
const FORUM = "https://community.home-assistant.io/c/third-party/15";

/** "Install a panel" (journey.md §5): the installer is a website, so this only says so and opens it. A step of
 * "Add a panel" with `onBack` and `onNext`.  @req HA-84 @req HA-86 */
export function InstallDialog({ onClose, onBack, onNext }: { onClose: () => void; onBack?: () => void; onNext?: () => void }) {
  const { t } = useApp();
  return (
    <Dialog
      title={t("install.title")}
      onClose={onClose}
      footer={<>
        {onBack && <button class="btn text" onClick={onBack}>{t("guide.back")}</button>}
        {onNext && <button class="btn out" onClick={onNext}>{t("guide.installed")}</button>}
        <a class="btn" href={INSTALL_PAGE} target="_blank" rel="noopener noreferrer" autoFocus>
          <Icon name="open-in-new" />{t("install.open")}
        </a>
      </>}
    >
      <p style={{ margin: "0 0 12px" }}>{t("install.body")}</p>
      <p class="muted" style={{ margin: "0 0 12px" }}>{t("install.needs")}</p>
      <a class="fine" href={FORUM} target="_blank" rel="noopener noreferrer">{t("install.help")}</a>
    </Dialog>
  );
}
