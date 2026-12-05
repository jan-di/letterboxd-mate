import { Link, useParams } from "react-router-dom";
import { FilmStrip, Frame } from "../components/FilmStrip";
import { Back, Gear } from "../components/icons";
import { useI18n } from "../i18n";
import { useWorkspace } from "../useWorkspace";

/** A workspace: its feed. Configuration lives on the settings page. */
export default function WorkspacePage() {
  const { id = "" } = useParams();
  const { t } = useI18n();
  const { workspace, error } = useWorkspace(id);

  if (!workspace) return error ? <p className="error">{error}</p> : <p className="muted">{t("common.loading")}</p>;

  return (
    <>
      <Link to="/" className="back">
        <Back /> {t("nav.workspaces")}
      </Link>
      <div className="page-title">
        <div className="ws-name">
          <h1 className="disp">{workspace.name}</h1>
          <span className="tag">{t(`role.${workspace.role}`)}</span>
        </div>
        <Link className="btn secondary" to={`/workspaces/${id}/settings`}>
          <Gear /> {t("nav.settings")}
        </Link>
      </div>
      <FilmStrip>
        <Frame>
          <p className="muted">{t("feed.empty")}</p>
        </Frame>
      </FilmStrip>
    </>
  );
}
