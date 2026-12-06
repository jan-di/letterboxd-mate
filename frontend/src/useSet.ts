import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, type FilmSet } from "./api";
import { useI18n } from "./i18n";

/** Loads the set of the current route; unknown or inaccessible ones go back to the dashboard. */
export function useSet(id: string) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const [set, setSet] = useState<FilmSet | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .set(id)
      .then(setSet)
      .catch((e) => {
        if (e instanceof ApiError && e.status === 404) navigate("/", { replace: true });
        else setError(e instanceof ApiError ? e.message : t("set.loadError"));
      });
  }, [id, navigate, t]);

  return { set, setSet, error };
}
