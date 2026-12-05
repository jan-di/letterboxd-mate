import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, type Workspace } from "../api";
import LetterboxdUsers from "./LetterboxdUsers";
import WorkspaceSettings from "./WorkspaceSettings";

export default function WorkspacePage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [error, setError] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);

  useEffect(() => {
    api
      .workspace(id)
      .then(setWorkspace)
      .catch((e) => {
        if (e instanceof ApiError && e.status === 404) navigate("/", { replace: true });
        else setError(e instanceof ApiError ? e.message : "Could not load workspace");
      });
  }, [id, navigate]);

  if (!workspace) return error ? <p className="error">{error}</p> : <p className="muted">Loading…</p>;

  return (
    <main className="card wide">
      <p>
        <Link to="/">← Workspaces</Link>
      </p>
      <div className="title-row">
        <h1>{workspace.name}</h1>
        <button
          className="icon"
          title="Workspace settings"
          aria-label="Workspace settings"
          onClick={() => setSettingsOpen(true)}
        >
          ⚙
        </button>
      </div>
      <p className="muted">Your role: {workspace.role}</p>
      <LetterboxdUsers workspace={workspace} />
      <p className="muted">Actions and the feed will show up here.</p>

      {settingsOpen && (
        <WorkspaceSettings
          workspace={workspace}
          onChange={setWorkspace}
          onClose={() => setSettingsOpen(false)}
        />
      )}
    </main>
  );
}
