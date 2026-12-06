import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { AuthLayout } from "../components/Layout";
import { useI18n } from "../i18n";
import { SsoButton, useProviders } from "../components/Sso";

export default function Register() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const { setUser } = useAuth();
  const { t } = useI18n();
  const navigate = useNavigate();
  const providers = useProviders();
  const [valid, setValid] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!token) return setValid(false);
    api.inviteValid(token).then(
      (r) => setValid(r.valid),
      () => setValid(false),
    );
  }, [token]);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const password = String(form.get("password"));
    if (password !== String(form.get("password2")))
      return setError(t("auth.register.mismatch"));
    setBusy(true);
    setError(null);
    try {
      setUser(
        await api.register(token, String(form.get("username")), password),
      );
      navigate("/", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : t("auth.register.failed"));
    } finally {
      setBusy(false);
    }
  }

  if (valid === null)
    return (
      <AuthLayout>
        <p className="muted">{t("auth.register.checking")}</p>
      </AuthLayout>
    );
  if (!valid)
    return (
      <AuthLayout>
        <h1>{t("auth.register.invalidTitle")}</h1>
        <p>{t("auth.register.invalidText")}</p>
      </AuthLayout>
    );

  return (
    <AuthLayout>
      <h1>{t("auth.register.title")}</h1>
      <div className="methods">
        {providers?.password && (
          <form onSubmit={onSubmit}>
            <label>
              {t("auth.username")}
              <input
                name="username"
                autoComplete="username"
                required
                autoFocus
              />
            </label>
            <label>
              {t("auth.register.passwordMin")}
              <input
                name="password"
                type="password"
                autoComplete="new-password"
                minLength={10}
                required
              />
            </label>
            <label>
              {t("auth.register.repeat")}
              <input
                name="password2"
                type="password"
                autoComplete="new-password"
                minLength={10}
                required
              />
            </label>
            <button disabled={busy}>{t("auth.register.submit")}</button>
          </form>
        )}
        {providers?.password && providers.oidc && (
          <p className="or-divider">{t("auth.or")}</p>
        )}
        {providers?.oidc && (
          <SsoButton
            name={providers.oidc.name}
            purpose="register"
            label="auth.sso.register"
            inviteToken={token}
            className={providers.password ? "secondary" : ""}
            onError={setError}
          />
        )}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </AuthLayout>
  );
}
