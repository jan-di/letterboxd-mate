import { Link, useParams } from "react-router-dom";
import { Feed } from "../components/Feed";
import { Back, Gear } from "../components/icons";
import { useI18n } from "../i18n";
import { useSet } from "../useSet";

/** A set: its feed. Configuration lives on the settings page. */
export default function SetPage() {
  const { id = "" } = useParams();
  const { t } = useI18n();
  const { set, error } = useSet(id);

  if (!set) return error ? <p className="error">{error}</p> : <p className="muted">{t("common.loading")}</p>;

  return (
    <>
      <Link to="/" className="back">
        <Back /> {t("nav.sets")}
      </Link>
      <div className="page-title">
        <div className="ws-name">
          <h1 className="disp">{set.name}</h1>
          <span className="tag">{t(`role.${set.role}`)}</span>
        </div>
        <Link className="btn secondary" to={`/sets/${id}/settings`}>
          <Gear /> {t("nav.settings")}
        </Link>
      </div>
      <Feed setId={id} pageSize={30} paged />
    </>
  );
}
