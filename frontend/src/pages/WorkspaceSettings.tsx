import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, type Member, type Role, type Workspace } from "../api";
import { useAuth } from "../auth";
import { Back, Plus } from "../components/icons";
import { useI18n } from "../i18n";
import { useWorkspace } from "../useWorkspace";
import LetterboxdUsers from "./LetterboxdUsers";

/** Workspace settings: general, members, Letterboxd users, actions. Viewers see it read-only. */
export default function WorkspaceSettings() {
  const { id = "" } = useParams();
  const { t } = useI18n();
  const { workspace, setWorkspace, error } = useWorkspace(id);

  if (!workspace) return error ? <p className="error">{error}</p> : <p className="muted">{t("common.loading")}</p>;
  return <Settings workspace={workspace} onChange={setWorkspace} />;
}

function Settings({ workspace, onChange }: { workspace: Workspace; onChange: (w: Workspace) => void }) {
  const { user } = useAuth();
  const { t } = useI18n();
  const navigate = useNavigate();
  const id = workspace.id;
  const manager = workspace.role === "manager";

  const [name, setName] = useState(workspace.name);
  const [members, setMembers] = useState<Member[]>([]);
  const [addingMember, setAddingMember] = useState(false);
  const [error, setError] = useState("");

  const fail = useCallback(
    (e: unknown) => setError(e instanceof ApiError ? e.message : t("common.requestFailed")),
    [t],
  );

  const loadMembers = useCallback(() => api.members(id).then(setMembers), [id]);
  useEffect(() => {
    loadMembers().catch(fail);
  }, [loadMembers, fail]);

  // Run a mutation, then refresh. A 404 means we lost access (e.g. removed ourselves).
  async function act(fn: () => Promise<unknown>) {
    setError("");
    try {
      await fn();
      await loadMembers();
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) navigate("/", { replace: true });
      else fail(e);
    }
  }

  async function rename(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const ws = await api.renameWorkspace(id, name);
      onChange(ws);
      setName(ws.name);
    } catch (err) {
      fail(err);
    }
  }

  async function remove() {
    if (!confirm(t("settings.deleteConfirm", { name: workspace.name }))) return;
    try {
      await api.deleteWorkspace(id);
      navigate("/", { replace: true });
    } catch (e) {
      fail(e);
    }
  }

  return (
    <>
      <Link to={`/workspaces/${id}`} className="back">
        <Back /> {workspace.name}
      </Link>
      <div className="page-title">
        <h1 className="disp">{t("settings.title")}</h1>
        <span className="tag">{t(`role.${workspace.role}`)}</span>
      </div>
      {!manager && <p className="muted">{t("settings.viewerNote")}</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      <section className="panel">
        <h2 className="disp">{t("settings.general")}</h2>
        {manager ? (
          <form className="inline" onSubmit={rename}>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={80}
              required
              aria-label={t("settings.name")}
            />
            <button disabled={!name.trim() || name.trim() === workspace.name}>{t("settings.rename")}</button>
          </form>
        ) : (
          <p>{workspace.name}</p>
        )}
      </section>

      <section className="panel">
        <div className="title-row">
          <h2 className="disp">{t("settings.members")}</h2>
          {manager && (
            <button onClick={() => setAddingMember(true)}>
              <Plus /> {t("common.add")}
            </button>
          )}
        </div>
        <ul className="list">
          {members.map((m) => (
            <li key={m.user_id}>
              <span>
                {m.username}
                {m.user_id === user?.id && <span className="muted"> {t("settings.you")}</span>}
              </span>
              {manager ? (
                <span className="row">
                  <select
                    value={m.role}
                    aria-label={t("settings.memberRole", { name: m.username })}
                    onChange={(e) => void act(() => api.setMemberRole(id, m.user_id, e.target.value as Role))}
                  >
                    <option value="manager">{t("role.manager")}</option>
                    <option value="viewer">{t("role.viewer")}</option>
                  </select>
                  <button className="secondary" onClick={() => void act(() => api.removeMember(id, m.user_id))}>
                    {t("common.remove")}
                  </button>
                </span>
              ) : (
                <span className="tag">{t(`role.${m.role}`)}</span>
              )}
            </li>
          ))}
        </ul>
        {addingMember && (
          <AddMemberDialog
            workspaceId={id}
            onDone={() => {
              setAddingMember(false);
              void loadMembers().catch(fail);
            }}
          />
        )}
      </section>

      <LetterboxdUsers workspace={workspace} />

      {/* Actions: stacked, collapsed-by-default blocks (docs/spec/ui.md) once action types exist. */}
      <section className="panel">
        <h2 className="disp">{t("actions.title")}</h2>
        <p className="muted">{t("actions.empty")}</p>
      </section>

      {manager && (
        <section className="panel danger-zone">
          <h2 className="disp">{t("settings.danger")}</h2>
          <div>
            <button className="danger" onClick={() => void remove()}>
              {t("settings.delete")}
            </button>
          </div>
        </section>
      )}
    </>
  );
}

/** Modal: add an app user to the workspace by username. */
function AddMemberDialog({ workspaceId, onDone }: { workspaceId: string; onDone: () => void }) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close(); // fires onClose, which hands control back
  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const [username, setUsername] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await api.addMember(workspaceId, username, role);
      close();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.requestFailed"));
      setBusy(false);
    }
  }

  return (
    <dialog
      ref={dialog}
      className="modal"
      onClose={onDone}
      onClick={(e) => e.target === dialog.current && close()} // backdrop click
    >
      <div className="title-row">
        <h1 className="disp">{t("settings.addMemberButton")}</h1>
        <button className="icon" aria-label={t("common.close")} onClick={close}>
          ✕
        </button>
      </div>
      <form onSubmit={submit}>
        <label>
          {t("settings.addMember")}
          <input value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus />
        </label>
        <label>
          {t("settings.role")}
          <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
            <option value="viewer">{t("role.viewerReadonly")}</option>
            <option value="manager">{t("role.manager")}</option>
          </select>
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button disabled={busy || !username.trim()}>{t("settings.addMemberButton")}</button>
      </form>
    </dialog>
  );
}
