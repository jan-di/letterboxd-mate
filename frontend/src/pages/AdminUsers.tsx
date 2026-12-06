import { useEffect, useState } from "react";
import { api, ApiError, type AdminUser, type InviteCreated } from "../api";
import { useI18n } from "../i18n";

/** User list and invite creation (docs/spec/admin.md#users). */
export default function AdminUsers() {
  const { t, formatDateTime } = useI18n();
  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [note, setNote] = useState("");
  const [hours, setHours] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);
  const [busy, setBusy] = useState(false);
  const [invite, setInvite] = useState<InviteCreated | null>(null);
  const [error, setError] = useState("");

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : t("common.requestFailed"));

  useEffect(() => {
    api.adminUsers().then(setUsers).catch(fail);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      setInvite(
        await api.adminCreateInvite({
          note: note.trim() || null,
          hours: hours ? Number(hours) : null,
          is_admin: isAdmin,
        }),
      );
      setNote("");
      setError("");
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="page-title">
        <h1 className="disp">{t("admin.users")}</h1>
      </div>
      <p className="muted">{t("admin.usersNote")}</p>
      {error && <p className="error">{error}</p>}

      <section className="panel">
        <h2>{t("admin.invite")}</h2>
        <form onSubmit={create}>
          <label>
            {t("admin.inviteNote")}
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} />
          </label>
          <label>
            {t("admin.inviteHours")}
            <input
              type="number"
              min={1}
              max={8760}
              value={hours}
              placeholder={t("admin.inviteHoursPlaceholder")}
              onChange={(e) => setHours(e.target.value)}
            />
          </label>
          <label className="row">
            <input type="checkbox" checked={isAdmin} onChange={(e) => setIsAdmin(e.target.checked)} />
            {t("admin.inviteAdmin")}
          </label>
          <button type="submit" disabled={busy}>
            {t("admin.inviteCreate")}
          </button>
        </form>
        {invite && (
          <div>
            <p className="muted">
              {t("admin.inviteResult", {
                role: invite.is_admin ? t("admin.roleAdmin") : t("admin.roleUser"),
                until: formatDateTime(invite.expires_at),
              })}
            </p>
            <p className="row">
              <code>{invite.url}</code>
              <button
                type="button"
                className="secondary"
                onClick={() => navigator.clipboard?.writeText(invite.url).catch(() => undefined)}
              >
                {t("admin.inviteCopy")}
              </button>
            </p>
          </div>
        )}
      </section>

      <section className="panel">
        {users === null ? (
          <p className="muted">{t("common.loading")}</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("admin.colUsername")}</th>
                  <th>{t("admin.colRole")}</th>
                  <th>{t("admin.colStatus")}</th>
                  <th>{t("admin.colCreated")}</th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.id}>
                    <td>{u.username}</td>
                    <td>{u.is_admin ? t("admin.roleAdmin") : t("admin.roleUser")}</td>
                    <td>{u.is_active ? t("admin.active") : t("admin.inactive")}</td>
                    <td>{formatDateTime(u.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
