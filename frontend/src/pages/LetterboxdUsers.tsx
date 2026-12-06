import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type LetterboxdUser, type FilmSet } from "../api";
import { useDirtySection } from "../components/Dirty";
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

/** The set's Letterboxd users, plus (for managers) the assistant to add one. Adding and removing
 * only change a draft; the changes are persisted with the save bar (docs/spec/ui.md). */
export default function LetterboxdUsers({
  set,
  onChange,
}: {
  set: FilmSet;
  onChange?: () => void; // after users were added or removed
}) {
  const { t } = useI18n();
  const id = set.id;
  const manager = set.role === "manager";
  const [users, setUsers] = useState<LetterboxdUser[]>([]);
  const [added, setAdded] = useState<LetterboxdUser[]>([]); // picked, not saved yet
  const [removed, setRemoved] = useState<Set<string>>(new Set()); // marked for removal, not saved yet
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : t("common.requestFailed"));
  const load = useCallback(() => api.letterboxdUsers(id).then(setUsers), [id]);
  useEffect(() => {
    load().catch(fail);
  }, [load]);

  useDirtySection("letterboxd-users", {
    dirty: added.length > 0 || removed.size > 0,
    order: 10, // after actions and channels: removing a user also changes their selections
    reset: () => {
      setAdded([]);
      setRemoved(new Set());
    },
    save: async () => {
      const failedAdds: LetterboxdUser[] = [];
      const failedRemoves = new Set<string>();
      let message = "";
      const note = (e: unknown) => {
        message ||= e instanceof ApiError ? e.message : t("common.requestFailed");
      };
      for (const uid of removed) {
        try {
          await api.removeLetterboxdUser(id, uid);
        } catch (e) {
          failedRemoves.add(uid);
          note(e);
        }
      }
      for (const u of added) {
        try {
          await api.addLetterboxdUser(id, u.id);
        } catch (e) {
          failedAdds.push(u);
          note(e);
        }
      }
      setAdded(failedAdds);
      setRemoved(failedRemoves);
      await load();
      onChange?.();
      if (message) throw new Error(message);
    },
  });

  function remove(u: LetterboxdUser) {
    if (added.some((x) => x.id === u.id)) setAdded((l) => l.filter((x) => x.id !== u.id));
    else setRemoved((s) => new Set(s).add(u.id));
  }
  const undoRemove = (uid: string) =>
    setRemoved((s) => {
      const next = new Set(s);
      next.delete(uid);
      return next;
    });
  function pick(u: LetterboxdUser) {
    if (removed.has(u.id)) undoRemove(u.id);
    else setAdded((l) => [...l, u]);
  }

  const shown = [
    ...users.map((u) => ({ user: u, isNew: false })),
    ...added.filter((u) => !users.some((x) => x.id === u.id)).map((u) => ({ user: u, isNew: true })),
  ];
  const present = new Set(shown.filter((x) => !removed.has(x.user.id)).map((x) => x.user.id));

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
      {shown.length === 0 && <p className="muted">{t("lb.none")}</p>}
      <ul className="list">
        {shown.map(({ user: u, isNew }) => {
          const gone = removed.has(u.id);
          return (
            <li key={u.id} className={gone ? "off" : undefined}>
              <UserLabel user={u} />
              {isNew && <span className="tag state">{t("lb.new")}</span>}
              {gone && <span className="tag state">{t("lb.removed")}</span>}
              {manager &&
                (gone ? (
                  <button className="secondary" onClick={() => undoRemove(u.id)}>
                    {t("lb.undo")}
                  </button>
                ) : (
                  <button className="secondary" onClick={() => remove(u)}>
                    {t("common.remove")}
                  </button>
                ))}
            </li>
          );
        })}
      </ul>
      {error && <p className="error">{error}</p>}
      {adding && <AddAssistant setId={id} existing={present} onPick={pick} onDone={() => setAdding(false)} />}
    </section>
  );
}

/** Modal: two ways to pick a user (link or name search); the pick is confirmed before adding. */
function AddAssistant({
  setId,
  existing,
  onPick,
  onDone,
}: {
  setId: string;
  existing: Set<string>;
  onPick: (u: LetterboxdUser) => void; // the user was confirmed: add it to the draft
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
        .searchLetterboxdUsers(setId, input.trim())
        .then((r) => current && setResults(r))
        .catch((e) => current && fail(e));
    }, 300);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [isLink, input, setId]);

  async function resolve(e: FormEvent) {
    e.preventDefault();
    if (!isLink) return;
    setError("");
    setBusy(true);
    try {
      setPicked(await api.resolveLetterboxdUser(setId, input.trim()));
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  function confirm() {
    if (!picked) return;
    onPick(picked);
    close();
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
            <button disabled={existing.has(picked.id)} onClick={confirm}>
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
