import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

const INSTALL_PAGE = "https://lumilang.ai/install/";
const FORUM = "https://community.home-assistant.io/c/third-party/15";

/** "Install a panel" (journey.md §5): the installer is a website, so this only says so and opens it.  @req HA-84 @req HA-86 */
export function InstallDialog({ onClose }: { onClose: () => void }) {
  const { t } = useApp();
  return (
    <Dialog
      title={t("install.title")}
      onClose={onClose}
      footer={
        <a class="btn" href={INSTALL_PAGE} target="_blank" rel="noopener noreferrer" autoFocus>
          <Icon name="open-in-new" />{t("install.open")}
        </a>
      }
    >
      <p style={{ margin: "0 0 12px" }}>{t("install.body")}</p>
      <p class="muted" style={{ margin: "0 0 12px" }}>{t("install.needs")}</p>
      <a class="fine" href={FORUM} target="_blank" rel="noopener noreferrer">{t("install.help")}</a>
    </Dialog>
  );
}
