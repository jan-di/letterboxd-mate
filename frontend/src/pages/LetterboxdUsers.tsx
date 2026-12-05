import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type LetterboxdUser, type Workspace } from "../api";

function Avatar({ user }: { user: LetterboxdUser }) {
  return user.avatar_url ? (
    <img className="avatar" src={user.avatar_url} alt="" loading="lazy" referrerPolicy="no-referrer" />
  ) : (
    <span className="avatar placeholder" aria-hidden>
      {user.username[0]?.toUpperCase()}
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
export default function LetterboxdUsers({ workspace }: { workspace: Workspace }) {
  const id = workspace.id;
  const manager = workspace.role === "manager";
  const [users, setUsers] = useState<LetterboxdUser[]>([]);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : "Request failed");
  const load = useCallback(() => api.letterboxdUsers(id).then(setUsers), [id]);
  useEffect(() => {
    load().catch(fail);
  }, [load]);

  async function remove(u: LetterboxdUser) {
    if (!confirm(`Remove ${u.display_name} (@${u.username}) from this workspace?`)) return;
    setError("");
    try {
      await api.removeLetterboxdUser(id, u.id);
      await load();
    } catch (e) {
      fail(e);
    }
  }

  return (
    <section>
      <div className="title-row">
        <h2>Letterboxd users</h2>
        {manager && !adding && <button onClick={() => setAdding(true)}>Add</button>}
      </div>
      {users.length === 0 && <p className="muted">No Letterboxd users yet.</p>}
      <ul className="list">
        {users.map((u) => (
          <li key={u.id}>
            <UserLabel user={u} />
            {manager && (
              <button className="secondary" onClick={() => void remove(u)}>
                Remove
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
            void load().catch(fail);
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
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close(); // fires onClose, which hands control back
  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const [input, setInput] = useState("");
  const [results, setResults] = useState<LetterboxdUser[] | null>(null);
  const [picked, setPicked] = useState<LetterboxdUser | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : "Request failed");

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
      onClick={(e) => e.target === dialog.current && close()} // backdrop click
    >
      <div className="title-row">
        <h1>Add Letterboxd user</h1>
        <button className="icon" aria-label="Close" onClick={close}>
          ✕
        </button>
      </div>

      {picked ? (
        <div className="assistant">
          <p>Add this Letterboxd user?</p>
          <UserLabel user={picked} />
          {existing.has(picked.id) && <p className="muted">Already in this workspace.</p>}
          {error && <p className="error">{error}</p>}
          <div className="row">
            <button disabled={busy || existing.has(picked.id)} onClick={() => void confirm()}>
              Add
            </button>
            <button className="secondary" onClick={() => setPicked(null)}>
              Back
            </button>
          </div>
        </div>
      ) : (
        <div className="assistant">
          <form className="inline" onSubmit={resolve}>
            <input
              autoFocus
              placeholder="Name, or a link like boxd.it/3LcTz"
              value={input}
              onChange={(e) => setInput(e.target.value)}
            />
            {isLink && <button disabled={busy}>Find</button>}
          </form>
          {results?.length === 0 && <p className="muted">No users found.</p>}
          <ul className="list">
            {results?.map((u) => (
              <li key={u.id}>
                <UserLabel user={u} />
                <button className="secondary" onClick={() => setPicked(u)}>
                  Select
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
