import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type Profile } from "../api";
import { useConfirm } from "../components/Confirm";
import { oidcErrorMessage, SsoButton, useProviders } from "../components/Sso";
import { useI18n } from "../i18n";

/** Own login methods: password and OIDC connections (docs/spec/auth.md). */
export default function ProfilePage() {
  const confirm = useConfirm();
  const { t, formatDateTime } = useI18n();
  const providers = useProviders();
  const [params] = useSearchParams();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [error, setError] = useState<string | null>(oidcErrorMessage(params.get("error"), t));
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api.profile().then(setProfile).catch((e) => setError(e.message)), []);
  useEffect(() => void load(), [load]);

  async function onPassword(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.changePassword(
        profile?.has_password ? String(data.get("current")) : null,
        String(data.get("new")),
      );
      form.reset();
      setNotice(t("profile.password.saved"));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.requestFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function disconnect(id: string) {
    if (!(await confirm({ message: t("profile.disconnect.confirm"), confirmLabel: t("common.disconnect"), danger: true }))) return;
    setError(null);
    setNotice(null);
    try {
      await api.removeIdentity(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.requestFailed"));
    }
  }

  if (!profile) return <p className="muted center">{t("common.loading")}</p>;
  // Mirrors the backend rule: the last usable login method cannot be removed.
  const lastMethod = !(profile.has_password && profile.password_login) && profile.identities.length <= 1;
  return (
    <>
      <h1>{t("profile.title")}</h1>
      <p className="muted">{profile.username}</p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}

      <section>
        <h2>{t("profile.password")}</h2>
        {profile.password_login ? (
          <form onSubmit={onPassword}>
            {!profile.has_password && <p className="muted">{t("profile.password.none")}</p>}
            {profile.has_password && (
              <label>
                {t("profile.password.current")}
                <input name="current" type="password" autoComplete="current-password" required />
              </label>
            )}
            <label>
              {t("profile.password.new")}
              <input name="new" type="password" autoComplete="new-password" minLength={10} required />
            </label>
            <button disabled={busy}>
              {profile.has_password ? t("profile.password.change") : t("profile.password.set")}
            </button>
          </form>
        ) : (
          <p className="muted">{t("profile.password.disabled")}</p>
        )}
      </section>

      {(profile.can_connect || profile.identities.length > 0) && (
        <section>
          <h2>{t("profile.connections")}</h2>
          {profile.identities.length === 0 ? (
            <p className="muted">{t("profile.connections.none")}</p>
          ) : (
            <ul className="list">
              {profile.identities.map((i) => (
                <li key={i.id}>
                  <span>
                    {i.provider}{" "}
                    <span className="muted">
                      {t("profile.connections.since", { date: formatDateTime(i.created_at) })}
                    </span>
                  </span>
                  <button
                    type="button"
                    className="secondary"
                    disabled={lastMethod}
                    title={lastMethod ? t("profile.disconnect.last") : undefined}
                    onClick={() => void disconnect(i.id)}
                  >
                    {t("profile.disconnect")}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {profile.can_connect && providers?.oidc && (
            <SsoButton
              name={providers.oidc.name}
              purpose="connect"
              label="profile.connect"
              next="/profile"
              onError={setError}
            />
          )}
        </section>
      )}
    </>
  );
}
