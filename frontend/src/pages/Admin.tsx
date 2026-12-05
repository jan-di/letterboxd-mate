import { useEffect, useState } from "react";
import {
  api,
  ApiError,
  type CacheKind,
  type CachedCinema,
  type CachedLetterboxdList,
  type CachedLetterboxdUser,
} from "../api";
import { useI18n } from "../i18n";
import { CinemaPicture } from "./Actions";

const PAGE = 50;

/** Read-only browser for the cached Letterboxd member profiles. */
function LetterboxdUsersCache() {
  const { t, formatDateTime } = useI18n();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState(""); // debounced q
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{ total: number; items: CachedLetterboxdUser[] } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(q);
      setOffset(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);

  useEffect(() => {
    let current = true;
    api
      .adminCachedLetterboxdUsers(query, PAGE, offset)
      .then((d) => current && (setData(d), setError("")))
      .catch((e) => current && setError(e instanceof ApiError ? e.message : t("common.requestFailed")));
    return () => {
      current = false;
    };
  }, [query, offset, t]);

  return (
    <>
      <label>
        {t("admin.search")}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t("admin.searchPlaceholder")}
          maxLength={100}
        />
      </label>
      {error && <p className="error">{error}</p>}
      {data === null ? (
        <p className="muted">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <p className="muted">{t("admin.noEntries")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("admin.colUser")}</th>
                <th>{t("admin.colId")}</th>
                <th>{t("admin.colFetched")}</th>
                <th>{t("admin.colWorkspaces")}</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((u) => (
                <tr key={u.id}>
                  <td>
                    {u.display_name}
                    <span className="muted"> @{u.username}</span>
                  </td>
                  <td>
                    <code>{u.id}</code>
                  </td>
                  <td>
                    {formatDateTime(u.fetched_at)}
                    {u.stale && <span className="muted"> {t("admin.stale")}</span>}
                  </td>
                  <td>{u.workspace_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.total > PAGE && (
        <p className="row">
          <button className="secondary" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
            {t("admin.prev")}
          </button>
          <span className="muted">
            {t("admin.range", { from: offset + 1, to: Math.min(offset + PAGE, data.total), total: data.total })}
          </span>
          <button
            className="secondary"
            disabled={offset + PAGE >= data.total}
            onClick={() => setOffset(offset + PAGE)}
          >
            {t("admin.next")}
          </button>
        </p>
      )}
    </>
  );
}

/** Read-only browser for the cached Kinoheld cinemas. */
function CinemasCache() {
  const { t, formatDateTime } = useI18n();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState(""); // debounced q
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{ total: number; items: CachedCinema[] } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(q);
      setOffset(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);

  useEffect(() => {
    let current = true;
    api
      .adminCachedCinemas(query, PAGE, offset)
      .then((d) => current && (setData(d), setError("")))
      .catch((e) => current && setError(e instanceof ApiError ? e.message : t("common.requestFailed")));
    return () => {
      current = false;
    };
  }, [query, offset, t]);

  return (
    <>
      <label>
        {t("admin.search")}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t("admin.searchCinemasPlaceholder")}
          maxLength={100}
        />
      </label>
      {error && <p className="error">{error}</p>}
      {data === null ? (
        <p className="muted">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <p className="muted">{t("admin.noEntries")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("admin.colCinema")}</th>
                <th>{t("admin.colKinoheldId")}</th>
                <th>{t("admin.colFetched")}</th>
                <th>{t("admin.colWorkspaces")}</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((c) => (
                <tr key={c.id}>
                  <td>
                    <span className="row">
                      <CinemaPicture cinema={c} />
                      <span>
                        {c.name}
                        <span className="muted">
                          {" "}
                          {c.postcode} {c.city}
                        </span>
                      </span>
                    </span>
                  </td>
                  <td>
                    <code>{c.id}</code>
                  </td>
                  <td>
                    {formatDateTime(c.fetched_at)}
                    {c.stale && <span className="muted"> {t("admin.stale")}</span>}
                  </td>
                  <td>{c.workspace_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.total > PAGE && (
        <p className="row">
          <button className="secondary" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
            {t("admin.prev")}
          </button>
          <span className="muted">
            {t("admin.range", { from: offset + 1, to: Math.min(offset + PAGE, data.total), total: data.total })}
          </span>
          <button
            className="secondary"
            disabled={offset + PAGE >= data.total}
            onClick={() => setOffset(offset + PAGE)}
          >
            {t("admin.next")}
          </button>
        </p>
      )}
    </>
  );
}

/** Read-only browser for the cached Letterboxd lists. */
function ListsCache() {
  const { t, formatDateTime } = useI18n();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState(""); // debounced q
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{ total: number; items: CachedLetterboxdList[] } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(q);
      setOffset(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);

  useEffect(() => {
    let current = true;
    api
      .adminCachedLetterboxdLists(query, PAGE, offset)
      .then((d) => current && (setData(d), setError("")))
      .catch((e) => current && setError(e instanceof ApiError ? e.message : t("common.requestFailed")));
    return () => {
      current = false;
    };
  }, [query, offset, t]);

  return (
    <>
      <label>
        {t("admin.search")}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t("admin.searchListsPlaceholder")}
          maxLength={100}
        />
      </label>
      {error && <p className="error">{error}</p>}
      {data === null ? (
        <p className="muted">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <p className="muted">{t("admin.noEntries")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("admin.colList")}</th>
                <th>{t("admin.colId")}</th>
                <th>{t("admin.colFetched")}</th>
                <th>{t("admin.colWorkspaces")}</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((c) => (
                <tr key={c.id}>
                  <td>
                    {c.name}
                    <span className="muted">
                      {" "}
                      {c.owner_display_name} · {t("list.films", { count: c.film_count })}
                    </span>
                  </td>
                  <td>
                    <code>{c.id}</code>
                  </td>
                  <td>
                    {formatDateTime(c.fetched_at)}
                    {c.stale && <span className="muted"> {t("admin.stale")}</span>}
                  </td>
                  <td>{c.workspace_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.total > PAGE && (
        <p className="row">
          <button className="secondary" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
            {t("admin.prev")}
          </button>
          <span className="muted">
            {t("admin.range", { from: offset + 1, to: Math.min(offset + PAGE, data.total), total: data.total })}
          </span>
          <button
            className="secondary"
            disabled={offset + PAGE >= data.total}
            onClick={() => setOffset(offset + PAGE)}
          >
            {t("admin.next")}
          </button>
        </p>
      )}
    </>
  );
}

export default function Admin() {
  const { t, formatNumber } = useI18n();
  const [kinds, setKinds] = useState<CacheKind[] | null>(null);
  const [kind, setKind] = useState("letterboxd-users");
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .adminCacheKinds()
      .then(setKinds)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("common.requestFailed")));
  }, [t]);

  const ttl = (seconds: number) =>
    seconds % 86400 === 0
      ? formatNumber(seconds / 86400, { style: "unit", unit: "day", unitDisplay: "short" })
      : formatNumber(Math.round(seconds / 3600), { style: "unit", unit: "hour", unitDisplay: "short" });

  return (
    <>
      <div className="page-title">
        <h1 className="disp">{t("admin.cache")}</h1>
      </div>
      <p className="muted">{t("admin.cacheNote")}</p>
      {error && <p className="error">{error}</p>}
      {kinds && (
        <ul className="list">
          {kinds.map((k) => (
            <li key={k.kind}>
              <button className="secondary" onClick={() => setKind(k.kind)} aria-pressed={k.kind === kind}>
                {k.label}
              </button>
              <span className="muted">{t("admin.entries", { count: k.count, ttl: ttl(k.ttl_seconds) })}</span>
            </li>
          ))}
        </ul>
      )}
      {kind === "letterboxd-users" && (
        <section className="panel">
          <LetterboxdUsersCache />
        </section>
      )}
      {kind === "kinoheld-cinemas" && (
        <section className="panel">
          <CinemasCache />
        </section>
      )}
      {kind === "letterboxd-lists" && (
        <section className="panel">
          <ListsCache />
        </section>
      )}
    </>
  );
}
