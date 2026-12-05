import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, type Workspace } from "../api";
import { FilmStrip, Frame } from "../components/FilmStrip";
import { Arrow, Gear, Plus } from "../components/icons";
import { useI18n } from "../i18n";

/** Dashboard: every workspace of the user with a preview of its feed. */
export default function Home() {
  const { t } = useI18n();
  const [workspaces, setWorkspaces] = useState<Workspace[] | null>(null);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .workspaces()
      .then(setWorkspaces)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("dashboard.loadError")));
  }, [t]);

  async function create(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const ws = await api.createWorkspace(name);
      setWorkspaces((list) => [...(list ?? []), ws]);
      setName("");
      setCreating(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("dashboard.createError"));
    }
  }

  const form = (
    <form className="inline" onSubmit={create}>
      <input
        value={name}
        onChange={(e) => setName(e.target.value)}
        maxLength={80}
        required
        autoFocus
        aria-label={t("dashboard.name")}
        placeholder={t("dashboard.name")}
      />
      <button disabled={!name.trim()}>{t("dashboard.create")}</button>
    </form>
  );

  return (
    <>
      <div className="page-title">
        <h1 className="disp">{t("dashboard.title")}</h1>
        <button onClick={() => setCreating(!creating)} aria-expanded={creating}>
          <Plus /> {t("dashboard.new")}
        </button>
      </div>
      {creating && <div className="panel">{form}</div>}
      {error && <p className="error">{error}</p>}
      {workspaces === null ? (
        <p className="muted">{t("common.loading")}</p>
      ) : workspaces.length === 0 ? (
        !creating && (
          <div className="panel">
            <p>{t("dashboard.empty")}</p>
            {form}
          </div>
        )
      ) : (
        workspaces.map((w) => (
          <section className="ws" key={w.id}>
            <div className="ws-head">
              <div className="ws-name">
                <h2 className="disp">{w.name}</h2>
                <span className="tag">{t(`role.${w.role}`)}</span>
              </div>
              <div className="actions">
                <Link className="btn secondary" to={`/workspaces/${w.id}/settings`}>
                  <Gear /> {t("nav.settings")}
                </Link>
                <Link className="btn" to={`/workspaces/${w.id}`}>
                  {t("nav.open")} <Arrow />
                </Link>
              </div>
            </div>
            {/* The feed API does not exist yet (message format is an open question in channels.md). */}
            <FilmStrip>
              <Frame>
                <p className="muted">{t("feed.empty")}</p>
              </Frame>
            </FilmStrip>
          </section>
        ))
      )}
    </>
  );
}
