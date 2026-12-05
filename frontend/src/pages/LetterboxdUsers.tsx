import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type LetterboxdUser, type Workspace } from "../api";
import { Plus } from "../components/icons";
import { useBackdropClose } from "../components/useBackdropClose";
import { useI18n } from "../i18n";

export function Avatar({ user }: { user: LetterboxdUser }) {
  return user.avatar_url ? (
    <img className="avatar" src={user.avatar_url} alt="" loading="lazy" referrerPolicy="no-referrer" />
  ) : (
    <span className="avatar placeholder" aria-hidden>
      {user.username[0]?.toUpperCase()}
    </span>
  );
}

/** Overlapping profile pictures: the first `max` users and, if there are more, a "+N" circle. */
export function AvatarStack({ users, max = 3 }: { users: LetterboxdUser[]; max?: number }) {
  const shown = users.slice(0, max);
  const more = users.length - shown.length;
  return (
    <span className="avatar-stack" title={users.map((u) => u.display_name).join(", ")}>
      {shown.map((u) => (
        <Avatar key={u.id} user={u} />
      ))}
      {more > 0 && <span className="avatar placeholder more">+{more}</span>}
      {users.length === 0 && <span className="avatar placeholder more">0</span>}
    </span>
  );
}

function UserLabel({ user }: { user: LetterboxdUser }) {
  return (
    <span className="row">
      <Avatar user={user} />
      <span>
        {user.display_name}
        <span className="muted"> @{user.username}</span>
      </span>
    </span>
  );
}

/** The workspace's Letterboxd users, plus (for managers) the assistant to add one. */
export default function LetterboxdUsers({
  workspace,
  onChange,
}: {
  workspace: Workspace;
  onChange?: () => void; // after a user was added or removed
}) {
  const { t } = useI18n();
  const id = workspace.id;
  const manager = workspace.role === "manager";
  const [users, setUsers] = useState<LetterboxdUser[]>([]);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : t("common.requestFailed"));
  const load = useCallback(() => api.letterboxdUsers(id).then(setUsers), [id]);
  useEffect(() => {
    load().catch(fail);
  }, [load]);

  async function remove(u: LetterboxdUser) {
    if (!confirm(t("lb.removeConfirm", { name: u.display_name, username: u.username }))) return;
    setError("");
    try {
      await api.removeLetterboxdUser(id, u.id);
      await load();
      onChange?.();
    } catch (e) {
      fail(e);
    }
  }

  return (
    <section className="panel">
      <div className="title-row">
        <h2 className="disp">{t("lb.title")}</h2>
        {manager && !adding && (
          <button onClick={() => setAdding(true)}>
            <Plus /> {t("common.add")}
          </button>
        )}
      </div>
      {users.length === 0 && <p className="muted">{t("lb.none")}</p>}
      <ul className="list">
        {users.map((u) => (
          <li key={u.id}>
            <UserLabel user={u} />
            {manager && (
              <button className="secondary" onClick={() => void remove(u)}>
                {t("common.remove")}
              </button>
            )}
          </li>
        ))}
      </ul>
      {error && <p className="error">{error}</p>}
      {adding && (
        <AddAssistant
          workspaceId={id}
          existing={new Set(users.map((u) => u.id))}
          onDone={() => {
            setAdding(false);
            void load()
              .then(() => onChange?.())
              .catch(fail);
          }}
        />
      )}
    </section>
  );
}

/** Modal: two ways to pick a user (link or name search); the pick is confirmed before adding. */
function AddAssistant({
  workspaceId,
  existing,
  onDone,
}: {
  workspaceId: string;
  existing: Set<string>;
  onDone: () => void;
}) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close(); // fires onClose, which hands control back
  const backdrop = useBackdropClose(dialog, close);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const [input, setInput] = useState("");
  const [results, setResults] = useState<LetterboxdUser[] | null>(null);
  const [picked, setPicked] = useState<LetterboxdUser | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : t("common.requestFailed"));

  // One field for both: links are resolved on submit, anything else is searched as you type.
  const isLink = /^(https?:\/\/|(www\.)?(boxd\.it|letterboxd\.com)\/)/i.test(input.trim());

  // Search as you type (debounced); stale responses are ignored.
  useEffect(() => {
    if (isLink || input.trim().length < 2) {
      setResults(null);
      return;
    }
    let current = true;
    const timer = setTimeout(() => {
      setError("");
      api
        .searchLetterboxdUsers(workspaceId, input.trim())
        .then((r) => current && setResults(r))
        .catch((e) => current && fail(e));
    }, 300);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [isLink, input, workspaceId]);

  async function resolve(e: FormEvent) {
    e.preventDefault();
    if (!isLink) return;
    setError("");
    setBusy(true);
    try {
      setPicked(await api.resolveLetterboxdUser(workspaceId, input.trim()));
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    if (!picked) return;
    setError("");
    setBusy(true);
    try {
      await api.addLetterboxdUser(workspaceId, picked.id);
      close();
    } catch (err) {
      fail(err);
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
        <h1 className="disp">{t("lb.assistantTitle")}</h1>
        <button className="icon" aria-label={t("common.close")} onClick={close}>
          ✕
        </button>
      </div>

      {picked ? (
        <div className="assistant">
          <p>{t("lb.confirmAdd")}</p>
          <UserLabel user={picked} />
          {existing.has(picked.id) && <p className="muted">{t("lb.already")}</p>}
          {error && <p className="error">{error}</p>}
          <div className="row">
            <button disabled={busy || existing.has(picked.id)} onClick={() => void confirm()}>
              {t("common.add")}
            </button>
            <button className="secondary" onClick={() => setPicked(null)}>
              {t("lb.back")}
            </button>
          </div>
        </div>
      ) : (
        <div className="assistant">
          <form className="inline" onSubmit={resolve}>
            <input
              autoFocus
              placeholder={t("lb.placeholder")}
              aria-label={t("lb.placeholder")}
              value={input}
              onChange={(e) => setInput(e.target.value)}
            />
            {isLink && <button disabled={busy}>{t("lb.find")}</button>}
          </form>
          {results?.length === 0 && <p className="muted">{t("lb.noResults")}</p>}
          <ul className="list">
            {results?.map((u) => (
              <li key={u.id}>
                <UserLabel user={u} />
                <button className="secondary" onClick={() => setPicked(u)}>
                  {t("lb.select")}
                </button>
              </li>
            ))}
          </ul>
          {error && <p className="error">{error}</p>}
        </div>
      )}
    </dialog>
  );
}
