import { useState, type FormEvent } from "react";
import {
  Navigate,
  useLocation,
  useNavigate,
  useSearchParams,
} from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { AuthLayout } from "../components/Layout";
import { useI18n } from "../i18n";
import { oidcErrorMessage, SsoButton, useProviders } from "../components/Sso";

// Only accept in-app paths, so the redirect target can never point to another origin.
function redirectTarget(state: unknown): string {
  const from = (state as { from?: unknown } | null)?.from;
  return typeof from === "string" && /^\/(?![/\\])/.test(from) ? from : "/";
}

export default function Login() {
  const { user, loading, setUser } = useAuth();
  const { t } = useI18n();
  const navigate = useNavigate();
  const target = redirectTarget(useLocation().state);
  const providers = useProviders();
  const [params] = useSearchParams();
  const [error, setError] = useState<string | null>(
    oidcErrorMessage(params.get("error"), t),
  );
  const [busy, setBusy] = useState(false);

  if (!loading && user) return <Navigate to={target} replace />;

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      setUser(
        await api.login(
          String(form.get("username")),
          String(form.get("password")),
        ),
      );
      navigate(target, { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : t("auth.loginFailed"));
    } finally {
      setBusy(false);
    }
  }

  const form = (
    <form onSubmit={onSubmit}>
      <label>
        {t("auth.username")}
        <input name="username" autoComplete="username" required autoFocus />
      </label>
      <label>
        {t("auth.password")}
        <input
          name="password"
          type="password"
          autoComplete="current-password"
          required
        />
      </label>
      <button disabled={busy}>{t("auth.login")}</button>
    </form>
  );

  return (
    <AuthLayout>
      <div className="methods">
        {providers?.password && form}
        {providers?.password && providers.oidc && (
          <p className="or-divider">{t("auth.or")}</p>
        )}
        {providers?.oidc && (
          <SsoButton
            name={providers.oidc.name}
            purpose="login"
            label="auth.sso"
            next={target}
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
