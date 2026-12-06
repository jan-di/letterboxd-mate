import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, type Member, type Role, type FilmSet } from "../api";
import { useAuth } from "../auth";
import { DirtyProvider, useDirtySection } from "../components/Dirty";
import { Back, Plus } from "../components/icons";
import { useBackdropClose } from "../components/useBackdropClose";
import { useI18n } from "../i18n";
import { useSet } from "../useSet";
import Actions from "./Actions";
import Channels from "./Channels";
import LetterboxdUsers from "./LetterboxdUsers";

/** Set settings: general, Letterboxd users, actions, channels, members. Viewers see it read-only. */
export default function SetSettings() {
  const { id = "" } = useParams();
  const { t } = useI18n();
  const { set, setSet, error } = useSet(id);

  if (!set) return error ? <p className="error">{error}</p> : <p className="muted">{t("common.loading")}</p>;
  return (
    <DirtyProvider>
      <Settings set={set} onChange={setSet} />
    </DirtyProvider>
  );
}

function Settings({ set, onChange }: { set: FilmSet; onChange: (w: FilmSet) => void }) {
  const { user } = useAuth();
  const { t } = useI18n();
  const navigate = useNavigate();
  const id = set.id;
  const manager = set.role === "manager";

  const [name, setName] = useState(set.name);
  const [usersVersion, setUsersVersion] = useState(0); // bumped when the Letterboxd users change
  const [members, setMembers] = useState<Member[]>([]);
  const [roleDraft, setRoleDraft] = useState<Record<string, Role>>({}); // user id -> changed role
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

  // Forget role drafts for members who are gone or whose role now equals the draft.
  useEffect(() => {
    setRoleDraft((d) => {
      const kept = Object.entries(d).filter(([uid, role]) => members.some((m) => m.user_id === uid && m.role !== role));
      return kept.length === Object.keys(d).length ? d : Object.fromEntries(kept);
    });
  }, [members]);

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

  const renamed = name.trim() !== set.name;
  useDirtySection("general", {
    dirty: manager && renamed,
    reset: () => setName(set.name),
    save: async () => {
      const ws = await api.renameSet(id, name);
      onChange(ws);
      setName(ws.name);
    },
  });

  useDirtySection("members", {
    dirty: Object.keys(roleDraft).length > 0,
    reset: () => setRoleDraft({}),
    save: async () => {
      const failed: Record<string, Role> = {};
      let message = "";
      for (const [uid, role] of Object.entries(roleDraft)) {
        try {
          await api.setMemberRole(id, uid, role);
        } catch (e) {
          if (e instanceof ApiError && e.status === 404) {
            navigate("/", { replace: true }); // we lost access (e.g. demoted ourselves out)
            return;
          }
          failed[uid] = role;
          message ||= e instanceof ApiError ? e.message : t("common.requestFailed");
        }
      }
      setRoleDraft(failed);
      await loadMembers();
      if (message) throw new Error(message);
    },
  });

  async function remove() {
    if (!confirm(t("settings.deleteConfirm", { name: set.name }))) return;
    try {
      await api.deleteSet(id);
      navigate("/", { replace: true });
    } catch (e) {
      fail(e);
    }
  }

  return (
    <>
      <Link to={`/sets/${id}`} className="back">
        <Back /> {set.name}
      </Link>
      <div className="page-title">
        <h1 className="disp">{t("settings.title")}</h1>
        <span className="tag">{t(`role.${set.role}`)}</span>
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
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={80}
            required
            aria-label={t("settings.name")}
          />
        ) : (
          <p>{set.name}</p>
        )}
      </section>

      <LetterboxdUsers set={set} onChange={() => setUsersVersion((v) => v + 1)} />

      <Actions set={set} usersVersion={usersVersion} />

      <Channels set={set} usersVersion={usersVersion} />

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
                    value={roleDraft[m.user_id] ?? m.role}
                    aria-label={t("settings.memberRole", { name: m.username })}
                    onChange={(e) => {
                      const role = e.target.value as Role;
                      setRoleDraft((d) => {
                        const { [m.user_id]: _, ...rest } = d;
                        return role === m.role ? rest : { ...rest, [m.user_id]: role };
                      });
                    }}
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
            setId={id}
            onDone={() => {
              setAddingMember(false);
              void loadMembers().catch(fail);
            }}
          />
        )}
      </section>

      {manager && (
        <section className="panel danger-zone">
          <h2 className="disp">{t("settings.danger")}</h2>
          <div className="end">
            <button className="danger" onClick={() => void remove()}>
              {t("settings.delete")}
            </button>
          </div>
        </section>
      )}
    </>
  );
}

/** Modal: add an app user to the set by username. */
function AddMemberDialog({ setId, onDone }: { setId: string; onDone: () => void }) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close(); // fires onClose, which hands control back
  const backdrop = useBackdropClose(dialog, close);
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
      await api.addMember(setId, username, role);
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
      {...backdrop}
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
