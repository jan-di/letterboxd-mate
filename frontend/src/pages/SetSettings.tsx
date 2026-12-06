import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, type Member, type Role, type FilmSet } from "../api";
import { useAuth } from "../auth";
import { useConfirm } from "../components/Confirm";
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
  const confirm = useConfirm();
  const { user } = useAuth();
  const { t } = useI18n();
  const navigate = useNavigate();
  const id = set.id;
  const manager = set.role === "manager";

  const [name, setName] = useState(set.name);
  const [usersVersion, setUsersVersion] = useState(0); // bumped when the Letterboxd users change
  const [members, setMembers] = useState<Member[]>([]);
  const [roleDraft, setRoleDraft] = useState<Record<string, Role>>({}); // user id -> changed role
  const [removedIds, setRemovedIds] = useState<Set<string>>(new Set()); // marked for removal
  const [addedMembers, setAddedMembers] = useState<NewMember[]>([]); // not added yet
  const [addingMember, setAddingMember] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(""); // outcome of an immediate action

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

  // The Set must keep a Manager (docs/spec/set.md): checked on the draft, so Save waits.
  const managersLeft =
    members.filter((m) => !removedIds.has(m.user_id) && (roleDraft[m.user_id] ?? m.role) === "manager").length +
    addedMembers.filter((m) => m.role === "manager").length;
  const membersDirty = Object.keys(roleDraft).length > 0 || removedIds.size > 0 || addedMembers.length > 0;

  useDirtySection("members", {
    dirty: membersDirty,
    issues: membersDirty && managersLeft === 0 ? [t("settings.noManager")] : [],
    reset: () => {
      setRoleDraft({});
      setRemovedIds(new Set());
      setAddedMembers([]);
    },
    save: async () => {
      const failedAdds: NewMember[] = [];
      const failedRoles: Record<string, Role> = {};
      const failedRemoves = new Set<string>();
      let message = "";
      const note = (e: unknown) => {
        message ||= e instanceof ApiError ? e.message : t("common.requestFailed");
      };
      const self = user?.id;
      // Order keeps a Manager at all times: add and promote first, demote and remove later,
      // and ourselves last (afterwards we may lose access).
      const selfLast = <T,>(items: T[], idOf: (x: T) => string) =>
        [...items].sort((a, b) => Number(idOf(a) === self) - Number(idOf(b) === self));
      const roles = Object.entries(roleDraft).filter(([uid]) => !removedIds.has(uid));
      const steps: { uid: string; run: () => Promise<unknown>; failed: () => void }[] = [
        ...roles
          .filter(([, role]) => role === "manager")
          .map(([uid, role]) => ({
            uid,
            run: () => api.setMemberRole(id, uid, role),
            failed: () => (failedRoles[uid] = role),
          })),
        ...selfLast(
          roles.filter(([, role]) => role !== "manager"),
          ([uid]) => uid,
        ).map(([uid, role]) => ({
          uid,
          run: () => api.setMemberRole(id, uid, role),
          failed: () => (failedRoles[uid] = role),
        })),
        ...selfLast([...removedIds], (uid) => uid).map((uid) => ({
          uid,
          run: () => api.removeMember(id, uid),
          failed: () => failedRemoves.add(uid),
        })),
      ];
      for (const m of addedMembers) {
        try {
          await api.addMember(id, m.username, m.role);
        } catch (e) {
          failedAdds.push(m);
          note(e);
        }
      }
      for (const step of steps) {
        try {
          await step.run();
        } catch (e) {
          if (step.uid === self && e instanceof ApiError && e.status === 404) {
            navigate("/", { replace: true }); // we lost access (e.g. demoted ourselves out)
            return;
          }
          step.failed();
          note(e);
        }
      }
      setAddedMembers(failedAdds);
      setRoleDraft(failedRoles);
      setRemovedIds(failedRemoves);
      await loadMembers();
      if (message) throw new Error(message);
    },
  });

  async function removeTestMessages() {
    if (!(await confirm({ message: t("settings.deleteTestsConfirm"), confirmLabel: t("common.remove"), danger: true }))) return;
    setNotice("");
    try {
      await api.deleteTestMessages(id);
      setNotice(t("settings.deleteTestsDone"));
    } catch (e) {
      fail(e);
    }
  }

  async function remove() {
    if (!(await confirm({ message: t("settings.deleteConfirm", { name: set.name }), confirmLabel: t("common.delete"), danger: true }))) return;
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
          {members.map((m) => {
            const gone = removedIds.has(m.user_id);
            return (
              <li key={m.user_id} className={gone ? "off" : undefined}>
                <span className="row">
                  <span>
                    {m.username}
                    {m.user_id === user?.id && <span className="muted"> {t("settings.you")}</span>}
                  </span>
                </span>
                {gone && <span className="tag state">{t("settings.removed")}</span>}
                {manager ? (
                  <span className="row">
                    {gone ? (
                      <button
                        className="secondary"
                        onClick={() =>
                          setRemovedIds((s) => {
                            const next = new Set(s);
                            next.delete(m.user_id);
                            return next;
                          })
                        }
                      >
                        {t("settings.undo")}
                      </button>
                    ) : (
                      <>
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
                        <button className="secondary" onClick={() => setRemovedIds((s) => new Set(s).add(m.user_id))}>
                          {t("common.remove")}
                        </button>
                      </>
                    )}
                  </span>
                ) : (
                  <span className="tag">{t(`role.${m.role}`)}</span>
                )}
              </li>
            );
          })}
          {addedMembers.map((m) => (
            <li key={m.username}>
              <span>{m.username}</span>
              <span className="tag state">{t("settings.new")}</span>
              <span className="row">
                <select
                  value={m.role}
                  aria-label={t("settings.memberRole", { name: m.username })}
                  onChange={(e) =>
                    setAddedMembers((l) =>
                      l.map((x) => (x.username === m.username ? { ...x, role: e.target.value as Role } : x)),
                    )
                  }
                >
                  <option value="manager">{t("role.manager")}</option>
                  <option value="viewer">{t("role.viewer")}</option>
                </select>
                <button
                  className="secondary"
                  onClick={() => setAddedMembers((l) => l.filter((x) => x.username !== m.username))}
                >
                  {t("common.remove")}
                </button>
              </span>
            </li>
          ))}
        </ul>
        {addingMember && (
          <AddMemberDialog
            taken={[...members.map((m) => m.username), ...addedMembers.map((m) => m.username)]}
            onAdd={(m) => setAddedMembers((l) => [...l, m])}
            onDone={() => setAddingMember(false)}
          />
        )}
      </section>

      {manager && (
        <section className="panel danger-zone">
          <h2 className="disp">{t("settings.danger")}</h2>
          {notice && (
            <p className="muted" role="status">
              {notice}
            </p>
          )}
          <div className="end">
            <button className="danger" onClick={() => void removeTestMessages()}>
              {t("settings.deleteTests")}
            </button>
            <button className="danger" onClick={() => void remove()}>
              {t("settings.delete")}
            </button>
          </div>
        </section>
      )}
    </>
  );
}

interface NewMember {
  username: string;
  role: Role;
}

/** Modal: add an app user to the draft by username (checked against the app when saving). */
function AddMemberDialog({
  taken,
  onAdd,
  onDone,
}: {
  taken: string[];
  onAdd: (m: NewMember) => void;
  onDone: () => void;
}) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close(); // fires onClose, which hands control back
  const backdrop = useBackdropClose(dialog, close);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const [username, setUsername] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [error, setError] = useState("");

  function submit(e: FormEvent) {
    e.preventDefault();
    const name = username.trim();
    if (taken.some((x) => x.toLowerCase() === name.toLowerCase())) {
      setError(t("settings.alreadyMember", { name }));
      return;
    }
    onAdd({ username: name, role });
    close();
  }

  return (
    <dialog ref={dialog} className="modal" onClose={onDone} {...backdrop}>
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
        <button disabled={!username.trim()}>{t("settings.addMemberButton")}</button>
      </form>
    </dialog>
  );
}
