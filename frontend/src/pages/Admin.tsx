import { useEffect, useState } from "react";
import { api, ApiError, type CacheKind, type CachedLetterboxdUser } from "../api";
import { useI18n } from "../i18n";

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
    </>
  );
}
