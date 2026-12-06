import { useEffect, useState } from "react";
import { api, type OidcPurpose, type Providers } from "../api";
import { useI18n } from "../i18n";

/** The login methods the operator has enabled (null while loading). */
export function useProviders(): Providers | null {
  const [providers, setProviders] = useState<Providers | null>(null);
  useEffect(() => {
    // If this fails, show the password form: the API answers for itself.
    api.providers().then(setProviders, () => setProviders({ password: true, oidc: null }));
  }, []);
  return providers;
}

/** Starts an OIDC round trip; the browser leaves the app and comes back to `next`. */
export function SsoButton({
  name,
  purpose,
  label,
  inviteToken,
  next,
  className = "secondary",
  onError,
}: {
  name: string;
  purpose: OidcPurpose;
  label: "auth.sso" | "auth.sso.register" | "profile.connect";
  inviteToken?: string;
  next?: string;
  className?: string;
  onError: (message: string) => void;
}) {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      className={className}
      disabled={busy}
      onClick={async () => {
        setBusy(true);
        try {
          await api.oidcStart(purpose, { inviteToken, next });
        } catch (err) {
          setBusy(false);
          onError(err instanceof Error ? err.message : t("auth.sso.failed"));
        }
      }}
    >
      {t(label, { name })}
    </button>
  );
}

/** Message for the `?error=` code the backend puts on the URL after a failed OIDC round trip. */
export function oidcErrorMessage(code: string | null, t: ReturnType<typeof useI18n>["t"]) {
  if (!code) return null;
  const key = `auth.error.${code}` as Parameters<typeof t>[0];
  return t(key) !== key ? t(key) : t("auth.error.oidc_failed");
}
