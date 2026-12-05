import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, type Workspace } from "../api";
import { useAuth } from "../auth";

export default function Home() {
  const { user, logout } = useAuth();
  const [workspaces, setWorkspaces] = useState<Workspace[] | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .workspaces()
      .then(setWorkspaces)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load workspaces"));
  }, []);

  async function create(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const ws = await api.createWorkspace(name);
      setWorkspaces((list) => [...(list ?? []), ws]);
      setName("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create workspace");
    }
  }

  return (
    <main className="card wide">
      <h1>Hello, {user?.username}</h1>
      <h2>Workspaces</h2>
      {workspaces === null ? (
        <p className="muted">Loading…</p>
      ) : workspaces.length === 0 ? (
        <p className="muted">You are not part of any workspace yet. Create one below.</p>
      ) : (
        <ul className="list">
          {workspaces.map((w) => (
            <li key={w.id}>
              <Link to={`/workspaces/${w.id}`}>{w.name}</Link>
              <span className="muted">{w.role}</span>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={create}>
        <label>
          New workspace
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} required />
        </label>
        <button disabled={!name.trim()}>Create workspace</button>
      </form>
      {error && <p className="error">{error}</p>}
      <p>
        <button className="secondary" onClick={() => void logout()}>
          Log out
        </button>
      </p>
    </main>
  );
}
