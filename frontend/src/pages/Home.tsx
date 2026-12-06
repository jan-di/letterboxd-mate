import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, type FilmSet } from "../api";
import { Feed } from "../components/Feed";
import { Arrow, Gear, Plus } from "../components/icons";
import { useI18n } from "../i18n";

/** Dashboard: every set of the user with a preview of its feed. */
export default function Home() {
  const { t } = useI18n();
  const [sets, setSets] = useState<FilmSet[] | null>(null);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .sets()
      .then(setSets)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("dashboard.loadError")));
  }, [t]);

  async function create(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const ws = await api.createSet(name);
      setSets((list) => [...(list ?? []), ws]);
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
      {sets === null ? (
        <p className="muted">{t("common.loading")}</p>
      ) : sets.length === 0 ? (
        !creating && (
          <div className="panel">
            <p>{t("dashboard.empty")}</p>
            {form}
          </div>
        )
      ) : (
        sets.map((w) => (
          <section className="ws" key={w.id}>
            <div className="ws-head">
              <div className="ws-name">
                <h2 className="disp">{w.name}</h2>
                <span className="tag">{t(`role.${w.role}`)}</span>
              </div>
              <div className="actions">
                <Link className="btn secondary" to={`/sets/${w.id}/settings`}>
                  <Gear /> {t("nav.settings")}
                </Link>
                <Link className="btn" to={`/sets/${w.id}`}>
                  {t("nav.open")} <Arrow />
                </Link>
              </div>
            </div>
            <Feed setId={w.id} pageSize={3} />
          </section>
        ))
      )}
    </>
  );
}
