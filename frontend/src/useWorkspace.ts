import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, type Workspace } from "./api";
import { useI18n } from "./i18n";

/** Loads the workspace of the current route; unknown or inaccessible ones go back to the dashboard. */
export function useWorkspace(id: string) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .workspace(id)
      .then(setWorkspace)
      .catch((e) => {
        if (e instanceof ApiError && e.status === 404) navigate("/", { replace: true });
        else setError(e instanceof ApiError ? e.message : t("workspace.loadError"));
      });
  }, [id, navigate, t]);

  return { workspace, setWorkspace, error };
}
