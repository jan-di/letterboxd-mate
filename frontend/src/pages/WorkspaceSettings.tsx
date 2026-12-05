import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, type Member, type Role, type Workspace } from "../api";
import { useAuth } from "../auth";

interface Props {
  workspace: Workspace;
  onChange: (w: Workspace) => void;
  onClose: () => void;
}

/** Modal with the workspace's own settings: name, members, deletion. */
export default function WorkspaceSettings({ workspace, onChange, onClose }: Props) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const dialog = useRef<HTMLDialogElement>(null);
  const id = workspace.id;
  const manager = workspace.role === "manager";

  const [name, setName] = useState(workspace.name);
  const [members, setMembers] = useState<Member[]>([]);
  const [username, setUsername] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [error, setError] = useState("");

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : "Request failed");

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const loadMembers = useCallback(() => api.members(id).then(setMembers), [id]);
  useEffect(() => {
    loadMembers().catch(fail);
  }, [loadMembers]);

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

  async function add(e: FormEvent) {
    e.preventDefault();
    await act(() => api.addMember(id, username, role));
    setUsername("");
  }

  async function remove() {
    if (!confirm(`Delete workspace "${workspace.name}" and everything in it?`)) return;
    try {
      await api.deleteWorkspace(id);
      navigate("/", { replace: true });
    } catch (e) {
      fail(e);
    }
  }

  return (
    <dialog
      ref={dialog}
      className="modal"
      onClose={onClose}
      onClick={(e) => e.target === dialog.current && dialog.current?.close()} // backdrop click
    >
      <div className="title-row">
        <h1>Workspace settings</h1>
        <button className="icon" aria-label="Close" onClick={() => dialog.current?.close()}>
          ✕
        </button>
      </div>

      <h2>Name</h2>
      {manager ? (
        <form className="inline" onSubmit={rename}>
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} required />
          <button disabled={!name.trim() || name.trim() === workspace.name}>Rename</button>
        </form>
      ) : (
        <p>{workspace.name}</p>
      )}

      <h2>Members</h2>
      <ul className="list">
        {members.map((m) => (
          <li key={m.user_id}>
            <span>
              {m.username}
              {m.user_id === user?.id && <span className="muted"> (you)</span>}
            </span>
            {manager ? (
              <span className="row">
                <select
                  value={m.role}
                  aria-label={`Role of ${m.username}`}
                  onChange={(e) =>
                    void act(() => api.setMemberRole(id, m.user_id, e.target.value as Role))
                  }
                >
                  <option value="manager">manager</option>
                  <option value="viewer">viewer</option>
                </select>
                <button
                  className="secondary"
                  onClick={() => void act(() => api.removeMember(id, m.user_id))}
                >
                  Remove
                </button>
              </span>
            ) : (
              <span className="muted">{m.role}</span>
            )}
          </li>
        ))}
      </ul>

      {manager && (
        <form onSubmit={add}>
          <label>
            Add member by username
            <input value={username} onChange={(e) => setUsername(e.target.value)} required />
          </label>
          <label>
            Role
            <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
              <option value="viewer">viewer (read-only)</option>
              <option value="manager">manager</option>
            </select>
          </label>
          <button disabled={!username.trim()}>Add member</button>
        </form>
      )}

      {error && <p className="error">{error}</p>}

      {manager && (
        <>
          <h2>Danger zone</h2>
          <button className="danger" onClick={() => void remove()}>
            Delete workspace
          </button>
        </>
      )}
    </dialog>
  );
}
