import { useEffect, useRef, useState } from "react";
import { api, ApiError, type Cinema } from "../api";
import { useI18n } from "../i18n";
import { useBackdropClose } from "../components/useBackdropClose";
import { CinemaLabel } from "./Actions";

const RADII = [15, 25, 50, 100]; // Kinoheld's minimum is 15 km
const MIN_CHARS = 2;

type Origin = { name: string; latitude: number; longitude: number };

/**
 * Modal with one search field. Results: cinemas whose name matches, then cinemas near the
 * first place that matches the text (city or postcode), or near the browser's location.
 * Picking a cinema creates an action for it (`onAdd`); the modal stays open so several can be
 * created, and `selected` marks the cinemas that already have an action.
 */
export default function CinemaSelector({
  workspaceId,
  selected,
  onAdd,
  onClose,
}: {
  workspaceId: string;
  selected: Set<string>;
  onAdd: (c: Cinema) => Promise<string>; // an error message, or "" if the action was created
  onClose: () => void;
}) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close(); // fires onClose, which hands control back
  const backdrop = useBackdropClose(dialog, close);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const [q, setQ] = useState("");
  const [here, setHere] = useState<Origin | null>(null); // the browser's location, if used
  const [radius, setRadius] = useState(RADII[0]);
  const [locating, setLocating] = useState(false);
  const [byName, setByName] = useState<Cinema[]>([]);
  const [nearby, setNearby] = useState<{ place: string; cinemas: Cinema[] } | null>(null);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState("");

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : t("common.requestFailed"));
  const text = q.trim();
  const searchable = text.length >= MIN_CHARS || here !== null;

  // Search as you type (debounced); stale responses are ignored.
  useEffect(() => {
    if (!searchable) {
      setByName([]);
      setNearby(null);
      setSearching(false);
      return;
    }
    let current = true;
    setSearching(true);
    const timer = setTimeout(async () => {
      setError("");
      const named = text.length >= MIN_CHARS ? text : "";
      const nameSearch = named
        ? api.searchCinemas(workspaceId, { q: named })
        : Promise.resolve([] as Cinema[]);
      const nearSearch = (async () => {
        let origin: Origin | null = here;
        if (!origin && named) {
          const place = (await api.searchPlaces(workspaceId, named))[0];
          if (place) origin = place;
        }
        if (!origin) return null;
        const cinemas = await api.searchCinemas(workspaceId, { place: origin, radiusKm: radius });
        return { place: origin.name, cinemas };
      })();
      const [a, b] = await Promise.allSettled([nameSearch, nearSearch]);
      if (!current) return;
      setByName(a.status === "fulfilled" ? a.value : []);
      setNearby(b.status === "fulfilled" ? b.value : null);
      const failure = a.status === "rejected" ? a.reason : b.status === "rejected" ? b.reason : null;
      if (failure) fail(failure);
      setSearching(false);
    }, 300);
    return () => {
      current = false;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId, text, here, radius, searchable]);

  function useMyLocation() {
    setError("");
    if (!navigator.geolocation) {
      setError(t("cinemas.locationFailed"));
      return;
    }
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        setHere({ name: t("cinemas.myLocation"), latitude: pos.coords.latitude, longitude: pos.coords.longitude });
      },
      () => {
        setLocating(false);
        setError(t("cinemas.locationFailed"));
      },
      { timeout: 10000 },
    );
  }

  // A cinema that matched by name is not listed a second time among the nearby ones.
  const nameIds = new Set(byName.map((c) => c.id));
  const near = nearby?.cinemas.filter((c) => !nameIds.has(c.id)) ?? [];

  const row = (c: Cinema) => (
    <li key={c.id}>
      <CinemaLabel cinema={c} />
      {selected.has(c.id) ? (
        <span className="tag">{t("cinemas.added")}</span>
      ) : (
        <button onClick={() => void onAdd(c).then(setError)}>{t("common.add")}</button>
      )}
    </li>
  );

  return (
    <dialog
      ref={dialog}
      className="modal"
      onClose={onClose}
      {...backdrop}
    >
      <div className="title-row">
        <h1 className="disp">{t("cinemas.selectorTitle")}</h1>
        <button className="icon" aria-label={t("common.close")} onClick={close}>
          ✕
        </button>
      </div>

      <div className="assistant">
        <div className="inline">
          <input
            autoFocus
            value={q}
            maxLength={100}
            placeholder={t("cinemas.searchPlaceholder")}
            aria-label={t("cinemas.searchPlaceholder")}
            onChange={(e) => setQ(e.target.value)}
          />
          <button className="secondary" disabled={locating || here !== null} onClick={useMyLocation}>
            {locating ? t("cinemas.locating") : t("cinemas.useLocation")}
          </button>
        </div>
        {!searchable && <p className="muted">{t("cinemas.hint")}</p>}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {searching && <p className="muted">{t("cinemas.searching")}</p>}
        {searchable && !searching && byName.length === 0 && near.length === 0 && !error && (
          <p className="muted">{t("cinemas.noResults")}</p>
        )}

        <div className="results">
          {byName.length > 0 && (
            <>
              <h2 className="label">{t("cinemas.sectionName")}</h2>
              <ul className="list">{byName.map(row)}</ul>
            </>
          )}
          {nearby && (
            <>
              <div className="title-row section-head">
                <h2 className="label">{t("cinemas.sectionNear", { place: nearby.place })}</h2>
                <span className="row">
                  <select
                    value={radius}
                    aria-label={t("cinemas.radius")}
                    onChange={(e) => setRadius(Number(e.target.value))}
                  >
                    {RADII.map((km) => (
                      <option key={km} value={km}>
                        {t("cinemas.km", { km })}
                      </option>
                    ))}
                  </select>
                  {here && (
                    <button className="secondary" onClick={() => setHere(null)}>
                      {t("cinemas.clearLocation")}
                    </button>
                  )}
                </span>
              </div>
              {near.length > 0 ? (
                <ul className="list">{near.map(row)}</ul>
              ) : (
                <p className="muted">{t("cinemas.noResults")}</p>
              )}
            </>
          )}
        </div>
        <div>
          <button className="secondary" onClick={close}>
            {t("cinemas.done")}
          </button>
        </div>
      </div>
    </dialog>
  );
}
